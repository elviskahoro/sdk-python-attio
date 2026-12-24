"""Opt-in live tests. Skipped unless ATTIO_WORKFLOWS_LIVE=1 and a real key is set.

Uses synthetic records only (person@example.com) in the target workspace.
"""

from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("ATTIO_WORKFLOWS_LIVE") != "1" or not os.environ.get("ATTIO_API_KEY"),
    reason="set ATTIO_WORKFLOWS_LIVE=1 (with ATTIO_API_KEY) to run live tests",
)


def test_live_set_person_phone():
    from attio_workflows import AttioWorkflows

    workflows = AttioWorkflows.from_env()
    result = workflows.ensure_person("person@example.com", {"name": "Live Test Person"})
    assert result.record is not None
    phone_result = workflows.set_person_phone("person@example.com", "+1 555-010-0000")
    assert phone_result.phone.e164 == "+15550100000"
