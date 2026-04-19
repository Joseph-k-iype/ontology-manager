"""Typed domain exceptions. Routers translate to HTTP status codes."""

from __future__ import annotations


class DomainError(Exception):
    """Base for all domain-layer errors. Carries a stable error code."""

    code: str = "domain_error"
    http_status: int = 400

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code:
            self.code = code


class NotFoundError(DomainError):
    code = "not_found"
    http_status = 404


class ConflictError(DomainError):
    code = "conflict"
    http_status = 409


class ValidationFailed(DomainError):
    code = "validation_failed"
    http_status = 422


class UnauthorizedError(DomainError):
    code = "unauthorized"
    http_status = 401


class ForbiddenError(DomainError):
    code = "forbidden"
    http_status = 403


class MappingError(DomainError):
    """Raised when an RDF construct cannot be mapped to LPG per RDF_LPG_MAPPING.md."""

    code = "mapping_error"
    http_status = 422


class GuardrailBlocked(DomainError):
    """Raised when a write-style Cypher query is rejected by the NL→Cypher guardrail."""

    code = "guardrail_blocked"
    http_status = 422
