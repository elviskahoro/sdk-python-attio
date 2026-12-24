"""Entry point for the standalone ``attio`` command (also installed as ``gtm-attio``)."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from attio import SDK
from attio._version import __version__
from pydantic import BaseModel, ValidationError

from .people import RECORD_QUERY_LIMIT, CLIError, error_envelope, execute_upsert
from .query import (
    CompanyPayload,
    NoteAddPayload,
    NoteListPayload,
    NoteUpdatePayload,
    PersonAddPhoneQuery,
    PersonUpsertQuery,
    RecordUpsertPayload,
)
from .workflows import (
    add_company,
    add_note,
    add_person,
    add_person_phone,
    list_notes,
    search_companies,
    search_people,
    update_company,
    update_note,
    update_person,
    upsert_record,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

EXPORT_KEYWORD_LENGTH = 6
# Both console scripts run this module; usage and --version echo the one invoked.
PROG_NAMES = ("attio", "gtm-attio")
DEFAULT_PROG = "attio"


def _prog() -> str:
    invoked = Path(sys.argv[0]).stem if sys.argv else ""
    return invoked if invoked in PROG_NAMES else DEFAULT_PROG


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=_prog(),
        description="A standalone Attio CLI for agent-friendly people, company, note and record workflows.",
        epilog=(
            "Credentials: ATTIO_API_KEY from the process environment takes priority, "
            "then .env.local and .env in the current working directory."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    groups = parser.add_subparsers(dest="resource", required=True)
    people = groups.add_parser("people", help="Manage people records")
    people_commands = people.add_subparsers(dest="operation", required=True)

    search = people_commands.add_parser(
        "search",
        help="Find people by email, name, email domain or company",
        description="Read-only search; filters combine with AND.",
    )
    search.add_argument("email", nargs="?", help="Exact email address to find")
    search.add_argument("--name", help="Case-insensitive substring match on full name")
    search.add_argument(
        "--email-domain",
        help="Exact email domain match (mail.example.com != example.com)",
    )
    search.add_argument(
        "--company",
        help="Case-insensitive substring match on linked company name",
    )
    search.add_argument(
        "--limit",
        type=int,
        default=RECORD_QUERY_LIMIT,
        help=f"Maximum records to return (default and cap: {RECORD_QUERY_LIMIT})",
    )

    for operation, summary in (
        ("upsert", "Create or update a person using email as the identity key"),
        ("add", "Create a person; fail if the email already exists"),
        ("update", "Update exactly one person matching the email"),
    ):
        command = people_commands.add_parser(
            operation,
            help=summary,
            description=f"{summary}. Writes are applied immediately.",
        )
        command.add_argument(
            "email",
            nargs="?",
            help="Email identity (unless --json supplies an email field)",
        )
        command.add_argument(
            "--add-email",
            action="append",
            dest="additional_emails",
            default=None,
            help="Extra email to store; repeat for multiple addresses",
        )
        if operation != "add":
            command.add_argument(
                "--replace-emails",
                action="store_true",
                help="On update, replace stored emails with the identity and --add-email values",
            )
        command.add_argument("--first-name", help="First name")
        command.add_argument("--last-name", help="Last name")
        command.add_argument("--job-title", help="Job title")
        command.add_argument(
            "--phone",
            help="Phone number; use +country prefix or --phone-country-code",
        )
        command.add_argument(
            "--phone-country-code",
            help="ISO-3166-1 alpha-2 code for a local phone number",
        )
        command.add_argument("--linkedin", help="LinkedIn profile URL or handle")
        command.add_argument("--location", help="Primary location")
        command.add_argument(
            "--country-code",
            help="ISO-3166-1 alpha-2 code required with --location",
        )
        command.add_argument("--company", dest="company_domain", help="Company domain")
        command.add_argument("--notes", help="Notes to store on the person")
        command.add_argument(
            "--strict",
            action="store_true",
            help="Fail on invalid values or unavailable optional attributes",
        )
        command.add_argument(
            "--location-mode",
            choices=("city", "raw"),
            default="city",
            help="Map --location as locality/region (city) or street/locality/region (raw)",
        )
        command.add_argument(
            "--json",
            dest="json_payload",
            metavar="PAYLOAD",
            help="Validated JSON input object; when provided it overrides all flags",
        )

    add_phone = people_commands.add_parser(
        "add-phone",
        help="Append a phone number to the one person matching email and/or --name",
        description=(
            "Append a phone number to exactly one matching person, keeping "
            "existing numbers. Adding a number already stored is a no-op. "
            "Writes are applied immediately."
        ),
    )
    add_phone.add_argument(
        "email",
        nargs="?",
        help="Exact email address of the person (unless --json supplies one)",
    )
    add_phone.add_argument(
        "--name",
        help="Case-insensitive substring match on full name; must match exactly one person",
    )
    add_phone.add_argument("--phone", help="Phone number to append")
    add_phone.add_argument(
        "--phone-country-code",
        help="ISO-3166-1 alpha-2 code for a local phone number",
    )
    add_phone.add_argument(
        "--json",
        dest="json_payload",
        metavar="PAYLOAD",
        help="Validated JSON input object; when provided it overrides all flags",
    )

    companies = groups.add_parser("companies", help="Manage company records")
    company_commands = companies.add_subparsers(dest="operation", required=True)
    for operation, summary in (
        ("search", "Search by exact domain"),
        ("add", "Create a company; fail if the domain already exists"),
        ("update", "Update exactly one company matching the domain"),
    ):
        command = company_commands.add_parser(
            operation,
            help=summary,
            description=f"{summary}. JSON input is validated; writes are applied immediately.",
        )
        command.add_argument(
            "--json",
            dest="json_payload",
            required=True,
            metavar="PAYLOAD",
        )

    notes = groups.add_parser("notes", help="Manage notes on records")
    note_commands = notes.add_subparsers(dest="operation", required=True)
    for operation, summary in (
        ("list", "List notes attached to a record"),
        ("add", "Create a note on a record"),
        ("update", "Update a note by ID"),
    ):
        command = note_commands.add_parser(
            operation,
            help=summary,
            description=f"{summary}. JSON input is validated; writes are applied immediately.",
        )
        command.add_argument(
            "--json",
            dest="json_payload",
            required=True,
            metavar="PAYLOAD",
        )

    records = groups.add_parser("records", help="Manage records on any object")
    record_commands = records.add_subparsers(dest="operation", required=True)
    upsert_record_command = record_commands.add_parser(
        "upsert",
        help="Create or update a record on any object by a matching attribute",
        description=(
            "Create or update a record on any object by a matching attribute. "
            "JSON input is validated; writes are applied immediately."
        ),
    )
    upsert_record_command.add_argument(
        "--json",
        dest="json_payload",
        required=True,
        metavar="PAYLOAD",
    )
    return parser


def _validation_message(exc: ValidationError) -> str:
    messages = []
    for error in exc.errors(include_url=False):
        location = ".".join(str(part) for part in error.get("loc", ()))
        message = str(error.get("msg", "Invalid value"))
        messages.append(f"{location}: {message}" if location else message)
    return "; ".join(messages)


def _parse_quoted_dotenv_value(
    value: str,
    path: Path,
    line_number: int,
) -> str:
    """Parse a quoted string from a dotenv file, handling escape sequences."""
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
    """Read only ATTIO_API_KEY from a dotenv file without changing the environment."""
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


def _load_credentials() -> str | None:
    """Read only the Attio key, preferring the environment and local dotenv files."""
    value = os.environ.get("ATTIO_API_KEY")
    if value and value.strip():
        return value.strip()

    cwd = Path.cwd()
    for dotenv_path in (cwd / ".env.local", cwd / ".env"):
        value = _dotenv_api_key(dotenv_path)
        if value and value.strip():
            return value.strip()
    return None


def _emit(envelope: dict[str, object]) -> None:
    print(json.dumps(envelope, ensure_ascii=False, indent=2))


def _dispatch_command(
    args: argparse.Namespace,
    payload: BaseModel,
    client: SDK,
) -> dict[str, Any] | None:
    """Dispatch command to appropriate handler based on resource and operation."""
    if args.resource == "people" and args.operation == "search":
        return search_people(
            args.email,
            client,
            name=args.name,
            email_domain=args.email_domain,
            company=args.company,
            limit=args.limit,
        )
    handlers: dict[tuple[str, str], Callable[[Any, SDK], dict[str, Any]]] = {
        ("people", "add"): add_person,
        ("people", "update"): update_person,
        ("people", "add-phone"): add_person_phone,
        ("companies", "search"): search_companies,
        ("companies", "add"): add_company,
        ("companies", "update"): update_company,
        ("notes", "list"): list_notes,
        ("notes", "add"): add_note,
        ("notes", "update"): update_note,
        ("records", "upsert"): upsert_record,
    }
    handler = handlers.get((args.resource, args.operation))
    return handler(payload, client) if handler else None


def _input_from_args(
    args: argparse.Namespace,
) -> PersonUpsertQuery | PersonAddPhoneQuery:
    if args.operation == "add-phone":
        if args.json_payload is not None:
            return PersonAddPhoneQuery.model_validate_json(args.json_payload)
        return PersonAddPhoneQuery.model_validate(
            {
                "email": args.email,
                "name": args.name,
                "phone": args.phone,
                "phone_country_code": args.phone_country_code,
            },
        )
    if args.json_payload is not None:
        return PersonUpsertQuery.model_validate_json(args.json_payload)
    if not args.email:
        msg = "email is required unless --json supplies an email field."
        msg_0 = "missing_email"
        raise CLIError(
            msg_0,
            msg,
            field="email",
        )
    return PersonUpsertQuery.model_validate(
        {
            "email": args.email,
            "additional_emails": args.additional_emails or [],
            "replace_emails": getattr(args, "replace_emails", False),
            "first_name": args.first_name,
            "last_name": args.last_name,
            "job_title": args.job_title,
            "phone": args.phone,
            "phone_country_code": args.phone_country_code,
            "linkedin": args.linkedin,
            "location": args.location,
            "country_code": args.country_code,
            "company_domain": args.company_domain,
            "notes": args.notes,
            "strict": args.strict,
            "location_mode": args.location_mode,
        },
    )


class _SearchPayload(BaseModel):
    """Empty payload: people search reads its filters from argparse."""


def _parse_payload(
    args: argparse.Namespace,
    parser: argparse.ArgumentParser,
) -> BaseModel:
    if args.resource == "people":
        if args.operation == "search":
            if not (args.email or args.name or args.email_domain or args.company):
                parser.error(
                    "people search needs an email, --name, --email-domain or --company",
                )
            return _SearchPayload()
        if args.operation == "add-phone":
            if args.json_payload is None and not args.phone:
                parser.error("people add-phone needs --phone")
            return _input_from_args(args)
        if args.json_payload is None and not args.email:
            parser.error("email is required unless --json supplies an email field")
        return _input_from_args(args)
    if args.resource == "companies":
        return CompanyPayload.model_validate_json(args.json_payload)
    if args.resource == "records":
        return RecordUpsertPayload.model_validate_json(args.json_payload)
    note_payloads: dict[str, type[BaseModel]] = {
        "list": NoteListPayload,
        "add": NoteAddPayload,
    }
    note_cls = note_payloads.get(args.operation, NoteUpdatePayload)
    return note_cls.model_validate_json(args.json_payload)


def _require_api_key() -> str:
    api_key = _load_credentials()
    if not api_key:
        code = "missing_api_key"
        msg = "ATTIO_API_KEY is not set. Export it or add it to .env.local or .env in the current directory."
        raise CLIError(code, msg)
    return api_key


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    result: dict[str, Any] | None = None
    try:
        payload = _parse_payload(args, parser)
    except ValidationError as exc:
        is_bad_json = any(error.get("type") == "json_invalid" for error in exc.errors())
        code = "invalid_json" if is_bad_json else "validation_error"
        _emit(error_envelope(CLIError(code, _validation_message(exc))))
        return 1
    except (CLIError, ValueError) as exc:
        _emit(
            error_envelope(
                exc
                if isinstance(exc, CLIError)
                else CLIError("invalid_json", str(exc)),
            ),
        )
        return 1

    try:
        api_key = _require_api_key()
    except CLIError as exc:
        _emit(error_envelope(exc))
        return 1

    try:
        if args.resource == "people" and args.operation == "upsert":
            result = execute_upsert(api_key, cast("PersonUpsertQuery", payload))
        else:
            with SDK(oauth2=api_key) as client:
                result = _dispatch_command(args, payload, client)
    except (
        KeyboardInterrupt,
        SystemExit,
    ):  # pragma: no cover
        raise
    except Exception as exc:  # noqa: BLE001 - API/SDK failures are represented in the envelope.
        _emit(error_envelope(exc))
        return 1
    if result is None:
        _emit(error_envelope(CLIError("unknown_command", "Unsupported command.")))
        return 1
    _emit(result)
    return 0 if result.get("success") else 1


if __name__ == "__main__":
    sys.exit(main())
