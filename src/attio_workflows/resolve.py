"""Resolve exactly one person/company by identity; never guess on ambiguity."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .errors import AmbiguousError, Candidate, NotFoundError, WorkflowError
from .records import (
    RECORD_QUERY_LIMIT,
    Record,
    Transport,
    record_emails,
    record_id_of,
    record_name,
)


@dataclass
class ResolveResult:
    record: Any
    warnings: list[dict[str, Any]]


def normalize_domain(domain: str) -> str:
    value = domain.strip().casefold().lstrip("@")
    value = re.sub(r"^https?://", "", value).split("/")[0]
    if not value or "." not in value or " " in value:
        msg = f"invalid domain: {domain!r}"
        raise WorkflowError(
            msg,
            code="validation_error",
            field="domain",
        )
    return value


def normalize_email(email: str) -> str:
    value = email.strip().casefold()
    if not value or "@" not in value:
        msg = "email must be a non-empty email address"
        raise WorkflowError(
            msg,
            code="validation_error",
            field="email",
        )
    return value


def _candidate(record: Record) -> Candidate:
    emails = record_emails(record)
    return Candidate(
        record_id=record_id_of(record),
        name=record_name(record),
        email=emails[0] if emails else None,
    )


def _resolve(
    matches: list[Record],
    *,
    query: str,
    kind: str,
    strict: bool,
) -> ResolveResult:
    matches = list(matches)
    if not matches:
        msg = f"No {kind} matches {query!r}."
        raise NotFoundError(msg, field="identity")
    if len(matches) == 1:
        return ResolveResult(matches[0], [])
    if strict:
        msg = (
            f"{len(matches)} {kind}s match {query!r}; refusing to guess. "
            "Disambiguate by email, name or domain."
        )
        raise AmbiguousError(
            msg,
            [_candidate(m) for m in matches],
        )
    return ResolveResult(
        matches[0],
        [
            {
                "code": "multiple_matches_selected_first",
                "message": f"{len(matches)} {kind}s match {query!r}; picked the first (record {record_id_of(matches[0])}).",
                "field": "identity",
                "retryable": False,
            },
        ],
    )


def resolve_one_person(
    transport: Transport,
    name_or_email: str,
    *,
    strict: bool = True,
    limit: int = RECORD_QUERY_LIMIT,
) -> ResolveResult:
    query = name_or_email.strip()
    if not query:
        msg = "name_or_email must not be empty"
        raise WorkflowError(
            msg,
            code="validation_error",
            field="identity",
        )
    if "@" in query:
        filter_: dict[str, Any] = {"email_addresses": normalize_email(query)}
    else:
        filter_ = {"name": {"full_name": {"$contains": query}}}
    return _resolve(
        list(transport.search("people", filter_, limit=limit)),
        query=query,
        kind="person",
        strict=strict,
    )


def resolve_one_company(
    transport: Transport,
    domain: str,
    *,
    strict: bool = True,
    limit: int = RECORD_QUERY_LIMIT,
) -> ResolveResult:
    normalized = normalize_domain(domain)
    return _resolve(
        list(transport.search("companies", {"domains": normalized}, limit=limit)),
        query=normalized,
        kind="company",
        strict=strict,
    )


def find_person_by_email(transport: Transport, email: str) -> list[Any]:
    return list(transport.search("people", {"email_addresses": normalize_email(email)}))


def find_company_by_domain(transport: Transport, domain: str) -> list[Any]:
    return list(transport.search("companies", {"domains": normalize_domain(domain)}))
