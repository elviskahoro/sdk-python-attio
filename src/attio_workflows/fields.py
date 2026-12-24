"""Translate friendly field inputs into Attio ``values`` payloads."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from .errors import WorkflowError
from .phone import PhoneNumber, normalize_phone
from .resolve import normalize_domain


def _name_value(full_name: str) -> list[dict[str, str]]:
    parts = full_name.strip().split(maxsplit=1)
    if not parts:
        msg = "name must not be empty"
        raise WorkflowError(
            msg,
            code="validation_error",
            field="name",
        )
    return [
        {
            "first_name": parts[0],
            "last_name": parts[1] if len(parts) > 1 else "",
            "full_name": full_name.strip(),
        },
    ]


def build_person_values(  # noqa: PLR0912, PLR0915 - one branch per friendly field
    fields: Mapping[str, Any],
    *,
    email: str | None = None,
    phone_country_code: str | None = None,
    preserve_phone_original: bool = False,
    existing_name: str | None = None,
    existing_emails: list[str] | None = None,
) -> tuple[dict[str, Any], PhoneNumber | None]:
    """Friendly keys: name, first_name, last_name, job_title, phone, linkedin,
    email_addresses/additional_emails, location+country_code, company_domain, notes.
    Unknown keys pass through as already-formatted Attio values (must be lists).
    """
    values: dict[str, Any] = {}
    phone_number: PhoneNumber | None = None
    # Names
    if fields.get("first_name") or fields.get("last_name"):
        # Preserve the omitted component of an existing name: the PUT
        # overwrites the whole name attribute, so an empty component here
        # would silently delete it.
        existing_parts = (existing_name or "").strip().split(maxsplit=1)
        first = str(
            fields.get("first_name") or (existing_parts[0] if existing_parts else ""),
        )
        last = str(
            fields.get("last_name")
            or (existing_parts[1] if len(existing_parts) > 1 else ""),
        )
        values["name"] = [
            {
                "first_name": first,
                "last_name": last,
                "full_name": " ".join(p for p in (first.strip(), last.strip()) if p),
            },
        ]
    elif fields.get("name"):
        values["name"] = _name_value(str(fields["name"]))
    # Emails
    emails: list[str] = []
    if email:
        emails.append(email)
    raw_emails = fields.get("email_addresses") or fields.get("additional_emails") or []
    is_additional = "additional_emails" in fields and not fields.get("email_addresses")
    if isinstance(raw_emails, str):
        raw_emails = [raw_emails]
    for item in raw_emails:
        emails.append(
            str(item.get("email_address") if isinstance(item, Mapping) else item),
        )
    if is_additional and existing_emails:
        # additional_emails adds to (never replaces) existing addresses; the
        # PUT overwrites the whole multiselect, so merge before writing.
        emails = [*existing_emails, *emails]
    if emails:
        seen: set[str] = set()
        deduped = [
            e for e in emails if not (e.casefold() in seen or seen.add(e.casefold()))
        ]
        values["email_addresses"] = [{"email_address": e} for e in deduped]
    # Phone
    if fields.get("phone") is not None:
        cc = (
            fields.get("phone_country_code")
            or phone_country_code
            or fields.get("country_code")
        )
        phone_number = normalize_phone(str(fields["phone"]), str(cc) if cc else None)
        values["phone_numbers"] = [
            phone_number.attio_value(preserve_original=preserve_phone_original),
        ]
    if fields.get("job_title"):
        values["job_title"] = [fields["job_title"]]
    if fields.get("linkedin"):
        handle = str(fields["linkedin"]).strip()
        match = re.match(
            r"^https?://(?:www\.)?linkedin\.com/in/([^/?#]+)",
            handle,
            re.I,
        )
        values["linkedin"] = [
            f"https://www.linkedin.com/in/{match.group(1).rstrip('/') if match else handle.rstrip('/')}",
        ]
    if fields.get("location"):
        country = fields.get("country_code") or fields.get("location_country_code")
        if not country:
            msg = "country_code is required with location"
            raise WorkflowError(
                msg,
                code="validation_error",
                field="country_code",
            )
        parts = [p.strip() for p in str(fields["location"]).split(",")]
        values["primary_location"] = [
            {
                "line_1": None,
                "line_2": None,
                "line_3": None,
                "line_4": None,
                "locality": parts[0] if parts else None,
                "region": parts[1] if len(parts) > 1 else None,
                "postcode": None,
                "country_code": str(country).upper(),
                "latitude": None,
                "longitude": None,
            },
        ]
    if fields.get("company_domain"):
        values["associated_company"] = [
            {
                "target_object": "companies",
                "domains": [
                    {"domain": normalize_domain(str(fields["company_domain"]))},
                ],
            },
        ]
    if fields.get("notes"):
        values["notes"] = [fields["notes"]]
    handled = {
        "name",
        "first_name",
        "last_name",
        "email_addresses",
        "additional_emails",
        "phone",
        "phone_country_code",
        "job_title",
        "linkedin",
        "location",
        "country_code",
        "location_country_code",
        "company_domain",
        "notes",
    }
    for key, value in fields.items():
        if key not in handled:
            if not isinstance(value, list):
                msg = f"field {key!r} must be a list of Attio values"
                raise WorkflowError(
                    msg,
                    code="validation_error",
                    field=key,
                )
            values[key] = value
    return values, phone_number


def build_company_values(
    domain: str,
    values: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        k: (list(v) if isinstance(v, list) else v) for k, v in (values or {}).items()
    }
    out.pop("domains", None)
    out["domains"] = [{"domain": normalize_domain(domain)}]
    return out
