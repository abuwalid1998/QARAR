"""Identity, RBAC and segregation-of-duties primitives (B7).

Production deployments (``QARAR_AUTH_MODE=oidc``) validate OIDC bearer tokens issued by Keycloak, federated
to the client IdP (see :mod:`qarar.core.oidc`). For development and demos, ``QARAR_AUTH_MODE=dev`` also accepts
tokens of the form ``dev:<username>`` against the static directory below, so every role in the BRD personas
table can be exercised. Dev tokens are always rejected in ``oidc`` mode.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from fastapi import Depends, Header

from . import oidc
from .config import get_settings
from .errors import ProblemError, forbidden


class Role(StrEnum):
    ANALYST = "analyst"            # maker: runs modules, proposes recommendations
    DATA_STEWARD = "data_steward"  # registers data loads
    APPROVER = "approver"          # checker: approves / amends / rejects
    VALIDATOR = "validator"        # 2nd line: promotes or blocks model versions
    AUDITOR = "auditor"            # read-only audit store
    ADMIN = "admin"


@dataclass(frozen=True)
class Principal:
    username: str
    display_name: str
    roles: frozenset[Role]
    institutions: frozenset[str] = field(default_factory=lambda: frozenset({"*"}))  # ABAC scope
    mfa: bool = False
    email: str | None = None

    def has(self, *roles: Role) -> bool:
        return bool(self.roles & set(roles)) or Role.ADMIN in self.roles

    def can_see_institution(self, inst: str) -> bool:
        return "*" in self.institutions or inst in self.institutions


DEV_DIRECTORY: dict[str, Principal] = {
    p.username: p
    for p in [
        Principal("amal.analyst", "Amal (Treasury / ALM analyst)", frozenset({Role.ANALYST, Role.DATA_STEWARD})),
        Principal("omar.overseer", "Omar (Payment-system overseer)", frozenset({Role.ANALYST})),
        Principal("sara.approver", "Sara (Head of Payment Systems)", frozenset({Role.APPROVER}), mfa=True),
        Principal("khaled.cro", "Khaled (Chief Risk Officer)", frozenset({Role.APPROVER}), mfa=True),
        Principal("yusuf.validator", "Yusuf (Model validator)", frozenset({Role.VALIDATOR})),
        Principal("lina.auditor", "Lina (Internal audit)", frozenset({Role.AUDITOR})),
        Principal("rami.bank01", "Rami (BANK01 treasury)", frozenset({Role.ANALYST}), frozenset({"BANK01"})),
        Principal("admin", "Platform administrator", frozenset({Role.ADMIN}), mfa=True),
    ]
}


def _unauthorized(detail: str) -> ProblemError:
    return ProblemError(401, "Unauthorized", detail, "https://qarar.dev/problems/unauthorized")


def principal_from_claims(claims: dict) -> Principal:
    st = get_settings()
    roles = frozenset(Role(r) for r in oidc.roles_from_claims(claims, st.oidc_client_id) if r in Role._value2member_map_)
    if not roles:
        raise forbidden("The token carries no QARAR role")
    username = claims.get("preferred_username") or claims["sub"]
    insts = oidc.institutions_from_claims(claims, st.oidc_institutions_claim)
    return Principal(username=str(username), display_name=str(claims.get("name") or username), roles=roles,
                     institutions=frozenset(insts), mfa=oidc.mfa_from_claims(claims, st),
                     email=claims.get("email"))


def current_principal(authorization: str | None = Header(default=None)) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise _unauthorized("Missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    st = get_settings()
    if token.startswith("dev:"):
        if st.auth_mode == "dev" and (user := DEV_DIRECTORY.get(token[4:])):
            return user
        raise _unauthorized("Invalid or expired token")
    if not st.oidc_issuer:
        raise _unauthorized("Invalid or expired token")
    try:
        claims = oidc.decode(token, st)
    except oidc.TokenError as e:
        raise _unauthorized(f"Invalid or expired token ({e})") from e
    return principal_from_claims(claims)


def require_mfa(p: Principal, action: str) -> None:
    """B7: MFA is mandatory for approvers and administrators."""
    if not p.mfa:
        raise ProblemError(403, "Step-up authentication required",
                           f"{action} requires multi-factor authentication; sign in again with your second factor",
                           "https://qarar.dev/problems/mfa-required")


def require(*roles: Role):
    def _dep(p: Principal = Depends(current_principal)) -> Principal:
        if not p.has(*roles):
            raise forbidden(f"Requires one of roles: {', '.join(r.value for r in roles)}")
        if not (p.roles & set(roles)):  # granted only through the admin role
            require_mfa(p, "Administrator access")
        return p

    return _dep
