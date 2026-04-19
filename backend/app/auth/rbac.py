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
from typing import TYPE_CHECKING

from fastapi import Depends, Header, HTTPException, Request, status

if TYPE_CHECKING:
    from app.projects.models import ProjectRole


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


def require_project_role(required: "ProjectRole", *, path_param: str = "project_id"):
    """Return a dependency enforcing the required project-scoped role.

    Reads the project id from the matching path parameter, resolves the
    caller's membership on that project via `ProjectService`, and falls
    back to the global role → project role mapping declared in
    `app.projects.models.PROJECT_ROLE_GLOBAL_FALLBACK`.

    Usage:
        @router.get("/projects/{project_id}/systems")
        async def list_systems(
            project_id: int,
            _: Identity = Depends(require_project_role(ProjectRole.VIEWER)),
        ): ...
    """

    async def _guard(
        request: Request,
        identity: Identity = Depends(current_identity),
    ) -> Identity:
        project_id_raw = request.path_params.get(path_param)
        if project_id_raw is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail={"message": f"require_project_role: missing path param '{path_param}'"},
            )
        try:
            project_id = int(project_id_raw)
        except (TypeError, ValueError):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={"message": f"invalid project id: {project_id_raw!r}"},
            )
        service = getattr(request.app.state, "project_service", None)
        if service is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail={"message": "project service not initialized"},
            )
        ok = await service.actor_has_project_role(
            actor=identity.actor,
            global_role=identity.role,
            project_id=project_id,
            required=required,
        )
        if not ok:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "message": f"project role '{required.value}' required",
                    "projectId": project_id,
                },
            )
        return identity

    return _guard
