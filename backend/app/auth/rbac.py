"""Role-based access control primitives.

Five roles per the plan:
    architect  — ontology + alignment authoring (write)
    sme        — individual authoring (data entry)
    steward    — SHACL shape + version governance
    developer  — NL/Cypher query; read-only elsewhere
    browser    — read-only across the board

MVP auth:
    - Dev/tests: read the actor + role from `X-Actor` and `X-Role` HTTP
      headers. If absent, falls back to the default identity below.
    - Production: swap the `current_identity` dependency for a JWT
      verifier. The role set + `require_role` helpers stay identical.

Every mutation captures the resolved identity on the PROV Activity.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from fastapi import Depends, Header, HTTPException, status


class Role(str, Enum):
    ARCHITECT = "architect"
    SME = "sme"
    STEWARD = "steward"
    DEVELOPER = "developer"
    BROWSER = "browser"


@dataclass(frozen=True)
class Identity:
    actor: str
    role: Role


DEFAULT_IDENTITY = Identity(actor="system", role=Role.ARCHITECT)


def current_identity(
    x_actor: str | None = Header(default=None, alias="X-Actor"),
    x_role: str | None = Header(default=None, alias="X-Role"),
) -> Identity:
    """FastAPI dependency resolving the caller's identity.

    Falls back to `DEFAULT_IDENTITY` so in-dev clients (and integration
    tests) work without auth wiring. Invalid role values yield 400.
    """
    actor = x_actor or DEFAULT_IDENTITY.actor
    if x_role is None:
        return Identity(actor=actor, role=DEFAULT_IDENTITY.role)
    try:
        role = Role(x_role)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": f"unknown role: {x_role}"},
        )
    return Identity(actor=actor, role=role)


def require_role(*allowed: Role):
    """Return a dependency enforcing one of the allowed roles."""

    allowed_set = set(allowed)

    def _guard(identity: Identity = Depends(current_identity)) -> Identity:
        if identity.role not in allowed_set:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "message": f"role '{identity.role.value}' not permitted",
                    "allowed": sorted(r.value for r in allowed_set),
                },
            )
        return identity

    return _guard
