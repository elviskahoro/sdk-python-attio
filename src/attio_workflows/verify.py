"""Read-back verification: a successful write that did not stick is a failure."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .errors import VerificationError
from .phone import PhoneNumber, phone_digits_match
from .records import Record, Transport, record_field_values, record_id_of


def _get(item: object, key: str) -> object:
    return item.get(key) if isinstance(item, Mapping) else getattr(item, key, None)


def _scalar(item: object) -> object:
    # Key-presence / non-None checks, never truthiness: False and 0 are
    # legitimate stored values (checkboxes, numbers).
    for key in (
        "full_name",
        "email_address",
        "original_phone_number",
        "domain",
        "value",
    ):
        if isinstance(item, Mapping):
            if key in item and item[key] is not None:
                return item[key]
        else:
            value = getattr(item, key, None)
            if value is not None:
                return value
    return item


_LOCATION_KEYS = ("locality", "region", "postcode", "country_code")


def _matches(expected: object, stored: object) -> bool:
    """Semantic comparison for structured values (locations, record refs)."""
    if isinstance(expected, Mapping) and "locality" in expected:
        # Location: response models add metadata fields; compare the
        # addressed components that were supplied.
        return all(
            _get(stored, k) == v
            for k, v in expected.items()
            if k in _LOCATION_KEYS and v is not None
        )
    if isinstance(expected, Mapping) and (
        "domains" in expected or "target_record_id" in expected
    ):
        # Record reference: a domain selector reads back as target_record_id.
        expected_id = expected.get("target_record_id")
        if expected_id is not None:
            return str(
                _get(stored, "target_record_id") or _get(stored, "record_id") or "",
            ) == str(expected_id)
        domains = expected.get("domains") or []
        want = {
            str(
                _scalar(d)
                if not isinstance(d, Mapping)
                else d.get("domain") or _scalar(d),
            ).casefold()
            for d in domains
        }
        raw_domains = _get(stored, "domains")
        stored_list = raw_domains if isinstance(raw_domains, list) else []
        stored_domains = {
            str(
                d.get("domain")
                if isinstance(d, Mapping)
                else _get(d, "domain") or _scalar(d),
            ).casefold()
            for d in stored_list
        }
        if stored_domains:
            return bool(want & stored_domains)
        # Read-back only carries the linked record id; a present link is
        # the strongest check available from the record itself.
        return bool(_get(stored, "target_record_id") or _get(stored, "record_id"))
    return _scalar(expected) == _scalar(stored)


def verify_fields(transport_record: Record, expected_values: Mapping[str, Any]) -> None:
    """Assert ``transport_record`` (already read back) holds every expected value."""
    record_id = record_id_of(transport_record)
    for field_name, expected in expected_values.items():
        stored = record_field_values(transport_record, field_name)
        if isinstance(expected, list) and not expected:
            # Clear operation: only verifies when the field is now empty.
            if stored:
                raise VerificationError(
                    field_name,
                    [],
                    [_scalar(s) for s in stored],
                    record_id,
                )
            continue
        if field_name == "phone_numbers":
            exp_list = expected if isinstance(expected, list) else [expected]
            # Every requested number must be present; one match must not
            # mask a partially applied multi-number update.
            ok = all(
                any(
                    phone_digits_match(s, exp)
                    if isinstance(exp, PhoneNumber)
                    else phone_digits_match(s, _as_phone(exp))
                    for s in stored
                )
                for exp in exp_list
            ) and (bool(exp_list) or not stored)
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
            exp_list = expected if isinstance(expected, list) else [expected]
            expected_scalars = [
                e.get("domain") if isinstance(e, dict) and "domain" in e else _scalar(e)
                for e in exp_list
            ]
            # An empty expected list is a clear operation: it only verifies
            # when the stored field is actually empty.
            cleared = not exp_list and not stored
            if not cleared and not all(
                any(_matches(e, s) for s in stored) for e in exp_list
            ):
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
