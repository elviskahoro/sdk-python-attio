"""CodSpeed benchmarks for the ``attio`` CLI workflows on top of the real SDK.

Run with ``uv run pytest tests/benchmarks --codspeed``.
"""

from __future__ import annotations

import json

import httpx
from _bench_data import encode, json_response, person_record

from attio_cli.people import upsert_person
from attio_cli.query import PersonUpsertQuery
from attio_cli.workflows import search_people

SEARCH_PAGE = encode({"data": [person_record(i) for i in range(25)]})
ONE_MATCH = encode({"data": [person_record(7)]})
SINGLE_RECORD = encode({"data": person_record(7)})


def test_cli_people_search(benchmark, make_sdk):
    """``attio people search``: filter building, query, JSON result envelope."""
    sdk = make_sdk(lambda _request: json_response(200, SEARCH_PAGE))

    def run():
        result = search_people(
            None,
            sdk,
            name="Ada",
            email_domain="example.com",
            limit=50,
        )
        return json.dumps(result, ensure_ascii=False, indent=2)

    output = benchmark(run)
    assert json.loads(output)["success"] is True


def test_cli_people_upsert_existing(benchmark, make_sdk):
    """``attio people upsert`` on an existing person: query, get, then put."""

    def router(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/records/query"):
            return json_response(200, ONE_MATCH)
        return json_response(200, SINGLE_RECORD)

    sdk = make_sdk(router)
    query = PersonUpsertQuery(
        email="ada7@example.com",
        first_name="Ada",
        last_name="Lovelace",
        job_title="Head of Analytical Engines",
        phone="+44 20 7946 0958",
        phone_country_code="GB",
        linkedin="https://linkedin.com/in/ada7",
        company_domain="example.com",
    )

    result = benchmark(upsert_person, query, sdk)
    assert result["action"] == "updated"
