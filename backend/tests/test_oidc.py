"""OIDC bearer-token validation and MFA enforcement (B7, BR-CORE-10)."""

import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from qarar.core import config, oidc

from .conftest import H, wait_run

ISS = "https://sso.example.test/realms/qarar"


@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(priv.public_key()))
    jwk.update(kid="k1", use="sig", alg="RS256")
    path = tmp_path_factory.mktemp("jwks") / "jwks.json"
    path.write_text(json.dumps({"keys": [jwk]}))
    return priv, other, str(path)


@pytest.fixture()
def oidc_on(keys, monkeypatch):
    _, _, path = keys
    monkeypatch.setenv("QARAR_OIDC_ISSUER", ISS)
    monkeypatch.setenv("QARAR_OIDC_JWKS_FILE", path)
    config.get_settings.cache_clear()
    oidc.reset_cache()
    yield
    monkeypatch.delenv("QARAR_OIDC_ISSUER")
    monkeypatch.delenv("QARAR_OIDC_JWKS_FILE")
    config.get_settings.cache_clear()
    oidc.reset_cache()


def token(priv, *, sub="u1", user="nadia", roles=("analyst",), insts=("*",), amr=("pwd",), aud="qarar-api",
          iss=ISS, exp_in=300, kid="k1", alg="RS256"):
    now = int(time.time())
    claims = {"sub": sub, "preferred_username": user, "name": user.title(), "iss": iss, "aud": aud, "iat": now,
              "exp": now + exp_in, "realm_access": {"roles": [f"qarar-{r}" for r in roles] + ["offline_access"]},
              "qarar_institutions": list(insts), "amr": list(amr)}
    return jwt.encode(claims, priv, algorithm=alg, headers={"kid": kid})


def B(t):
    return {"Authorization": f"Bearer {t}"}


def test_valid_token_maps_roles_scope_and_mfa(client, keys, oidc_on):
    priv, _, _ = keys
    me = client.get("/api/v1/auth/me", headers=B(token(priv, roles=("approver",), insts=("BANK01",), amr=("pwd", "otp")))).json()
    assert me["username"] == "nadia" and me["roles"] == ["approver"]
    assert me["institutions"] == ["BANK01"] and me["mfa"] is True


@pytest.mark.parametrize("bad", [
    {"exp_in": -120}, {"aud": "someone-else"}, {"iss": "https://evil.test/realms/qarar"}, {"kid": "unknown"},
])
def test_invalid_tokens_rejected(client, keys, oidc_on, bad):
    priv, _, _ = keys
    r = client.get("/api/v1/auth/me", headers=B(token(priv, **bad)))
    assert r.status_code == 401 and r.headers["content-type"].startswith("application/problem+json")


def test_wrong_signature_and_hmac_downgrade_rejected(client, keys, oidc_on):
    priv, other, path = keys
    assert client.get("/api/v1/auth/me", headers=B(token(other))).status_code == 401
    # classic alg-confusion: sign with HS256 using the public key as the secret
    pub_pem = json.loads(open(path).read())["keys"][0]["n"]
    forged = jwt.encode({"sub": "x", "iss": ISS, "aud": "qarar-api", "iat": int(time.time()), "exp": int(time.time()) + 60,
                         "realm_access": {"roles": ["qarar-admin"]}}, pub_pem, algorithm="HS256", headers={"kid": "k1"})
    assert client.get("/api/v1/auth/me", headers=B(forged)).status_code == 401


def test_token_without_qarar_role_forbidden(client, keys, oidc_on):
    priv, _, _ = keys
    assert client.get("/api/v1/auth/me", headers=B(token(priv, roles=()))).status_code == 403


def test_approver_without_mfa_needs_step_up(client, keys, oidc_on):
    priv, _, _ = keys
    r = client.post("/api/v1/runs", json={"problem": {"module": "M1.buffer"}, "monte_carlo_paths": 200},
                    headers=B(token(priv, user="maker1")))
    st = wait_run(client, r.json()["run_id"])
    rec = client.get(f"/api/v1/runs/{st['run_id']}/results", headers=B(token(priv, user="maker1"))).json()["recommendation_id"]
    assert client.post(f"/api/v1/recommendations/{rec}/submit", headers=B(token(priv, user="maker1"))).status_code == 200
    no_mfa = client.post(f"/api/v1/recommendations/{rec}/decision", json={"decision": "approve"},
                         headers=B(token(priv, sub="u2", user="chk1", roles=("approver",))))
    assert no_mfa.status_code == 403 and no_mfa.json()["title"] == "Step-up authentication required"
    ok = client.post(f"/api/v1/recommendations/{rec}/decision", json={"decision": "approve"},
                     headers=B(token(priv, sub="u2", user="chk1", roles=("approver",), amr=("pwd", "hwk"))))
    assert ok.status_code == 200 and ok.json()["status"] == "approved"


def test_dev_tokens_rejected_in_oidc_mode(client, keys, oidc_on, monkeypatch):
    monkeypatch.setenv("QARAR_AUTH_MODE", "oidc")
    config.get_settings.cache_clear()
    assert client.get("/api/v1/auth/me", headers=H("amal.analyst")).status_code == 401
    monkeypatch.setenv("QARAR_AUTH_MODE", "dev")
    config.get_settings.cache_clear()


def test_admin_without_mfa_blocked():
    from qarar.core.errors import ProblemError
    from qarar.core.security import Principal, Role, require
    dep = require(Role.VALIDATOR)
    with pytest.raises(ProblemError) as e:
        dep(Principal("root", "root", frozenset({Role.ADMIN}), mfa=False))
    assert e.value.status == 403
