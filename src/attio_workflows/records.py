"""Record extraction helpers and the transport protocol."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol, TypeAlias, runtime_checkable

RECORD_QUERY_LIMIT = 50

# A record is an SDK model instance or a plain mapping; helpers accept both.
Record: TypeAlias = Any


@runtime_checkable
class Transport(Protocol):
    """Minimal sync transport the workflows run against.

    ``AttioTransport`` adapts the generated SDK; tests supply fakes with the
    same methods and no network.
    """

    def search(
        self,
        object_name: str,
        filter_: dict[str, Any],
        limit: int = RECORD_QUERY_LIMIT,
    ) -> Sequence[Record]: ...
    def get(self, object_name: str, record_id: str) -> Record: ...
    def create(
        self,
        object_name: str,
        values: dict[str, Any],
    ) -> Record: ...
    def update(
        self,
        object_name: str,
        record_id: str,
        values: dict[str, Any],
    ) -> Record: ...
    def create_note(
        self,
        parent_object: str,
        parent_record_id: str,
        title: str,
        content: str,
        format_: str = "plaintext",
    ) -> Record: ...
    def list_notes(
        self,
        parent_object: str,
        parent_record_id: str,
        limit: int = 100,
        offset: int = 0,
    ) -> Sequence[Record]: ...
    def list_all(
        self,
        object_name: str,
        limit: int = RECORD_QUERY_LIMIT,
    ) -> Sequence[Record]: ...


def record_id_of(record: Record) -> str | None:
    if isinstance(record, Mapping):
        rid = record.get("record_id") or record.get("id")
        if isinstance(rid, Mapping):
            rid = rid.get("record_id")
        return str(rid) if rid else None
    rid = getattr(record, "id", None)
    value = getattr(rid, "record_id", rid)
    return str(value) if value else None


def record_values(record: Record) -> Mapping[str, Any]:
    if isinstance(record, Mapping):
        values = record.get("values")
        return values if isinstance(values, Mapping) else record
    values = getattr(record, "values", None)
    return values if isinstance(values, Mapping) else {}


def record_url_of(record: Record) -> str | None:
    if isinstance(record, Mapping):
        url = record.get("web_url") or record.get("record_url")
        return str(url) if url else None
    url = getattr(record, "web_url", None) or getattr(record, "record_url", None)
    return str(url) if url else None


def _attr(item: Record, name: str) -> object:
    if isinstance(item, Mapping):
        return item.get(name)
    return getattr(item, name, None)


def record_name(record: Record) -> str | None:
    for item in record_values(record).get("name") or []:
        full = _attr(item, "full_name")
        if full:
            return str(full)
        parts = [p for p in (_attr(item, "first_name"), _attr(item, "last_name")) if p]
        if parts:
            return " ".join(str(p) for p in parts)
    return None


def record_emails(record: Record) -> list[str]:
    emails: list[str] = []
    for item in record_values(record).get("email_addresses") or []:
        email = _attr(item, "email_address")
        if email:
            emails.append(str(email))
    return emails


def record_field_values(record: Record, field_name: str) -> list[Any]:
    return list(record_values(record).get(field_name) or [])


def has_field(record: Record, field_name: str) -> bool:
    values = record_field_values(record, field_name)
    return any(v is not None and v not in ("", []) for v in values)
