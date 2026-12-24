"""SDK-backed transport and credential handling (environment only)."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any, cast

from .errors import WorkflowError, raise_for_envelope
from .records import RECORD_QUERY_LIMIT, Record

if TYPE_CHECKING:
    from collections.abc import Sequence

    from attio import SDK


class MissingCredentialsError(WorkflowError):
    code = "missing_api_key"


def api_key_from_env() -> str:
    """Read ``ATTIO_API_KEY`` from the environment; never accepts/prints a key arg."""
    value = os.environ.get("ATTIO_API_KEY", "").strip()
    if not value:
        msg = "ATTIO_API_KEY is not set in the environment."
        raise MissingCredentialsError(msg)
    return value


def _unwrap(response: Record) -> Record:
    data = getattr(response, "data", response)
    if isinstance(data, dict) and "success" in data and "partial_success" in data:
        raise_for_envelope(data)
        return data.get("meta", {}).get("record") or data
    return data


class AttioTransport:
    """Adapt a generated ``attio.SDK`` client (or a duck-typed fake) to Transport."""

    def __init__(self, client: SDK) -> None:
        """Bind the SDK client (or duck-typed fake) to this transport."""
        self._client = client

    @classmethod
    def from_env(cls) -> AttioTransport:
        from attio import SDK

        return cls(SDK(oauth2=api_key_from_env()))

    def search(
        self,
        object_name: str,
        filter_: dict[str, Any],
        limit: int = RECORD_QUERY_LIMIT,
    ) -> Sequence[Any]:
        response = self._client.records.post_v2_objects_object_records_query(
            object=object_name,
            filter_=filter_,
            limit=limit,
        )
        return list(_unwrap(response))

    def list_all(
        self,
        object_name: str,
        limit: int = RECORD_QUERY_LIMIT,
    ) -> Sequence[Any]:
        return self.search(object_name, {}, limit=limit)

    def get(self, object_name: str, record_id: str) -> Record:
        return _unwrap(
            self._client.records.get_v2_objects_object_records_record_id_(
                object=object_name,
                record_id=record_id,
            ),
        )

    def create(self, object_name: str, values: dict[str, Any]) -> Record:
        return _unwrap(
            self._client.records.post_v2_objects_object_records(
                object=object_name,
                data={"values": values},
            ),
        )

    def update(
        self,
        object_name: str,
        record_id: str,
        values: dict[str, Any],
    ) -> Record:
        return _unwrap(
            self._client.records.put_v2_objects_object_records_record_id_(
                object=object_name,
                record_id=record_id,
                data={"values": values},
            ),
        )

    def create_note(
        self,
        parent_object: str,
        parent_record_id: str,
        title: str,
        content: str,
        format_: str = "plaintext",
    ) -> Record:
        return _unwrap(
            self._client.notes.post_v2_notes(
                data=cast(
                    "Any",
                    {
                        "parent_object": parent_object,
                        "parent_record_id": parent_record_id,
                        "title": title,
                        "content": content,
                        "format_": format_,
                    },
                ),
            ),
        )

    def list_notes(
        self,
        parent_object: str,
        parent_record_id: str,
        limit: int = 100,
        offset: int = 0,
    ) -> Sequence[Any]:
        return list(
            _unwrap(
                self._client.notes.get_v2_notes(
                    parent_object=parent_object,
                    parent_record_id=parent_record_id,
                    limit=limit,
                    offset=offset,
                ),
            ),
        )
