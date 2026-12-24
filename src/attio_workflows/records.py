"""Record extraction helpers and the transport protocol."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Protocol, runtime_checkable

RECORD_QUERY_LIMIT = 50


@runtime_checkable
class Transport(Protocol):
    """Minimal sync transport the workflows run against.

    ``AttioTransport`` adapts the generated SDK; tests supply fakes with the
    same methods and no network.
    """

    def search(self, object_name: str, filter_: dict[str, Any], limit: int = RECORD_QUERY_LIMIT) -> Sequence[Any]: ...
    def get(self, object_name: str, record_id: str) -> Any: ...
    def create(self, object_name: str, values: dict[str, Any]) -> Any: ...
    def update(self, object_name: str, record_id: str, values: dict[str, Any]) -> Any: ...
    def create_note(self, parent_object: str, parent_record_id: str, title: str, content: str, format_: str = "plaintext") -> Any: ...
    def list_notes(self, parent_object: str, parent_record_id: str, limit: int = 100, offset: int = 0) -> Sequence[Any]: ...
    def list_all(self, object_name: str, limit: int = RECORD_QUERY_LIMIT) -> Sequence[Any]: ...


def record_id_of(record: Any) -> str | None:
    if isinstance(record, Mapping):
        rid = record.get("record_id") or record.get("id")
        if isinstance(rid, Mapping):
            rid = rid.get("record_id")
        return str(rid) if rid else None
    rid = getattr(record, "id", None)
    value = getattr(rid, "record_id", rid)
    return str(value) if value else None


def record_values(record: Any) -> Mapping[str, Any]:
    if isinstance(record, Mapping):
        values = record.get("values")
        return values if isinstance(values, Mapping) else record
    values = getattr(record, "values", None)
    return values if isinstance(values, Mapping) else {}


def record_url_of(record: Any) -> str | None:
    if isinstance(record, Mapping):
        url = record.get("web_url") or record.get("record_url")
        return str(url) if url else None
    url = getattr(record, "web_url", None) or getattr(record, "record_url", None)
    return str(url) if url else None


def _attr(item: Any, name: str) -> Any:
    if isinstance(item, Mapping):
        return item.get(name)
    return getattr(item, name, None)


def record_name(record: Any) -> str | None:
    for item in record_values(record).get("name") or []:
        full = _attr(item, "full_name")
        if full:
            return str(full)
        parts = [p for p in (_attr(item, "first_name"), _attr(item, "last_name")) if p]
        if parts:
            return " ".join(str(p) for p in parts)
    return None


def record_emails(record: Any) -> list[str]:
    emails: list[str] = []
    for item in record_values(record).get("email_addresses") or []:
        email = _attr(item, "email_address")
        if email:
            emails.append(str(email))
    return emails


def record_field_values(record: Any, field_name: str) -> list[Any]:
    return list(record_values(record).get(field_name) or [])


def has_field(record: Any, field_name: str) -> bool:
    values = record_field_values(record, field_name)
    return any(v is not None and v != "" and v != [] for v in values)
