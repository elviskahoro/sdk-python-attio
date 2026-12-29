"""Auth status, link TTL, and preflight behavior for the standalone CLI."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from _attio_cli_helpers import FAKE_API_KEY

from attio_cli import auth as auth_mod
from attio_cli import main as cli_main


@pytest.fixture
def auth_state_file(monkeypatch, tmp_path):
    path = tmp_path / "auth.json"
    monkeypatch.setenv("ATTIO_AUTH_STATE_PATH", str(path))
    monkeypatch.delenv("ATTIO_API_KEY", raising=False)
    return path


@pytest.fixture
def oauth_env(monkeypatch):
    monkeypatch.setenv("ATTIO_CLIENT_ID", "client-id")
    monkeypatch.setenv("ATTIO_OAUTH_REDIRECT_URI", "https://example.com/callback")


def test_auth_status_authorized_when_api_key_present(monkeypatch, capsys):
    monkeypatch.setenv("ATTIO_API_KEY", FAKE_API_KEY)
    assert cli_main.main(["auth", "status"]) == 0
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["meta"]["auth"]["state"] == "authorized"


def test_auth_status_pending_with_ttl(monkeypatch, auth_state_file, oauth_env, capsys):
    pending = auth_mod.create_auth_link()
    assert cli_main.main(["auth", "status"]) == 0
    envelope = json.loads(capsys.readouterr().out)
    auth_meta = envelope["meta"]["auth"]
    assert auth_meta["state"] == "pending"
    assert auth_meta["authorization_url"] == pending.authorization_url
    assert auth_meta["ttl_seconds"] > 0
    assert auth_meta["expires_at"] is not None


def test_expired_link_is_not_reported_as_pending(monkeypatch, auth_state_file, oauth_env):
    pending = auth_mod.create_auth_link()
    stale = auth_mod.PendingAuth(
        state=pending.state,
        code_verifier=pending.code_verifier,
        authorization_url=pending.authorization_url,
        created_at=pending.created_at - timedelta(hours=1),
        expires_at=datetime.now(UTC) - timedelta(seconds=30),
    )
    auth_mod._save_pending_auth(stale)
    snapshot = auth_mod.auth_snapshot()
    assert snapshot.state == "expired"
    assert snapshot.authorization_url is None


def test_auth_link_regenerates_expired_in_one_step(
    monkeypatch, auth_state_file, oauth_env, capsys
):
    pending = auth_mod.create_auth_link()
    stale = auth_mod.PendingAuth(
        state=pending.state,
        code_verifier=pending.code_verifier,
        authorization_url=pending.authorization_url,
        created_at=pending.created_at - timedelta(hours=1),
        expires_at=datetime.now(UTC) - timedelta(seconds=5),
    )
    auth_mod._save_pending_auth(stale)
    assert cli_main.main(["auth", "link"]) == 0
    envelope = json.loads(capsys.readouterr().out)
    new_url = envelope["meta"]["auth"]["authorization_url"]
    assert new_url != pending.authorization_url
    assert envelope["meta"]["auth"]["ttl_seconds"] > 0


def test_search_preflight_includes_auth_meta_when_pending(
    monkeypatch, auth_state_file, oauth_env, capsys
):
    auth_mod.create_auth_link()
    status = cli_main.main(["people", "search", "ada@example.com"])
    envelope = json.loads(capsys.readouterr().out)
    assert status == 1
    assert "search Attio" in envelope["errors"][0]["message"]
    assert envelope["meta"]["auth"]["state"] == "pending"
    assert envelope["meta"]["auth"]["authorization_url"]


def test_missing_key_preflight_when_no_oauth_config(monkeypatch, capsys, auth_state_file):
    monkeypatch.delenv("ATTIO_CLIENT_ID", raising=False)
    monkeypatch.delenv("ATTIO_OAUTH_REDIRECT_URI", raising=False)
    status = cli_main.main(["people", "upsert", "ada@example.com"])
    envelope = json.loads(capsys.readouterr().out)
    assert status == 1
    assert envelope["errors"][0]["code"] == "missing_api_key"


def test_auth_link_requires_oauth_env(monkeypatch, capsys, auth_state_file):
    monkeypatch.delenv("ATTIO_CLIENT_ID", raising=False)
    monkeypatch.delenv("ATTIO_OAUTH_REDIRECT_URI", raising=False)
    status = cli_main.main(["auth", "link"])
    envelope = json.loads(capsys.readouterr().out)
    assert status == 1
    assert envelope["errors"][0]["code"] == "oauth_not_configured"


@pytest.mark.parametrize(
    "api_key",
    [
        "↓" + ("x" * 655),
        "a" * 129,
        "short",
        ("a" * 32) + "\n" + ("b" * 32),
    ],
)
def test_malformed_api_key_returns_invalid_api_key_envelope(
    monkeypatch,
    capsys,
    api_key: str,
):
    monkeypatch.setenv("ATTIO_API_KEY", api_key)
    status = cli_main.main(["people", "search", "--name", "test", "--limit", "1"])
    envelope = json.loads(capsys.readouterr().out)
    assert status == 1
    error = envelope["errors"][0]
    assert error["code"] == "invalid_api_key"
    assert "malformed" in error["message"]
    assert error["field"] == "ATTIO_API_KEY"
    assert "UnicodeEncodeError" not in error["error_type"]