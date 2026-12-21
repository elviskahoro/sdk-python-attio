"""CodSpeed benchmarks for the generated SDK's request/response pipeline.

Run with ``uv run pytest tests/benchmarks --codspeed``. Without ``--codspeed``
each benchmark runs once as a plain test.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from _bench_data import encode, json_response, person_record
from attio import SDK, errors

PAGE_SIZE = 50
QUERY_PAGE = encode({"data": [person_record(i) for i in range(PAGE_SIZE)]})
SINGLE_RECORD = encode({"data": person_record(0)})
FILTER_ERROR = encode(
    {
        "status_code": 400,
        "type": "invalid_request_error",
        "code": "filter_error",
        "message": "Unknown attribute slug: emial_addresses",
    },
)
PEOPLE_FILTER = {
    "$and": [
        {"email_addresses": {"email_domain": {"$eq": "example.com"}}},
        {"name": {"full_name": {"$contains": "Ada"}}},
    ],
}
PEOPLE_SORTS = [{"attribute": "name", "field": "last_name", "direction": "asc"}]
CREATE_VALUES = {
    "name": [
        {"first_name": "Ada", "last_name": "Lovelace", "full_name": "Ada Lovelace"},
    ],
    "email_addresses": ["ada@example.com", "a.lovelace@work.example.org"],
    "job_title": ["Head of Analytical Engines"],
    "company": [{"target_object": "companies", "domains": [{"domain": "example.com"}]}],
    "lead_score": [42],
}


def _fixed(status: int, body: bytes):
    def router(_request: httpx.Request) -> httpx.Response:
        return json_response(status, body)

    return router


def test_sdk_construction(benchmark):
    client = httpx.Client(transport=httpx.MockTransport(_fixed(200, SINGLE_RECORD)))

    @benchmark
    def build() -> SDK:
        return SDK(api_key="bench-key", client=client)

    client.close()


def test_records_query_page(benchmark, make_sdk):
    """List a 50-record page of people: request body + large response parsing."""
    sdk = make_sdk(_fixed(200, QUERY_PAGE))

    def run():
        return sdk.records.post_v2_objects_object_records_query(
            object="people",
            filter_=PEOPLE_FILTER,
            sorts=PEOPLE_SORTS,
            limit=50,
        )

    response = benchmark(run)
    assert len(response.data) == PAGE_SIZE


def test_records_query_page_async(benchmark, make_sdk):
    sdk = make_sdk(_fixed(200, QUERY_PAGE))
    loop = asyncio.new_event_loop()

    def run():
        return loop.run_until_complete(
            sdk.records.post_v2_objects_object_records_query_async(
                object="people",
                filter_=PEOPLE_FILTER,
                sorts=PEOPLE_SORTS,
                limit=50,
            ),
        )

    try:
        response = benchmark(run)
    finally:
        loop.close()
    assert len(response.data) == PAGE_SIZE


def test_records_get(benchmark, make_sdk):
    """Fetch one record: per-call overhead of the request pipeline."""
    sdk = make_sdk(_fixed(200, SINGLE_RECORD))

    def run():
        return sdk.records.get_v2_objects_object_records_record_id_(
            object="people",
            record_id="bf071e1f-6035-429d-b874-d83ea64e0000",
        )

    response = benchmark(run)
    assert response.data.id.record_id.endswith("0000")


def test_records_create(benchmark, make_sdk):
    """Create a person: request model validation and JSON body serialization."""
    sent: list[bytes] = []

    def router(request: httpx.Request) -> httpx.Response:
        sent.append(request.content)
        return json_response(200, SINGLE_RECORD)

    sdk = make_sdk(router)

    def run():
        return sdk.records.post_v2_objects_object_records(
            object="people",
            data={"values": CREATE_VALUES},
        )

    benchmark(run)
    assert json.loads(sent[-1])["data"]["values"]["lead_score"] == [42]


def test_records_query_filter_error(benchmark, make_sdk):
    """A 400 response: error model parsing and exception construction."""
    sdk = make_sdk(_fixed(400, FILTER_ERROR))

    def run():
        try:
            sdk.records.post_v2_objects_object_records_query(
                object="people",
                filter_={"emial_addresses": "ada@example.com"},
            )
        except errors.PostV2ObjectsObjectRecordsQueryFilterError as exc:
            return exc
        pytest.fail("expected a filter error")

    exc = benchmark(run)
    assert exc.data.code == "filter_error"
