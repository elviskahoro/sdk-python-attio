"""Fake in-memory transport for attio_workflows tests (no network)."""

from __future__ import annotations

from types import SimpleNamespace as NS
from typing import Any


def make_record(record_id: str, values: dict[str, Any] | None = None, web_url: str | None = None) -> Any:
    return NS(
        id=NS(record_id=record_id),
        values=dict(values or {}),
        web_url=web_url or f"https://example.attio.com/records/{record_id}",
    )


class FakeTransport:
    def __init__(self, people=None, companies=None):
        self.people = list(people or [])
        self.companies = list(companies or [])
        self.calls: list[str] = []
        self.notes: list[dict[str, Any]] = []
        self._counter = 0

    def _store(self, object_name):
        return self.people if object_name == "people" else self.companies

    def _next_id(self, prefix):
        self._counter += 1
        return f"{prefix}-{self._counter}"

    def search(self, object_name, filter_, limit=50):
        self.calls.append("search")
        store = self._store(object_name)
        if not filter_:
            return list(store)
        if "email_addresses" in filter_:
            want = str(filter_["email_addresses"]).casefold()
            return [r for r in store if any(
                str(e.get("email_address") if isinstance(e, dict) else getattr(e, "email_address", "") or "").casefold() == want
                for e in r.values.get("email_addresses", [])
            )]
        if "name" in filter_:
            needle = filter_["name"]["full_name"]["$contains"].casefold()
            out = []
            for r in store:
                for n in r.values.get("name", []):
                    full = n.get("full_name") if isinstance(n, dict) else getattr(n, "full_name", "")
                    if needle in str(full).casefold():
                        out.append(r)
            return out
        if "domains" in filter_:
            want = str(filter_["domains"]).casefold()
            return [r for r in store if any(
                str(d.get("domain") if isinstance(d, dict) else getattr(d, "domain", "") or "").casefold() == want
                for d in r.values.get("domains", [])
            )]
        return list(store)

    def list_all(self, object_name, limit=50):
        self.calls.append("list_all")
        return list(self._store(object_name))

    def get(self, object_name, record_id):
        self.calls.append("get")
        for r in self._store(object_name):
            if r.id.record_id == record_id:
                return r
        raise AssertionError(f"no such record {record_id}")

    def create(self, object_name, values):
        self.calls.append("create")
        record = make_record(self._next_id(object_name), dict(values))
        self._store(object_name).append(record)
        return record

    def update(self, object_name, record_id, values):
        self.calls.append("update")
        record = self.get(object_name, record_id)
        # get() appended a call; keep semantics simple for order assertions by tests
        record.values.update(dict(values))
        return record

    def create_note(self, parent_object, parent_record_id, title, content, format_="plaintext"):
        self.calls.append("create_note")
        note = {"parent_object": parent_object, "parent_record_id": parent_record_id, "title": title, "content": content}
        self.notes.append(note)
        return NS(**note, id=NS(note_id="note-1"))

    def list_notes(self, parent_object, parent_record_id, limit=100, offset=0):
        return [n for n in self.notes if n["parent_record_id"] == parent_record_id]


def person(record_id="person-1", email="ada@example.com", name="Ada Lovelace"):
    values: dict[str, Any] = {"email_addresses": [{"email_address": email}]}
    if name:
        first, _, last = name.partition(" ")
        values["name"] = [{"first_name": first, "last_name": last, "full_name": name}]
    return make_record(record_id, values)
