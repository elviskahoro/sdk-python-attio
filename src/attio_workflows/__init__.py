"""Hand-written end-to-end Attio workflows (resolve -> preview -> write -> verify).

Example:
    >>> from attio_workflows import AttioWorkflows
    >>> workflows = AttioWorkflows.from_env()  # reads ATTIO_API_KEY from the environment
    >>> result = workflows.set_person_phone("person@example.com", "415-555-0132")
    >>> print(result.record_url)
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .client import AttioTransport, MissingCredentialsError, api_key_from_env
from .errors import (
    AmbiguousError,
    Candidate,
    EnvelopeResult,
    InvalidPhoneError,
    NotFoundError,
    PartialSuccessError,
    VerificationError,
    WorkflowError,
    parse_envelope,
    raise_for_envelope,
)
from .fields import build_person_values
from .phone import PhoneNumber, normalize_phone
from .records import Transport, record_emails, record_id_of, record_name, record_url_of
from .resolve import ResolveResult, resolve_one_company, resolve_one_person
from .verify import verify_fields
from .workflows import (
    BatchRecordResult,
    BatchResult,
    EnsureResult,
    IntakeResult,
    NoteResult,
    PersonUpdate,
    Preview,
    SetPersonPhoneResult,
    add_note_for_company,
    add_note_for_person,
    apply_updates,
    batch_upsert_people,
    contact_intake,
    ensure_company,
    ensure_person,
    find_people_missing,
    set_person_fields,
    set_person_phone,
)

if TYPE_CHECKING:
    from attio import SDK

__all__ = [
    "AmbiguousError",
    "AttioTransport",
    "AttioWorkflows",
    "BatchRecordResult",
    "BatchResult",
    "Candidate",
    "EnsureResult",
    "EnvelopeResult",
    "IntakeResult",
    "InvalidPhoneError",
    "MissingCredentialsError",
    "NotFoundError",
    "NoteResult",
    "PartialSuccessError",
    "PersonUpdate",
    "PhoneNumber",
    "Preview",
    "ResolveResult",
    "SetPersonPhoneResult",
    "Transport",
    "VerificationError",
    "WorkflowError",
    "add_note_for_company",
    "add_note_for_person",
    "api_key_from_env",
    "apply_updates",
    "batch_upsert_people",
    "build_person_values",
    "contact_intake",
    "ensure_company",
    "ensure_person",
    "find_people_missing",
    "normalize_phone",
    "parse_envelope",
    "raise_for_envelope",
    "record_emails",
    "record_id_of",
    "record_name",
    "record_url_of",
    "resolve_one_company",
    "resolve_one_person",
    "set_person_fields",
    "set_person_phone",
    "verify_fields",
]


class AttioWorkflows:
    """Facade binding a transport once, reused for search/write/verify."""

    def __init__(self, transport: Transport) -> None:
        """Bind the transport reused by every workflow call."""
        self.transport = transport

    @classmethod
    def from_client(cls, client: SDK) -> AttioWorkflows:
        return cls(AttioTransport(client))

    @classmethod
    def from_env(cls) -> AttioWorkflows:
        return cls(AttioTransport.from_env())

    def set_person_phone(
        self,
        name_or_email: str,
        phone: str,
        **kwargs: object,
    ) -> SetPersonPhoneResult:
        return set_person_phone(self.transport, name_or_email, phone, **kwargs)  # type: ignore[arg-type]

    def set_person_fields(
        self,
        name_or_email: str,
        fields: dict,
        **kwargs: object,
    ) -> tuple:
        return set_person_fields(self.transport, name_or_email, fields, **kwargs)  # type: ignore[arg-type]

    def ensure_person(
        self,
        email: str,
        fields: dict | None = None,
        **kwargs: object,
    ) -> EnsureResult:
        return ensure_person(self.transport, email, fields, **kwargs)  # type: ignore[arg-type]

    def ensure_company(
        self,
        domain: str,
        values: dict | None = None,
        **kwargs: object,
    ) -> EnsureResult:
        return ensure_company(self.transport, domain, values, **kwargs)  # type: ignore[arg-type]

    def contact_intake(self, name: str, email: str, **kwargs: object) -> IntakeResult:
        return contact_intake(self.transport, name, email, **kwargs)  # type: ignore[arg-type]

    def add_note_for_person(
        self,
        name_or_email: str,
        title: str,
        content: str,
        *,
        dry_run: bool = False,
        strict: bool = True,
        format_: str = "plaintext",
    ) -> NoteResult:
        return add_note_for_person(
            self.transport,
            name_or_email,
            title,
            content,
            dry_run=dry_run,
            strict=strict,
            format_=format_,
        )

    def add_note_for_company(
        self,
        domain: str,
        title: str,
        content: str,
        **kwargs: object,
    ) -> NoteResult:
        return add_note_for_company(self.transport, domain, title, content, **kwargs)  # type: ignore[arg-type]

    def batch_upsert_people(self, records: object, **kwargs: object) -> BatchResult:
        return batch_upsert_people(self.transport, records, **kwargs)  # type: ignore[arg-type]

    def find_people_missing(self, field_name: str, **kwargs: object) -> list:
        return find_people_missing(self.transport, field_name, **kwargs)  # type: ignore[arg-type]

    def apply_updates(self, updates: object, **kwargs: object) -> list:
        return apply_updates(self.transport, updates, **kwargs)  # type: ignore[arg-type]
