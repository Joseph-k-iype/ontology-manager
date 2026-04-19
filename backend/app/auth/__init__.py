"""Authentication + RBAC primitives."""

from app.auth.rbac import (
    DEFAULT_IDENTITY,
    Identity,
    Role,
    current_identity,
    require_role,
)

__all__ = [
    "DEFAULT_IDENTITY",
    "Identity",
    "Role",
    "current_identity",
    "require_role",
]
