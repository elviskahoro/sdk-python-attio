"""``.rwx/roborev.yml`` must read the shared ``code-review`` vault, never Kilo.

The ``roborev`` vault (``KILO_*`` vars/secret) was deleted from the
elviskahoro RWX org, so any reference to it fails config resolution before
a review starts (#209). Like linear-inbox, roborev gets its free-only
``GATEWAY_MODELS`` var and ``AI_GATEWAY_API_KEY`` secret from the shared
``code-review`` vault via the ``elviskahoro/roborev`` package.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
ROBOREV_YML = ROOT / ".rwx" / "roborev.yml"
KILO = re.compile(r"vaults\.roborev|vaults\[.roborev.\]|KILO_")


def test_roborev_yml_uses_code_review_vault() -> None:
    doc = yaml.safe_load(ROBOREV_YML.read_text(encoding="utf-8"))
    tasks = {t.get("key"): t for t in doc["tasks"]}
    roborev = tasks["roborev"]
    assert str(roborev["call"]).startswith("elviskahoro/roborev ")
    with_ = roborev["with"]
    assert with_["gateway-models"] == "${{ vaults['code-review'].vars.GATEWAY_MODELS }}"
    assert (
        with_["gateway-api-key"]
        == "${{ vaults['code-review'].secrets.AI_GATEWAY_API_KEY }}"
    )
    assert with_["repository"] == "elviskahoro/sdk-python-attio"


def test_no_kilo_vault_references_remain() -> None:
    offenders = []
    candidates = sorted((ROOT / ".rwx").glob("*.y*ml"))
    candidates += [ROOT / ".roborev.toml", ROOT / "AGENTS.md"]
    for path in candidates:
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if KILO.search(line):
                offenders.append(f"{path.relative_to(ROOT)}:{n}: {line.strip()}")
    assert not offenders, offenders
