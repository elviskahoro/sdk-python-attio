"""Read-back verification: a successful write that did not stick is a failure."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .errors import VerificationError
from .phone import PhoneNumber, phone_digits_match
from .records import Record, Transport, record_field_values, record_id_of


def _scalar(item: object) -> object:
    if isinstance(item, Mapping):
        return (
            item.get("full_name")
            or item.get("email_address")
            or item.get("original_phone_number")
            or item.get("domain")
            or item.get("value")
            or item
        )
    for attr in (
        "full_name",
        "email_address",
        "original_phone_number",
        "domain",
        "value",
    ):
        value = getattr(item, attr, None)
        if value is not None:
            return value
    return item


def verify_fields(transport_record: Record, expected_values: Mapping[str, Any]) -> None:
    """Assert ``transport_record`` (already read back) holds every expected value."""
    record_id = record_id_of(transport_record)
    for field_name, expected in expected_values.items():
        stored = record_field_values(transport_record, field_name)
        if field_name == "phone_numbers":
            exp_list = expected if isinstance(expected, list) else [expected]
            ok = any(
                (
                    phone_digits_match(s, exp)
                    if isinstance(exp, PhoneNumber)
                    else phone_digits_match(s, _as_phone(exp))
                )
                for s in stored
                for exp in exp_list
            )
            if not ok:
                raise VerificationError(
                    field_name,
                    exp_list,
                    [_scalar(s) for s in stored],
                    record_id,
                )
        elif field_name == "email_addresses":
            stored_emails = {str(_scalar(s)).casefold() for s in stored}
            expected_emails = {
                str(_scalar(e) if not isinstance(e, str) else e).casefold()
                for e in (expected if isinstance(expected, list) else [expected])
            }
            expected_emails = {
                str(e.get("email_address") if isinstance(e, dict) else e).casefold()
                for e in (expected if isinstance(expected, list) else [expected])
            }
            if not stored_emails:
                raise VerificationError(
                    field_name,
                    sorted(expected_emails),
                    [],
                    record_id,
                )
            if not expected_emails <= stored_emails:
                raise VerificationError(
                    field_name,
                    sorted(expected_emails),
                    sorted(stored_emails),
                    record_id,
                )
        elif field_name == "name":
            stored_names = {str(_scalar(s)).casefold() for s in stored}
            expected_names = {
                str(e.get("full_name") if isinstance(e, dict) else e).casefold()
                for e in (expected if isinstance(expected, list) else [expected])
            }
            if not expected_names <= stored_names:
                raise VerificationError(
                    field_name,
                    sorted(expected_names),
                    sorted(stored_names),
                    record_id,
                )
        else:
            stored_scalars = [_scalar(s) for s in stored]
            expected_scalars = [
                e.get("domain") if isinstance(e, dict) and "domain" in e else _scalar(e)
                for e in (expected if isinstance(expected, list) else [expected])
            ]
            if not all(e in stored_scalars for e in expected_scalars):
                raise VerificationError(
                    field_name,
                    expected_scalars,
                    stored_scalars,
                    record_id,
                )


def _as_phone(value: object) -> PhoneNumber:
    if isinstance(value, PhoneNumber):
        return value
    if isinstance(value, dict):
        from .phone import normalize_phone

        original = str(value.get("original_phone_number") or "")
        try:
            return normalize_phone(original, value.get("country_code"))
        except Exception:  # noqa: BLE001 - fall back to digit comparison below
            from .phone import COUNTRY_CALLING_CODES, _digits

            digits = _digits(original)
            cc = value.get("country_code")
            calling = COUNTRY_CALLING_CODES.get(str(cc).upper(), "") if cc else ""
            return PhoneNumber(
                original=original,
                e164=f"+{digits}",
                country_code=cc,
                national_digits=digits.removeprefix(calling) or digits,
            )
    from .phone import normalize_phone

    return normalize_phone(str(value))


def read_back_and_verify(
    transport: Transport,
    object_name: str,
    record: Record,
    expected_values: Mapping[str, Any],
) -> Record:
    record_id = record_id_of(record)
    if record_id is None:
        msg = "<record_id>"
        raise VerificationError(msg, "a record id", None)
    fresh = transport.get(object_name, record_id)
    verify_fields(fresh, expected_values)
    return fresh
