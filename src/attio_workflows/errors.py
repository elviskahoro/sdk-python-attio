"""Typed errors for attio_workflows."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Candidate:
    """One ambiguous match, summarised for disambiguation."""

    record_id: str | None
    name: str | None = None
    email: str | None = None


class WorkflowError(Exception):
    """Base error with a stable machine-readable code."""

    code = "workflow_error"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        field: str | None = None,
        record_id: str | None = None,
        warnings: list[dict[str, Any]] | None = None,
        skipped_fields: list[dict[str, Any]] | None = None,
    ) -> None:
        """Store the message, code, and envelope fields for typed handling."""
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        self.field = field
        self.record_id = record_id
        self.warnings: list[dict[str, Any]] = warnings or []
        self.skipped_fields: list[dict[str, Any]] = skipped_fields or []


class NotFoundError(WorkflowError):
    code = "record_not_found"


class AmbiguousError(WorkflowError):
    code = "multiple_matches"

    def __init__(self, message: str, candidates: list[Candidate]) -> None:
        """Store the ambiguous candidates for disambiguation."""
        super().__init__(message)
        self.candidates = candidates


class InvalidPhoneError(WorkflowError):
    code = "invalid_value"

    def __init__(self, message: str) -> None:
        """Create an invalid-phone error tied to the phone field."""
        super().__init__(message, field="phone")


class VerificationError(WorkflowError):
    code = "verification_failed"

    def __init__(
        self,
        field: str,
        expected: object,
        actual: object,
        record_id: str | None = None,
    ) -> None:
        """Record which field failed read-back verification and how."""
        super().__init__(
            f"Read-back verification failed for '{field}': expected {expected!r}, got {actual!r}.",
            field=field,
            record_id=record_id,
        )
        self.expected = expected
        self.actual = actual


class PartialSuccessError(WorkflowError):
    """Raised when an envelope reports warnings-as-failure or errors."""

    code = "partial_success"


@dataclass
class EnvelopeResult:
    """Typed view of a CLI-style envelope dict."""

    success: bool
    partial_success: bool
    action: str | None
    record_id: str | None
    warnings: list[dict[str, Any]] = field(default_factory=list)
    skipped_fields: list[dict[str, Any]] = field(default_factory=list)
    errors: list[Any] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)


def parse_envelope(envelope: dict[str, Any]) -> EnvelopeResult:
    return EnvelopeResult(
        success=bool(envelope.get("success", False)),
        partial_success=bool(envelope.get("partial_success", False)),
        action=envelope.get("action"),
        record_id=envelope.get("record_id"),
        warnings=list(envelope.get("warnings") or []),
        skipped_fields=list(envelope.get("skipped_fields") or []),
        errors=list(envelope.get("errors") or []),
        raw=envelope,
    )


def raise_for_envelope(envelope: dict[str, Any]) -> EnvelopeResult:
    """Map an envelope to a typed result; partial success / errors are failures."""
    result = parse_envelope(envelope)
    if result.errors or result.partial_success or not result.success:
        first = result.errors[0] if result.errors else None
        message = (
            str(first.get("message") if isinstance(first, dict) else first)
            if first is not None
            else "Write returned partial_success or a failure envelope."
        )
        raise PartialSuccessError(
            message,
            record_id=result.record_id,
            warnings=result.warnings,
            skipped_fields=result.skipped_fields,
        )
    return result
