"""Attio-shaped payloads and mock-transport helpers for the benchmarks."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx

WORKSPACE_ID = "14beef7a-99f7-4534-a87e-70b564330a4c"
PEOPLE_OBJECT_ID = "97052eb9-e65e-443f-a297-f2d9a4a7f795"
ACTOR = {"type": "workspace-member", "id": "50cf242c-7fa3-4cad-87d0-75b1af71c57b"}
ACTIVE_FROM = "2023-01-01T15:00:00.000000000Z"


def _value(attribute_type: str, **fields: Any) -> dict[str, Any]:
    return {
        "active_from": ACTIVE_FROM,
        "active_until": None,
        "created_by_actor": ACTOR,
        "attribute_type": attribute_type,
        **fields,
    }


def person_record(index: int) -> dict[str, Any]:
    """A people record shaped like Attio's API output, with common attributes."""
    first, last = f"Ada{index}", f"Lovelace{index}"
    email = f"ada{index}@example.com"
    return {
        "id": {
            "workspace_id": WORKSPACE_ID,
            "object_id": PEOPLE_OBJECT_ID,
            "record_id": f"bf071e1f-6035-429d-b874-d83ea64e{index:04d}",
        },
        "created_at": "2022-11-21T13:22:49.061281000Z",
        "web_url": f"https://app.attio.com/acme/person/{index}",
        "values": {
            "name": [
                _value(
                    "personal-name",
                    first_name=first,
                    last_name=last,
                    full_name=f"{first} {last}",
                ),
            ],
            "email_addresses": [
                _value(
                    "email-address",
                    original_email_address=email,
                    email_address=email,
                    email_domain="example.com",
                    email_root_domain="example.com",
                    email_local_specifier=f"ada{index}",
                ),
                _value(
                    "email-address",
                    original_email_address=f"a.lovelace{index}@work.example.org",
                    email_address=f"a.lovelace{index}@work.example.org",
                    email_domain="work.example.org",
                    email_root_domain="example.org",
                    email_local_specifier=f"a.lovelace{index}",
                ),
            ],
            "job_title": [_value("text", value="Head of Analytical Engines")],
            "description": [
                _value("text", value="Met at the conference; follow up next quarter."),
            ],
            "company": [
                _value(
                    "record-reference",
                    target_object="companies",
                    target_record_id="99a4bd4e-cf1b-4f3a-8a2b-3f2d4c5b6a70",
                ),
            ],
            "linkedin": [_value("text", value=f"https://linkedin.com/in/ada{index}")],
            "lead_score": [_value("number", value=float(index % 100))],
            "newsletter": [_value("checkbox", value=index % 2 == 0)],
            "last_contacted": [_value("timestamp", value=ACTIVE_FROM)],
            "created_by": [
                _value(
                    "actor-reference",
                    referenced_actor_type="workspace-member",
                    referenced_actor_id=ACTOR["id"],
                ),
            ],
        },
    }


def encode(payload: Any) -> bytes:
    return json.dumps(payload).encode()


Router = Callable[[httpx.Request], httpx.Response]


def json_response(status: int, body: bytes) -> httpx.Response:
    return httpx.Response(
        status,
        content=body,
        headers={"content-type": "application/json"},
    )
