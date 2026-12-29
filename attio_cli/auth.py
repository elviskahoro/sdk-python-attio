"""Attio credential resolution, OAuth link TTL, and auth preflight for agents."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlencode

from .people import CLIError

AuthState = Literal["authorized", "pending", "expired", "unauthorized"]
EXPORT_KEYWORD_LENGTH = 6
DEFAULT_LINK_TTL_SECONDS = 900
AUTHORIZE_URL = "https://app.attio.com/authorize"
STATE_VERSION = 1
API_KEY_MIN_LENGTH = 20
API_KEY_MAX_LENGTH = 128

_INFISICAL_HINT = (
    "Prefer setting ATTIO_API_KEY in the environment (for example via Infisical). "
)
_LINK_FIX = (
    "Run `attio auth link` to open a fresh authorization URL with a visible expiry."
)


@dataclass(frozen=True)
class PendingAuth:
    """Persisted OAuth authorize flow; no secrets in CLI output except the public URL."""

    state: str
    code_verifier: str
    authorization_url: str
    created_at: datetime
    expires_at: datetime


@dataclass(frozen=True)
class AuthSnapshot:
    state: AuthState
    expires_at: datetime | None
    authorization_url: str | None
    ttl_seconds: int | None


def _parse_quoted_dotenv_value(value: str, path: Path, line_number: int) -> str:
    quote = value[0]
    end = 1
    escaped = False
    while end < len(value):
        char = value[end]
        if char == quote and not escaped:
            break
        escaped = char == "\\" and not escaped
        end += 1
    if end == len(value):
        msg = "invalid_dotenv"
        raise CLIError(
            msg,
            f"{path.name}:{line_number} has an unterminated ATTIO_API_KEY value.",
            field="ATTIO_API_KEY",
        )
    trailing = value[end + 1 :].strip()
    if trailing and not trailing.startswith("#"):
        msg = "invalid_dotenv"
        raise CLIError(
            msg,
            f"{path.name}:{line_number} has unexpected text after ATTIO_API_KEY.",
            field="ATTIO_API_KEY",
        )
    parsed = value[1:end]
    if quote == '"':
        escapes = {"\\": "\\", '"': '"', "n": "\n", "r": "\r", "t": "\t"}
        parsed = re.sub(
            r'\\([\\"nrt])',
            lambda match, escape_map=escapes: escape_map[match.group(1)],
            parsed,
        )
    else:
        parsed = parsed.replace("\\'", "'").replace("\\\\", "\\")
    return parsed


def _dotenv_api_key(path: Path) -> str | None:
    try:
        lines = path.read_text().splitlines()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        msg = "credential_file_error"
        raise CLIError(
            msg,
            f"Could not read {path.name}: {exc.__class__.__name__}.",
        ) from None
    for line_number, line in enumerate(lines, start=1):
        candidate = line.strip()
        if (
            candidate.startswith("export")
            and len(candidate) > EXPORT_KEYWORD_LENGTH
            and candidate[EXPORT_KEYWORD_LENGTH].isspace()
        ):
            candidate = candidate[EXPORT_KEYWORD_LENGTH:].lstrip()
        name, separator, raw_value = candidate.partition("=")
        if not separator or name.strip() != "ATTIO_API_KEY":
            continue
        value = raw_value.lstrip()
        if value.startswith(("'", '"')):
            return _parse_quoted_dotenv_value(value, path, line_number)
        comment = re.search(r"(?:^|\s)#", value)
        if comment:
            value = value[: comment.start()]
        return value.rstrip()
    return None


def load_api_key() -> str | None:
    """Read ATTIO_API_KEY from the environment or local dotenv files only."""
    value = os.environ.get("ATTIO_API_KEY")
    if value and value.strip():
        return value.strip()

    cwd = Path.cwd()
    for dotenv_path in (cwd / ".env.local", cwd / ".env"):
        value = _dotenv_api_key(dotenv_path)
        if value and value.strip():
            return value.strip()
    return None


def _auth_state_path() -> Path:
    override = os.environ.get("ATTIO_AUTH_STATE_PATH", "").strip()
    if override:
        return Path(override).expanduser()
    cwd_file = Path.cwd() / ".attio-auth.json"
    if cwd_file.exists():
        return cwd_file
    config_home = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(config_home).expanduser() if config_home else Path.home() / ".config"
    return base / "attio" / "auth-pending.json"


def _link_ttl_seconds() -> int:
    raw = os.environ.get("ATTIO_AUTH_LINK_TTL_SECONDS", "").strip()
    if not raw:
        return DEFAULT_LINK_TTL_SECONDS
    try:
        ttl = int(raw)
    except ValueError:
        return DEFAULT_LINK_TTL_SECONDS
    return max(60, ttl)


def _parse_iso_dt(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _load_pending_auth() -> PendingAuth | None:
    path = _auth_state_path()
    try:
        raw = json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError, OSError, UnicodeDecodeError):
        return None
    if not isinstance(raw, dict) or raw.get("version") != STATE_VERSION:
        return None
    created = raw.get("created_at")
    expires = raw.get("expires_at")
    if not all(
        isinstance(raw.get(key), str)
        for key in (
            "state",
            "code_verifier",
            "authorization_url",
            "created_at",
            "expires_at",
        )
    ):
        return None
    created_at = _parse_iso_dt(str(created))
    expires_at = _parse_iso_dt(str(expires))
    if created_at is None or expires_at is None:
        return None
    return PendingAuth(
        state=str(raw["state"]),
        code_verifier=str(raw["code_verifier"]),
        authorization_url=str(raw["authorization_url"]),
        created_at=created_at,
        expires_at=expires_at,
    )


def _save_pending_auth(pending: PendingAuth) -> None:
    path = _auth_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": STATE_VERSION,
        "state": pending.state,
        "code_verifier": pending.code_verifier,
        "authorization_url": pending.authorization_url,
        "created_at": pending.created_at.astimezone(UTC).isoformat(),
        "expires_at": pending.expires_at.astimezone(UTC).isoformat(),
    }
    path.write_text(json.dumps(payload, indent=2) + "\n")


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _oauth_config() -> tuple[str, str]:
    client_id = os.environ.get("ATTIO_CLIENT_ID", "").strip()
    redirect_uri = os.environ.get("ATTIO_OAUTH_REDIRECT_URI", "").strip()
    if not client_id or not redirect_uri:
        msg = "oauth_not_configured"
        raise CLIError(
            msg,
            "OAuth link flow requires ATTIO_CLIENT_ID and ATTIO_OAUTH_REDIRECT_URI "
            "in the environment. "
            + _INFISICAL_HINT
            + "Otherwise export ATTIO_API_KEY directly.",
        )
    return client_id, redirect_uri


def _build_authorization_url(*, state: str, code_challenge: str) -> str:
    client_id, redirect_uri = _oauth_config()
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    scope = os.environ.get("ATTIO_OAUTH_SCOPE", "").strip()
    if scope:
        params["scope"] = scope
    token_level = os.environ.get("ATTIO_OAUTH_TOKEN_LEVEL", "").strip()
    if token_level:
        params["token_level"] = token_level
    return f"{AUTHORIZE_URL}?{urlencode(params)}"


def create_auth_link(*, regenerate: bool = False) -> PendingAuth:
    """Create or return a non-expired authorization link; regenerate replaces expired links."""
    existing = _load_pending_auth()
    now = datetime.now(UTC)
    if existing is not None and existing.expires_at > now and not regenerate:
        return existing

    ttl = _link_ttl_seconds()
    verifier = secrets.token_urlsafe(32)
    state = secrets.token_urlsafe(16)
    url = _build_authorization_url(
        state=state,
        code_challenge=_pkce_challenge(verifier),
    )
    pending = PendingAuth(
        state=state,
        code_verifier=verifier,
        authorization_url=url,
        created_at=now,
        expires_at=now + timedelta(seconds=ttl),
    )
    _save_pending_auth(pending)
    return pending


def auth_snapshot() -> AuthSnapshot:
    """Current auth phase for status output; never returns a known-expired URL as pending."""
    api_key = load_api_key()
    if api_key:
        try:
            normalize_api_key(api_key)
        except CLIError:
            return AuthSnapshot(
                state="unauthorized",
                expires_at=None,
                authorization_url=None,
                ttl_seconds=None,
            )
        return AuthSnapshot(
            state="authorized",
            expires_at=None,
            authorization_url=None,
            ttl_seconds=None,
        )

    pending = _load_pending_auth()
    now = datetime.now(UTC)
    if pending is None:
        return AuthSnapshot(
            state="unauthorized",
            expires_at=None,
            authorization_url=None,
            ttl_seconds=None,
        )
    if pending.expires_at <= now:
        return AuthSnapshot(
            state="expired",
            expires_at=pending.expires_at,
            authorization_url=None,
            ttl_seconds=0,
        )
    remaining = int((pending.expires_at - now).total_seconds())
    return AuthSnapshot(
        state="pending",
        expires_at=pending.expires_at,
        authorization_url=pending.authorization_url,
        ttl_seconds=max(0, remaining),
    )


def _auth_meta(snapshot: AuthSnapshot) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "state": snapshot.state,
        "expires_at": (
            snapshot.expires_at.astimezone(UTC).isoformat()
            if snapshot.expires_at
            else None
        ),
        "ttl_seconds": snapshot.ttl_seconds,
        "authorization_url": snapshot.authorization_url,
    }
    return meta


def auth_status_envelope() -> dict[str, Any]:
    snapshot = auth_snapshot()
    return {
        "success": True,
        "partial_success": False,
        "action": "auth_status",
        "record_id": None,
        "warnings": [],
        "skipped_fields": [],
        "errors": [],
        "meta": {
            "output_schema_version": "v1",
            "auth": _auth_meta(snapshot),
        },
    }


def auth_link_envelope(*, regenerate: bool = False) -> dict[str, Any]:
    pending = create_auth_link(regenerate=regenerate)
    now = datetime.now(UTC)
    ttl = max(0, int((pending.expires_at - now).total_seconds()))
    snapshot = AuthSnapshot(
        state="pending",
        expires_at=pending.expires_at,
        authorization_url=pending.authorization_url,
        ttl_seconds=ttl,
    )
    return {
        "success": True,
        "partial_success": False,
        "action": "auth_link",
        "record_id": None,
        "warnings": [],
        "skipped_fields": [],
        "errors": [],
        "meta": {
            "output_schema_version": "v1",
            "auth": _auth_meta(snapshot),
        },
    }


def _preflight_message(snapshot: AuthSnapshot, *, for_search: bool) -> str:
    verb = "search Attio" if for_search else "call the Attio API"
    if snapshot.state == "expired":
        return (
            f"Cannot {verb}: the last authorization link expired"
            f" at {snapshot.expires_at.astimezone(UTC).isoformat() if snapshot.expires_at else 'unknown'}. "
            + _INFISICAL_HINT
            + _LINK_FIX
        )
    if snapshot.state == "pending":
        return (
            f"Cannot {verb} yet: authorization is pending. "
            f"Open the authorization_url in meta (expires in {snapshot.ttl_seconds}s). "
            + _INFISICAL_HINT
            + "After approval, ensure ATTIO_API_KEY is exported before retrying."
        )
    return f"Cannot {verb}: ATTIO_API_KEY is not set. " + _INFISICAL_HINT + _LINK_FIX


def _malformed_api_key_message(length: int) -> str:
    return (
        f"ATTIO_API_KEY looks malformed (len={length}); fetch the plain key from "
        "Infisical /elviskahoro or fix Conductor secret injection "
        "(https://github.com/SanhedrinTech/ai/issues/307)."
    )


def normalize_api_key(api_key: str) -> str:
    """Reject corrupted keys before Authorization headers are built."""
    normalized = api_key.strip()
    length = len(normalized)
    if length < API_KEY_MIN_LENGTH or length > API_KEY_MAX_LENGTH:
        raise CLIError(
            "invalid_api_key",
            _malformed_api_key_message(length),
            field="ATTIO_API_KEY",
        )
    if any(ch.isspace() for ch in normalized):
        raise CLIError(
            "invalid_api_key",
            _malformed_api_key_message(length),
            field="ATTIO_API_KEY",
        )
    try:
        normalized.encode("latin-1")
    except UnicodeEncodeError as exc:
        msg = "invalid_api_key"
        raise CLIError(
            msg,
            _malformed_api_key_message(length),
            field="ATTIO_API_KEY",
        ) from exc
    return normalized


def preflight_api_key(
    api_key: str | None,
    *,
    for_search: bool = False,
) -> str:
    """Resolve API key or raise CLIError with auth state and the exact fix."""
    if api_key:
        return normalize_api_key(api_key)

    snapshot = auth_snapshot()
    if snapshot.state == "expired":
        code = "auth_expired"
    elif snapshot.state == "pending":
        code = "auth_pending"
    else:
        code = "missing_api_key"

    raise CLIError(
        code,
        _preflight_message(snapshot, for_search=for_search),
        auth_meta=_auth_meta(snapshot),
    )
