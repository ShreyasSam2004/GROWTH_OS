"""Domain errors with stable codes. The API and the agent both surface these."""
from typing import Any


class DomainError(Exception):
    code = "error"
    status = 400
    retryable = False

    def __init__(self, message: str, **details: Any) -> None:
        super().__init__(message)
        self.message = message
        self.details = details

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "retryable": self.retryable, **self.details}


class NotFound(DomainError):
    code, status = "not_found", 404


class Forbidden(DomainError):
    code, status = "forbidden", 403


class Conflict(DomainError):
    code, status = "conflict", 409


class Invalid(DomainError):
    code, status = "invalid", 422


class RateLimited(DomainError):
    code, status = "rate_limited", 429


class ApprovalRequired(DomainError):
    code, status = "approval_required", 409


class BudgetExceeded(DomainError):
    code, status = "budget_exceeded", 409


class AutomationPaused(DomainError):
    code, status = "automation_paused", 409


class Suppressed(DomainError):
    code, status = "suppressed", 409


class IntegrationNotConfigured(DomainError):
    code, status = "integration_not_configured", 409


class ProviderError(DomainError):
    """An external provider failed. `retryable` decides whether backoff applies."""

    code, status = "provider_error", 502

    def __init__(self, message: str, *, retryable: bool = False, **details: Any) -> None:
        super().__init__(message, **details)
        self.retryable = retryable


class UnsafeUrl(DomainError):
    code, status = "unsafe_url", 422
