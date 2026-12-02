"""OIDC bearer-token validation (B7 Identity, BR-CORE-10).

Tokens are issued by Keycloak, federated to the client's IdP (AD/LDAP, SAML or OIDC). QARAR validates them
locally against the realm's JSON Web Key Set:

* signature with an asymmetric algorithm only (RS256/RS384/RS512/PS256/ES256/ES384); ``none`` and HMAC
  algorithms are rejected so a public key can never be used as a shared secret;
* ``iss`` must equal the configured issuer and ``aud`` must contain the API audience;
* ``exp``/``nbf``/``iat`` with 30 s leeway.

Claims are mapped to a :class:`Principal`:

* roles from ``realm_access.roles`` and ``resource_access.<client>.roles``; names may be bare (``approver``)
  or prefixed (``qarar-approver``);
* data scope from the ``qarar_institutions`` claim (list, or ``*``); a missing claim means no institution data;
* MFA from ``amr`` (e.g. ``otp``, ``hwk``) or a strong ``acr`` level.

For air-gapped sites the JWKS can be a file (``QARAR_OIDC_JWKS_FILE``) refreshed by the platform team at key
rotation; otherwise it is fetched from the issuer and cached for 10 minutes, with a forced refresh when a
token carries an unknown ``kid``.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import jwt

from .config import Settings, get_settings

ALLOWED_ALGS = ["RS256", "RS384", "RS512", "PS256", "ES256", "ES384"]
_cache: dict[str, Any] = {"keys": {}, "at": 0.0, "source": None}
_lock = threading.Lock()
JWKS_TTL_S = 600


class TokenError(Exception):
    pass


def _jwks_source(st: Settings) -> str:
    if st.oidc_jwks_file:
        return f"file:{st.oidc_jwks_file}"
    return st.oidc_jwks_url or (st.oidc_issuer.rstrip("/") + "/protocol/openid-connect/certs")


def _load_jwks(st: Settings, force: bool = False) -> dict[str, jwt.PyJWK]:
    src = _jwks_source(st)
    with _lock:
        fresh = time.time() - _cache["at"] < JWKS_TTL_S and _cache["source"] == src
        if fresh and not force:
            return _cache["keys"]
        if src.startswith("file:"):
            data = json.loads(Path(src[5:]).read_text())
        else:
            r = httpx.get(src, timeout=5)
            r.raise_for_status()
            data = r.json()
        keys = {}
        for k in data.get("keys", []):
            if k.get("use", "sig") != "sig":
                continue
            try:
                keys[k.get("kid", "")] = jwt.PyJWK(k)
            except jwt.PyJWKError:
                continue
        _cache.update(keys=keys, at=time.time(), source=src)
        return keys


def reset_cache() -> None:
    with _lock:
        _cache.update(keys={}, at=0.0, source=None)


def decode(token: str, st: Settings | None = None) -> dict[str, Any]:
    st = st or get_settings()
    if not st.oidc_issuer:
        raise TokenError("OIDC is not configured")
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as e:
        raise TokenError(f"malformed token: {e}") from e
    alg = header.get("alg")
    if alg not in ALLOWED_ALGS:
        raise TokenError(f"algorithm {alg!r} is not allowed")
    kid = header.get("kid", "")
    keys = _load_jwks(st)
    if kid not in keys:
        keys = _load_jwks(st, force=True)  # key rotation
    if kid not in keys:
        raise TokenError("unknown signing key")
    try:
        return jwt.decode(token, keys[kid].key, algorithms=[alg], audience=st.oidc_audience, issuer=st.oidc_issuer,
                          leeway=30, options={"require": ["exp", "iat", "iss", "sub"]})
    except jwt.PyJWTError as e:
        raise TokenError(str(e)) from e


def roles_from_claims(claims: dict[str, Any], client_id: str) -> set[str]:
    raw: list[str] = list((claims.get("realm_access") or {}).get("roles", []))
    for client in (client_id, "qarar-api"):
        raw += list(((claims.get("resource_access") or {}).get(client) or {}).get("roles", []))
    raw += list(claims.get("roles", []) if isinstance(claims.get("roles"), list) else [])
    return {r.removeprefix("qarar-").removeprefix("qarar_") for r in raw}


def institutions_from_claims(claims: dict[str, Any], claim: str) -> set[str]:
    v = claims.get(claim)
    if v is None:
        return set()
    if isinstance(v, str):
        return {x.strip() for x in v.split(",") if x.strip()}
    return {str(x) for x in v}


def mfa_from_claims(claims: dict[str, Any], st: Settings) -> bool:
    amr = claims.get("amr") or []
    if isinstance(amr, str):
        amr = [amr]
    return bool(set(amr) & set(st.oidc_mfa_amr)) or str(claims.get("acr", "")) in st.oidc_mfa_acr
