"""Identity, RBAC and segregation-of-duties primitives (B7).

Production deployments validate OIDC bearer tokens issued by Keycloak (federated to the client IdP).
For development and demos, ``QARAR_AUTH_MODE=dev`` accepts tokens of the form ``dev:<username>``
against the static directory below, so every role in the BRD personas table can be exercised.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from fastapi import Depends, Header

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


def current_principal(authorization: str | None = Header(default=None)) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise ProblemError(401, "Unauthorized", "Missing bearer token", "https://qarar.dev/problems/unauthorized")
    token = authorization.split(" ", 1)[1].strip()
    if get_settings().auth_mode == "dev" and token.startswith("dev:"):
        user = DEV_DIRECTORY.get(token[4:])
        if user:
            return user
    # OIDC validation (JWKS from Keycloak) plugs in here; see docs/architecture.md.
    raise ProblemError(401, "Unauthorized", "Invalid or expired token", "https://qarar.dev/problems/unauthorized")


def require(*roles: Role):
    def _dep(p: Principal = Depends(current_principal)) -> Principal:
        if not p.has(*roles):
            raise forbidden(f"Requires one of roles: {', '.join(r.value for r in roles)}")
        return p

    return _dep
