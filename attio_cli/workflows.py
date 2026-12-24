"""People, company, note and record workflows for the standalone CLI."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, cast

from .people import (
    RECORD_QUERY_LIMIT,
    CLIError,
    RecordLike,
    RecordResponseLike,
    _build_core_values,
    _build_optional_values,
    _emails_from_record,
    _format_domain,
    _format_name,
    _format_phone,
    _is_uniqueness_conflict,
    _record_id,
    _record_name_parts,
    _result_envelope,
    _uniqueness_conflict_error,
    _validation_warnings,
    _write_with_optional_fallback,
    normalize_emails,
)

if TYPE_CHECKING:
    from attio import SDK
    from attio.models import (
        PatchV2NotesNoteIDDataTypedDict,
    )

    from .query import (
        CompanyPayload,
        NoteAddPayload,
        NoteListPayload,
        NoteUpdatePayload,
        PersonAddPhoneQuery,
        PersonUpsertQuery,
        RecordUpsertPayload,
    )


def _success_envelope(
    action: str,
    *,
    record_id: str | None = None,
    results: list[Any] | None = None,
    **meta: object,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {"output_schema_version": "v1", **meta}
    if results is not None:
        metadata["results"] = [_jsonable(item) for item in results]
    return {
        "success": True,
        "partial_success": False,
        "action": action,
        "record_id": record_id,
        "warnings": [],
        "skipped_fields": [],
        "errors": [],
        "meta": metadata,
    }


def _jsonable(value: object) -> object:
    """Convert SDK models and test doubles to JSON-compatible structures."""
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return model_dump(mode="json", by_alias=True)
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if hasattr(value, "__dict__"):
        return {key: _jsonable(item) for key, item in vars(value).items()}
    return value


def _query_records(
    client: SDK,
    object_name: str,
    filter_: dict[str, Any],
    limit: int = RECORD_QUERY_LIMIT,
) -> list[Any]:
    response = client.records.post_v2_objects_object_records_query(
        object=object_name,
        filter_=filter_,
        limit=limit,
    )
    return list(response.data)


def _normalized_email(email: str) -> str:
    normalized = email.strip().casefold()
    if not normalized or "@" not in normalized:
        msg = "email must be a non-empty email address"
        msg_0 = "validation_error"
        raise CLIError(
            msg_0,
            msg,
            field="email",
        )
    return normalized


def search_people(
    email: str | None,
    client: SDK,
    *,
    name: str | None = None,
    email_domain: str | None = None,
    company: str | None = None,
    limit: int = RECORD_QUERY_LIMIT,
) -> dict[str, Any]:
    conditions: list[dict[str, Any]] = []
    identity: dict[str, Any] = {}
    if email is not None:
        normalized = _normalized_email(email)
        conditions.append({"email_addresses": normalized})
        identity["email"] = normalized
    if name is not None and name.strip():
        identity["name"] = name.strip()
        conditions.append({"name": {"full_name": {"$contains": name.strip()}}})
    if email_domain is not None and email_domain.strip():
        domain = email_domain.strip().casefold().lstrip("@")
        if not domain:
            code = "validation_error"
            msg = "email domain must not be empty"
            raise CLIError(code, msg, field="email_domain")
        identity["email_domain"] = domain
        conditions.append(
            {"email_addresses": {"email_domain": {"$eq": domain}}},
        )
    if company is not None and company.strip():
        identity["company"] = company.strip()
        conditions.append(
            {
                "path": [["people", "company"], ["companies", "name"]],
                "constraints": {"value": {"$contains": company.strip()}},
            },
        )
    if not conditions:
        code = "validation_error"
        msg = "people search needs an email, --name, --email-domain or --company"
        raise CLIError(code, msg, field="filters")
    if limit < 1:
        code = "validation_error"
        msg = "limit must be at least 1"
        raise CLIError(code, msg, field="limit")
    effective_limit = min(limit, RECORD_QUERY_LIMIT)
    filter_ = conditions[0] if len(conditions) == 1 else {"$and": conditions}
    matches = _query_records(client, "people", filter_, effective_limit)
    result = _success_envelope("searched", results=matches, identity=identity)
    if len(matches) == effective_limit:
        result["partial_success"] = True
        result["warnings"].append(
            {
                "code": "search_result_limit_reached",
                "message": f"The search returned its {effective_limit}-record limit; additional matches may exist.",
                "field": "limit",
                "retryable": False,
            },
        )
    return result


def add_person(query: PersonUpsertQuery, client: SDK) -> dict[str, Any]:
    email = query.email.strip()
    normalized = _normalized_email(email)
    query = query.model_copy(update={"email": email})
    matches = _query_records(client, "people", {"email_addresses": normalized})
    if matches:
        msg = "duplicate_identity"
        raise CLIError(
            msg,
            f"A person already matches email '{normalized}'; use people update or people upsert.",
            field="email",
        )

    warnings, skipped = _validation_warnings(query)
    core = _build_core_values(query)
    optional = _build_optional_values(query)

    def create(values: dict[str, Any]) -> RecordResponseLike:
        return client.records.post_v2_objects_object_records(
            object="people",
            data={"values": values},
        )

    try:
        response, write_warnings, write_skipped = _write_with_optional_fallback(
            create,
            core,
            optional,
            strict=query.strict,
        )
    except Exception as exc:
        if _is_uniqueness_conflict(exc):
            conflict = _uniqueness_conflict_error(exc, query)
            msg = "duplicate_identity"
            raise CLIError(
                msg,
                str(conflict),
                field="email",
            ) from None
        raise
    return _result_envelope(
        action="created",
        record=response.data,
        warnings=[*warnings, *write_warnings],
        skipped=[*skipped, *write_skipped],
    )


def _phone_only_update(
    query: PersonUpsertQuery,
    client: SDK,
    normalized_email: str,
    warnings: list[dict[str, Any]],
    skipped: list[dict[str, str]],
) -> dict[str, Any] | None:
    """Delegate a phone-only update to attio_workflows; None means use legacy."""
    only_phone = (
        query.phone is not None
        and not any(
            value is not None
            for value in (
                query.first_name,
                query.last_name,
                query.job_title,
                query.linkedin,
                query.location,
                query.country_code,
                query.company_domain,
                query.notes,
            )
        )
        and not query.additional_emails
        and not query.replace_emails
        and not skipped
    )
    if not only_phone:
        return None
    from attio_workflows import AttioTransport, set_person_phone
    from attio_workflows.errors import (
        AmbiguousError as _Ambiguous,
        NotFoundError as _NotFound,
        WorkflowError as _WorkflowError,
    )

    try:
        delegated = set_person_phone(
            AttioTransport(client),
            normalized_email,
            query.phone or "",
            country_code=query.phone_country_code or "US",
            preserve_original=True,
        )
    except _NotFound as exc:
        msg_1 = "record_not_found"
        raise CLIError(msg_1, str(exc), field="email") from None
    except _Ambiguous as exc:
        msg_1 = "multiple_matches"
        raise CLIError(msg_1, str(exc), field="email") from None
    except _WorkflowError as exc:
        if exc.code != "invalid_value":
            raise CLIError(exc.code, str(exc), field=exc.field) from None
        return None  # fall through to the legacy path
    return _result_envelope(
        action="updated",
        record=delegated.person,
        warnings=[*warnings, *delegated.warnings],
        skipped=list(skipped),
    )


def update_person(query: PersonUpsertQuery, client: SDK) -> dict[str, Any]:
    email = query.email.strip()
    normalized = _normalized_email(email)
    query = query.model_copy(update={"email": email})
    has_changes = (
        any(
            value is not None
            for value in (
                query.first_name,
                query.last_name,
                query.job_title,
                query.phone,
                query.phone_country_code,
                query.linkedin,
                query.location,
                query.country_code,
                query.company_domain,
                query.notes,
            )
        )
        or bool(query.additional_emails)
        or query.replace_emails
    )
    if not has_changes:
        msg = "provide at least one field to update in addition to the email identity."
        msg_0 = "validation_error"
        raise CLIError(
            msg_0,
            msg,
        )
    warnings, skipped = _validation_warnings(query)
    # Phone-only updates delegate to the shared attio_workflows implementation
    # (resolve -> write -> read-back verify), preserving the CLI envelope.
    delegated_envelope = _phone_only_update(
        query,
        client,
        normalized,
        warnings,
        skipped,
    )
    if delegated_envelope is not None:
        return delegated_envelope
    matches = _query_records(client, "people", {"email_addresses": normalized})
    if not matches:
        msg_0 = "record_not_found"
        raise CLIError(
            msg_0,
            f"No person matches email '{normalized}'.",
            field="email",
        )
    if len(matches) != 1:
        msg_0 = "multiple_matches"
        raise CLIError(
            msg_0,
            f"{len(matches)} people match email '{normalized}'; update was not applied.",
            field="email",
        )

    record_id = _record_id(matches[0])
    existing = client.records.get_v2_objects_object_records_record_id_(
        object="people",
        record_id=record_id,
    ).data

    email_write: list[str] | None = None
    if query.replace_emails:
        email_write = normalize_emails([email, *query.additional_emails])
    elif query.additional_emails:
        email_write = normalize_emails(
            [*_emails_from_record(existing), email, *query.additional_emails],
        )

    core = _build_core_values(query, partial=True, email_addresses=email_write)
    if query.first_name is not None or query.last_name is not None:
        existing_first, existing_last = _record_name_parts(existing)
        name = _format_name(
            query.first_name if query.first_name is not None else existing_first,
            query.last_name if query.last_name is not None else existing_last,
        )
        if name:
            core["name"] = name
    optional = _build_optional_values(query)
    if not core and not optional:
        msg = "No valid person fields were supplied for the update."
        msg_0 = "validation_error"
        raise CLIError(
            msg_0,
            msg,
        )

    def update(values: dict[str, Any]) -> RecordResponseLike:
        return client.records.put_v2_objects_object_records_record_id_(
            object="people",
            record_id=record_id,
            data={"values": values},
        )

    try:
        response, write_warnings, write_skipped = _write_with_optional_fallback(
            update,
            core,
            optional,
            strict=query.strict,
        )
    except Exception as exc:
        if _is_uniqueness_conflict(exc):
            raise _uniqueness_conflict_error(exc, query) from None
        raise
    return _result_envelope(
        action="updated",
        record=response.data,
        warnings=[*warnings, *write_warnings],
        skipped=[*skipped, *write_skipped],
    )


_US_INTERNATIONAL_DIGITS = 11


def _phone_key(value: str) -> str:
    """Digits-only phone identity; a leading US ``1`` is not distinguishing."""
    digits = re.sub(r"\D", "", value)
    if len(digits) == _US_INTERNATIONAL_DIGITS and digits.startswith("1"):
        return digits[1:]
    return digits


def _existing_phone_values(record: RecordLike) -> list[dict[str, str]]:
    """Stored phone entries in the write shape people update accepts."""
    values: list[dict[str, str]] = []
    for entry in getattr(record, "values", {}).get("phone_numbers", []):
        if isinstance(entry, Mapping):
            original = entry.get("original_phone_number") or entry.get("phone_number")
            country_code = entry.get("country_code")
        else:
            original = getattr(entry, "original_phone_number", None) or getattr(
                entry,
                "phone_number",
                None,
            )
            country_code = getattr(entry, "country_code", None)
        if not original:
            continue
        value = {"original_phone_number": str(original)}
        if country_code and not str(original).startswith("+"):
            value["country_code"] = str(country_code).upper()
        values.append(value)
    return values


def add_person_phone(query: PersonAddPhoneQuery, client: SDK) -> dict[str, Any]:
    """Append one phone number to the one person matching email and/or name.

    Existing phone numbers are kept. Adding a number the person already has
    is a no-op. Zero or multiple matches fail without writing, because a
    name alone can match more than one person.
    """
    conditions: list[dict[str, Any]] = []
    if query.email:
        conditions.append({"email_addresses": _normalized_email(query.email)})
    if query.name:
        conditions.append({"name": {"full_name": {"$contains": query.name}}})
    filter_ = conditions[0] if len(conditions) == 1 else {"$and": conditions}
    matches = _query_records(client, "people", filter_)
    identity = query.email or query.name
    if not matches:
        msg_0 = "record_not_found"
        raise CLIError(
            msg_0,
            f"No person matches '{identity}'; phone number was not added.",
            field="email" if query.email else "name",
        )
    if len(matches) != 1:
        found = ", ".join(
            f"{_record_id(match)} ({', '.join(_emails_from_record(match)) or 'no email'})"
            for match in matches
        )
        msg_0 = "multiple_matches"
        raise CLIError(
            msg_0,
            f"{len(matches)} people match '{identity}': {found}. "
            "Refine with the other identity field; phone number was not added.",
            field="name",
        )
    record_id = _record_id(matches[0])
    existing = client.records.get_v2_objects_object_records_record_id_(
        object="people",
        record_id=record_id,
    ).data
    phones = _existing_phone_values(existing)
    new_phone = _format_phone(query.phone, query.phone_country_code)
    if new_phone is None:  # query validation already rejects this shape
        msg_0 = "validation_error"
        raise CLIError(msg_0, "Phone number could not be formatted.", field="phone")
    already_present = any(
        _phone_key(value["original_phone_number"])
        == _phone_key(new_phone[0]["original_phone_number"])
        for value in phones
    )
    if not already_present:
        client.records.put_v2_objects_object_records_record_id_(
            object="people",
            record_id=record_id,
            data={"values": {"phone_numbers": [*phones, *new_phone]}},
        )
        phones = [*phones, *new_phone]
    return _success_envelope(
        "updated",
        record_id=record_id,
        phone_numbers=[value["original_phone_number"] for value in phones],
        already_present=already_present,
    )


def _company_domain(value: str) -> str:
    normalized = _format_domain(value)
    if normalized is None:
        msg = "domain must be a valid fully qualified company domain."
        msg_0 = "validation_error"
        raise CLIError(
            msg_0,
            msg,
            field="domain",
        )
    return normalized


def _company_values(payload: CompanyPayload, domain: str) -> dict[str, list[Any]]:
    values = {key: list(value) for key, value in payload.values.items()}
    values["domains"] = [{"domain": domain}]
    return values


def search_companies(payload: CompanyPayload, client: SDK) -> dict[str, Any]:
    domain = _company_domain(payload.domain)
    matches = _query_records(client, "companies", {"domains": domain})
    result = _success_envelope("searched", results=matches, identity={"domain": domain})
    if len(matches) == RECORD_QUERY_LIMIT:
        result["partial_success"] = True
        result["warnings"].append(
            {
                "code": "search_result_limit_reached",
                "message": f"The search returned its {RECORD_QUERY_LIMIT}-record limit; additional matches may exist.",
                "field": "domain",
                "retryable": False,
            },
        )
    return result


def add_company(payload: CompanyPayload, client: SDK) -> dict[str, Any]:
    domain = _company_domain(payload.domain)
    matches = _query_records(client, "companies", {"domains": domain})
    if matches:
        msg = "duplicate_identity"
        raise CLIError(
            msg,
            f"A company already matches domain '{domain}'; use companies update.",
            field="domain",
        )
    try:
        response = client.records.post_v2_objects_object_records(
            object="companies",
            data={"values": _company_values(payload, domain)},
        )
    except Exception as exc:
        if _is_uniqueness_conflict(exc):
            msg = "duplicate_identity"
            raise CLIError(
                msg,
                f"A company already owns domain '{domain}'; no company was created.",
                field="domain",
            ) from None
        raise
    record = response.data
    return _success_envelope(
        "created",
        record_id=_record_id(record),
        company=_jsonable(record),
        domain=domain,
    )


def update_company(payload: CompanyPayload, client: SDK) -> dict[str, Any]:
    domain = _company_domain(payload.domain)
    if not payload.values:
        msg = "provide at least one company attribute in values to update."
        msg_0 = "validation_error"
        raise CLIError(
            msg_0,
            msg,
            field="values",
        )
    matches = _query_records(client, "companies", {"domains": domain})
    if not matches:
        msg = f"No company matches domain '{domain}'."
        msg_0 = "record_not_found"
        raise CLIError(
            msg_0,
            msg,
            field="domain",
        )
    if len(matches) != 1:
        msg = (
            f"{len(matches)} companies match domain '{domain}'; update was not applied."
        )
        msg_0 = "multiple_matches"
        raise CLIError(
            msg_0,
            msg,
            field="domain",
        )
    record_id = _record_id(matches[0])
    # The matching domain is only the lookup key. Omitting it from the write
    # preserves any other domains on the company while PUT replaces supplied
    # multiselect attributes instead of appending duplicate values.
    response = client.records.put_v2_objects_object_records_record_id_(
        object="companies",
        record_id=record_id,
        data={"values": {key: list(value) for key, value in payload.values.items()}},
    )
    record = response.data
    return _success_envelope(
        "updated",
        record_id=_record_id(record),
        company=_jsonable(record),
        domain=domain,
    )


def list_notes(payload: NoteListPayload, client: SDK) -> dict[str, Any]:
    response = client.notes.get_v2_notes(
        parent_object=payload.parent_object,
        parent_record_id=payload.parent_record_id,
        limit=payload.limit,
        offset=payload.offset,
    )
    return _success_envelope(
        "listed",
        results=list(response.data),
        parent={
            "object": payload.parent_object,
            "record_id": payload.parent_record_id,
        },
        limit=payload.limit,
        offset=payload.offset,
    )


def add_note(payload: NoteAddPayload, client: SDK) -> dict[str, Any]:
    response = client.notes.post_v2_notes(
        data={
            "parent_object": payload.parent_object,
            "parent_record_id": payload.parent_record_id,
            "title": payload.title,
            "content": payload.content,
            "format_": payload.format,
        },
    )
    note = response.data
    note_id = note.id.note_id
    return _success_envelope(
        "created",
        record_id=note_id,
        note_id=note_id,
        note=_jsonable(note),
    )


def upsert_record(payload: RecordUpsertPayload, client: SDK) -> dict[str, Any]:
    response = client.records.put_v2_objects_object_records(
        object=payload.object,
        matching_attribute=payload.matching_attribute,
        data={"values": {key: list(value) for key, value in payload.values.items()}},
    )
    record = response.data
    return _success_envelope(
        "upserted",
        record_id=_record_id(record),
        record=_jsonable(record),
        object=payload.object,
        matching_attribute=payload.matching_attribute,
    )


def update_note(payload: NoteUpdatePayload, client: SDK) -> dict[str, Any]:
    data = payload.model_dump(exclude={"note_id"}, exclude_none=True, by_alias=True)
    response = client.notes.patch_v2_notes_note_id_(
        note_id=payload.note_id,
        data=cast("PatchV2NotesNoteIDDataTypedDict", data),
    )
    note = response.data
    note_id = note.id.note_id
    return _success_envelope(
        "updated",
        record_id=note_id,
        note_id=note_id,
        note=_jsonable(note),
    )
