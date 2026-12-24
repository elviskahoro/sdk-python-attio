"""Named end-to-end workflows: resolve -> preview -> write once -> read back -> verify."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .errors import AmbiguousError, WorkflowError
from .fields import build_company_values, build_person_values
from .phone import PhoneNumber, normalize_phone
from .records import (
    Record,
    Transport,
    has_field,
    record_emails,
    record_id_of,
    record_name,
    record_url_of,
)
from .resolve import (
    find_company_by_domain,
    find_person_by_email,
    normalize_domain,
    normalize_email,
    resolve_one_company,
    resolve_one_person,
)
from .verify import read_back_and_verify

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping


@dataclass
class Preview:
    """What would change, without writing."""

    record: Any | None
    object_name: str
    changes: dict[str, Any]
    dry_run: bool = True
    warnings: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class SetPersonPhoneResult:
    person: Any
    phone: PhoneNumber
    record_url: str | None
    preview: Preview | None = None
    warnings: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class EnsureResult:
    record: Any
    created: bool
    action: str
    record_url: str | None = None
    preview: Preview | None = None
    warnings: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class NoteResult:
    note: Any
    parent_record: Any
    preview: Preview | None = None


@dataclass
class IntakeResult:
    person: Any
    company: Any | None
    note: Any | None
    person_created: bool
    company_created: bool
    record_url: str | None = None
    warnings: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class BatchRecordResult:
    input_record: Mapping[str, Any]
    status: str  # created | updated | failed
    record: Any | None = None
    error: str | None = None


@dataclass
class BatchResult:
    results: list[BatchRecordResult]

    @property
    def failed_records(self) -> list[Mapping[str, Any]]:
        """Inputs to retry on a resume run; successes are never re-created."""
        return [r.input_record for r in self.results if r.status == "failed"]

    @property
    def succeeded(self) -> int:
        return sum(1 for r in self.results if r.status != "failed")


@dataclass
class PersonUpdate:
    """One update for ``apply_updates`` (by record_id, email, or name)."""

    fields: Mapping[str, Any]
    record_id: str | None = None
    name_or_email: str | None = None


def _update_record(
    transport: Transport,
    object_name: str,
    record: Record,
    values: dict[str, Any],
    *,
    dry_run: bool,
    verify: bool = True,
    warnings: list[dict[str, Any]] | None = None,
) -> tuple[Any, Preview]:
    record_id = record_id_of(record)
    preview = Preview(
        record=record,
        object_name=object_name,
        changes=dict(values),
        warnings=list(warnings or []),
    )
    if dry_run:
        return record, preview
    if record_id is None:
        msg = "record has no record_id; cannot update"
        raise WorkflowError(
            msg,
            code="validation_error",
        )
    written = transport.update(object_name, record_id, values)
    record_out = (
        read_back_and_verify(transport, object_name, written, values)
        if verify
        else written
    )
    return record_out, preview


def set_person_fields(
    transport: Transport,
    name_or_email: str,
    fields: Mapping[str, Any],
    *,
    dry_run: bool = False,
    strict: bool = True,
    verify: bool = True,
    preserve_phone_original: bool = False,
) -> tuple[Any, Preview, list[dict[str, Any]]]:
    """Generic primitive: resolve one person, apply ``fields``, verify by read-back."""
    resolved = resolve_one_person(transport, name_or_email, strict=strict)
    values, _phone = build_person_values(
        fields,
        preserve_phone_original=preserve_phone_original,
        existing_name=record_name(resolved.record),
        existing_emails=record_emails(resolved.record),
    )
    if not values:
        msg = "no valid fields supplied"
        raise WorkflowError(msg, code="validation_error")
    record, preview = _update_record(
        transport,
        "people",
        resolved.record,
        values,
        dry_run=dry_run,
        verify=verify,
        warnings=resolved.warnings,
    )
    return record, preview, resolved.warnings


def set_person_phone(
    transport: Transport,
    name_or_email: str,
    phone: str,
    *,
    country_code: str = "US",
    dry_run: bool = False,
    strict: bool = True,
    preserve_original: bool = False,
) -> SetPersonPhoneResult:
    """Resolve one person -> update phone -> read back -> verify. One call total.

    >>> result = set_person_phone(transport, "person@example.com", "415-555-0132")
    >>> result.record_url  # URL of the updated person record
    """
    number = normalize_phone(phone, country_code)
    fields: dict[str, Any] = {
        "phone": number.e164 if not preserve_original else number.original,
    }
    if (
        preserve_original
        and number.country_code
        and not number.original.startswith("+")
    ):
        fields["phone_country_code"] = number.country_code
    record, preview, warnings = set_person_fields(
        transport,
        name_or_email,
        fields,
        dry_run=dry_run,
        strict=strict,
        preserve_phone_original=preserve_original,
    )
    return SetPersonPhoneResult(
        person=record,
        phone=number,
        record_url=record_url_of(record),
        preview=preview,
        warnings=warnings,
    )


def ensure_person(
    transport: Transport,
    email: str,
    fields: Mapping[str, Any] | None = None,
    *,
    dry_run: bool = False,
    verify: bool = True,
) -> EnsureResult:
    """Create if absent, update if present. Idempotent; safe to re-run."""
    normalized = normalize_email(email)
    matches = find_person_by_email(transport, email)
    fields = dict(fields or {})
    explicit_emails = "email_addresses" in fields or "additional_emails" in fields
    existing = matches[0] if len(matches) == 1 else None
    values, _ = build_person_values(
        fields,
        email=normalized,
        existing_name=record_name(existing) if existing else None,
        existing_emails=record_emails(existing) if existing else None,
    )
    if len(matches) > 1:
        from .resolve import _candidate

        msg = f"{len(matches)} people match email {normalized!r}; refusing to guess."
        raise AmbiguousError(
            msg,
            [_candidate(m) for m in matches],
        )
    if not matches:
        preview = Preview(
            record=None,
            object_name="people",
            changes=dict(values),
            dry_run=dry_run,
        )
        if dry_run:
            return EnsureResult(None, created=True, action="created", preview=preview)
        created = transport.create("people", values)
        record = (
            read_back_and_verify(transport, "people", created, values)
            if verify
            else created
        )
        return EnsureResult(
            record,
            created=True,
            action="created",
            record_url=record_url_of(record),
        )
    existing = matches[0]
    # Drop only the auto-inserted lookup email; explicitly supplied email
    # changes (already merged with existing aliases) must be applied.
    update_values = (
        values
        if explicit_emails
        else {k: v for k, v in values.items() if k != "email_addresses"}
    )
    if not update_values:
        return EnsureResult(
            existing,
            created=False,
            action="existing",
            record_url=record_url_of(existing),
        )
    record, preview = _update_record(
        transport,
        "people",
        existing,
        update_values,
        dry_run=dry_run,
        verify=verify,
    )
    return EnsureResult(
        record,
        created=False,
        action="updated",
        record_url=record_url_of(record),
        preview=preview,
    )


def ensure_company(
    transport: Transport,
    domain: str,
    values: Mapping[str, Any] | None = None,
    *,
    dry_run: bool = False,
    verify: bool = True,
) -> EnsureResult:
    """Create if absent, update if present (by domain). Idempotent."""
    normalized = normalize_domain(domain)
    matches = find_company_by_domain(transport, domain)
    full = build_company_values(normalized, values)
    if len(matches) > 1:
        from .resolve import _candidate

        msg = (
            f"{len(matches)} companies match domain {normalized!r}; refusing to guess."
        )
        raise AmbiguousError(
            msg,
            [_candidate(m) for m in matches],
        )
    if not matches:
        preview = Preview(
            record=None,
            object_name="companies",
            changes=dict(full),
            dry_run=dry_run,
        )
        if dry_run:
            return EnsureResult(None, created=True, action="created", preview=preview)
        created = transport.create("companies", full)
        record = (
            read_back_and_verify(transport, "companies", created, full)
            if verify
            else created
        )
        return EnsureResult(
            record,
            created=True,
            action="created",
            record_url=record_url_of(record),
        )
    update_values = {k: v for k, v in full.items() if k != "domains"}
    if not update_values:
        return EnsureResult(
            matches[0],
            created=False,
            action="existing",
            record_url=record_url_of(matches[0]),
        )
    record, preview = _update_record(
        transport,
        "companies",
        matches[0],
        update_values,
        dry_run=dry_run,
        verify=verify,
    )
    return EnsureResult(
        record,
        created=False,
        action="updated",
        record_url=record_url_of(record),
        preview=preview,
    )


def _add_note(
    transport: Transport,
    parent_object: str,
    parent: Record,
    title: str,
    content: str,
    *,
    dry_run: bool,
    format_: str = "plaintext",
) -> NoteResult:
    record_id = record_id_of(parent)
    preview = Preview(
        record=parent,
        object_name=parent_object,
        changes={"title": title, "content": content},
    )
    if dry_run:
        return NoteResult(None, parent, preview=preview)
    if record_id is None:
        msg = "parent record has no record_id"
        raise WorkflowError(msg, code="validation_error")
    note = transport.create_note(parent_object, record_id, title, content, format_)
    return NoteResult(note, parent, preview=preview)


def add_note_for_person(
    transport: Transport,
    name_or_email: str,
    title: str,
    content: str,
    *,
    dry_run: bool = False,
    strict: bool = True,
    format_: str = "plaintext",
) -> NoteResult:
    """Resolve the person first; callers never handle raw record IDs."""
    resolved = resolve_one_person(transport, name_or_email, strict=strict)
    return _add_note(
        transport,
        "people",
        resolved.record,
        title,
        content,
        dry_run=dry_run,
        format_=format_,
    )


def add_note_for_company(
    transport: Transport,
    domain: str,
    title: str,
    content: str,
    *,
    dry_run: bool = False,
    strict: bool = True,
    format_: str = "plaintext",
) -> NoteResult:
    resolved = resolve_one_company(transport, domain, strict=strict)
    return _add_note(
        transport,
        "companies",
        resolved.record,
        title,
        content,
        dry_run=dry_run,
        format_=format_,
    )


def contact_intake(
    transport: Transport,
    name: str,
    email: str,
    *,
    phone: str | None = None,
    company_domain: str | None = None,
    location: str | None = None,
    country_code: str | None = None,
    notes: str | None = None,
    phone_country_code: str | None = None,
    note_title: str = "Contact intake",
    dry_run: bool = False,
) -> IntakeResult:
    """Upsert person, ensure/link company, optionally add a note, read back."""
    parts = name.strip().split(maxsplit=1)
    fields: dict[str, Any] = {}
    if parts:
        fields["first_name"] = parts[0]
    if len(parts) > 1:
        fields["last_name"] = parts[1]
    if phone:
        fields["phone"] = phone
        fields["phone_country_code"] = phone_country_code or country_code or "US"
    if location:
        fields["location"] = location
        fields["country_code"] = country_code or "US"
    if company_domain:
        fields["company_domain"] = company_domain
    person_result = ensure_person(transport, email, fields, dry_run=dry_run)
    company: Any | None = None
    company_created = False
    if company_domain:
        company_result = ensure_company(transport, company_domain, dry_run=dry_run)
        company, company_created = company_result.record, company_result.created
    note: Any | None = None
    if notes and not dry_run and person_result.record is not None:
        note = _add_note(
            transport,
            "people",
            person_result.record,
            note_title,
            notes,
            dry_run=False,
        ).note
    elif notes and dry_run:
        note = None
    return IntakeResult(
        person=person_result.record,
        company=company,
        note=note,
        person_created=person_result.created,
        company_created=company_created,
        record_url=person_result.record_url,
        warnings=person_result.warnings,
    )


def batch_upsert_people(
    transport: Transport,
    records: Iterable[Mapping[str, Any]],
    *,
    dry_run: bool = False,
) -> BatchResult:
    """Per-record upserts; continues past failures.

    Re-run with ``BatchResult.failed_records`` to resume: successes are not
    re-created because ``ensure_person`` is keyed on email.
    """
    results: list[BatchRecordResult] = []
    for record in records:
        record_map = dict(record)
        try:
            email = record_map.pop("email")
            outcome = ensure_person(transport, str(email), record_map, dry_run=dry_run)
            results.append(
                BatchRecordResult(
                    record,
                    "created" if outcome.created else "updated",
                    outcome.record,
                ),
            )
        except Exception as exc:  # noqa: BLE001 - per-record isolation is the contract
            results.append(BatchRecordResult(record, "failed", None, str(exc)))
    return BatchResult(results)


def find_people_missing(
    transport: Transport,
    field_name: str,
    *,
    limit: int = 50,
) -> list[Any]:
    """Read-only: people whose ``field_name`` has no values."""
    return [
        r
        for r in transport.list_all("people", limit=limit)
        if not has_field(r, field_name)
    ]


def apply_updates(
    transport: Transport,
    updates: Iterable[PersonUpdate | Mapping[str, Any]],
    *,
    dry_run: bool = False,
    strict: bool = True,
) -> list[Any]:
    """Apply a reviewed set of person updates with read-back verification."""
    out: list[Any] = []
    for item in updates:
        update = item if isinstance(item, PersonUpdate) else _coerce_update(item)
        if update.record_id:
            record: Any = transport.get("people", update.record_id)
        elif update.name_or_email:
            record = resolve_one_person(
                transport,
                update.name_or_email,
                strict=strict,
            ).record
        else:
            msg = "update needs record_id or name_or_email"
            raise WorkflowError(
                msg,
                code="validation_error",
            )
        values, _ = build_person_values(
            update.fields,
            existing_name=record_name(record),
            existing_emails=record_emails(record),
        )
        record_out, _preview = _update_record(
            transport,
            "people",
            record,
            values,
            dry_run=dry_run,
        )
        out.append(record_out)
    return out


def _coerce_update(item: Mapping[str, Any]) -> PersonUpdate:
    fields = item.get("fields") or {
        k: v
        for k, v in item.items()
        if k not in {"record_id", "name_or_email", "email"}
    }
    return PersonUpdate(
        fields=dict(fields),
        record_id=item.get("record_id"),
        name_or_email=item.get("name_or_email") or item.get("email"),
    )
