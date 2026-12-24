"""Property-based tests (Hypothesis) for the hand-written code.

Generated SDK code (``generated/src/attio/``) is intentionally out of
scope: regeneration overwrites it. These properties pin the invariants
of ``ci/spec_diff.py`` (the overlay/spec drift checker the weekly
regeneration gate depends on) and the ``attio_cli`` normalizers, where
example-based tests can only sample the input space.

Each property states an oracle independent of the implementation:
round-trip, idempotence, symmetry, or a restated contract.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import re
from pathlib import Path

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from attio_cli.main import _parse_quoted_dotenv_value
from attio_cli.people import (
    MAX_DOMAIN_LENGTH,
    CLIError,
    _format_domain,
    _format_linkedin,
    normalize_emails,
)
from attio_cli.workflows import _jsonable, _normalized_email

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_spec_diff():
    spec = importlib.util.spec_from_file_location(
        "attio_test_spec_diff_property", REPO_ROOT / "ci" / "spec_diff.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SD = _load_spec_diff()

OPTS = settings(max_examples=60, deadline=None)

# Keys the JSONPath subset can express: identifiers via dot notation, or
# any quote-free key via bracket notation. Single quotes are excluded --
# the resolver rejects them by design (see trail normalization notes).
ident_key = st.from_regex(r"[A-Za-z_][A-Za-z0-9_]*", fullmatch=True)
bracket_key = st.from_regex(
    r"[A-Za-z0-9_][A-Za-z0-9_./{}-]*", fullmatch=True
).filter(lambda k: not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k))
any_key = st.one_of(ident_key, bracket_key)

json_scalar = st.one_of(
    st.none(), st.booleans(), st.integers(), st.text(max_size=20)
)
json_value = st.recursive(
    json_scalar,
    lambda children: st.one_of(
        st.lists(children, max_size=5),
        st.dictionaries(any_key, children, max_size=5),
    ),
    max_leaves=30,
)


# ---------------------------------------------------------------------------
# resolve_jsonpath
# ---------------------------------------------------------------------------


@given(doc=json_value, target=st.text(max_size=30).filter(lambda t: not t.startswith("$")))
@OPTS
def test_resolve_rejects_target_without_root(doc, target) -> None:
    with pytest.raises(SD.UnsupportedSyntaxError):
        SD.resolve_jsonpath(doc, target)


@given(doc=json_value)
@OPTS
def test_resolve_root_returns_document(doc) -> None:
    assert SD.resolve_jsonpath(doc, "$") == [doc]


@given(
    key=any_key,
    value=json_value,
    extra=st.dictionaries(any_key, json_value, max_size=4),
)
@OPTS
def test_resolve_single_key_roundtrip(key, value, extra) -> None:
    doc = {**extra, key: value}
    assert SD.resolve_jsonpath(doc, f"${SD.trail_key(key)}") == [value]


@given(
    outer=any_key,
    inner=any_key,
    value=json_value,
)
@OPTS
def test_resolve_nested_keys_roundtrip(outer, inner, value) -> None:
    # Generated keys must not collide with the literal siblings below,
    # or the fixture would overwrite the value under test.
    assume(outer != inner and outer != "other" and inner != "sibling")
    doc = {outer: {inner: value, "sibling": 1}, "other": []}
    target = f"${SD.trail_key(outer)}{SD.trail_key(inner)}"
    assert SD.resolve_jsonpath(doc, target) == [value]


@given(idx=st.integers(min_value=0, max_value=20), items=st.lists(json_value, max_size=20))
@OPTS
def test_resolve_index_roundtrip_and_miss(idx, items) -> None:
    if idx < len(items):
        assert SD.resolve_jsonpath(items, f"$[{idx}]") == [items[idx]]
    else:
        assert SD.resolve_jsonpath(items, f"$[{idx}]") == []


@given(
    doc=json_value,
    key=ident_key,
)
@OPTS
def test_resolve_missing_key_is_empty_not_error(doc, key) -> None:
    if isinstance(doc, dict) and key in doc:
        return
    assert SD.resolve_jsonpath(doc, f"$.{key}") == []


@given(
    items=st.lists(
        st.dictionaries(
            st.sampled_from(["name", "kind"]), json_scalar, max_size=2
        ),
        max_size=10,
    ),
    needle=st.one_of(st.none(), st.integers(), st.text(max_size=10)),
)
@OPTS
def test_resolve_filter_selects_exactly_matching(items, needle) -> None:
    assume(isinstance(needle, str) and "'" not in needle)
    target = f"$[?(@.kind=='{needle}')]"
    expected = [
        item for item in items if isinstance(item, dict) and item.get("kind") == needle
    ]
    assert SD.resolve_jsonpath(items, target) == expected


@given(target=st.text(max_size=40))
@OPTS
def test_resolve_arbitrary_text_never_crashes(target) -> None:
    try:
        result = SD.resolve_jsonpath({"a": [1, {"b": 2}]}, target)
    except SD.UnsupportedSyntaxError:
        return
    assert isinstance(result, list)


# ---------------------------------------------------------------------------
# strip_doc_keys / structural_diff / deep_diff_notes
# ---------------------------------------------------------------------------


def _assert_no_doc_strings(node, *, under_properties=False):
    if isinstance(node, dict):
        for key, value in node.items():
            if (
                key in ("description", "summary")
                and isinstance(value, str)
                and not under_properties
            ):
                raise AssertionError(f"doc key survived stripping: {key}={value!r}")
            _assert_no_doc_strings(value, under_properties=key == "properties")
    elif isinstance(node, list):
        for item in node:
            _assert_no_doc_strings(item)


@given(doc=json_value)
@OPTS
def test_strip_doc_keys_idempotent_and_complete(doc) -> None:
    once = SD.strip_doc_keys(doc)
    assert SD.strip_doc_keys(once) == once
    _assert_no_doc_strings(once)


@given(doc=json_value)
@OPTS
def test_strip_doc_keys_does_not_mutate_input(doc) -> None:
    snapshot = copy.deepcopy(doc)
    SD.strip_doc_keys(doc)
    assert doc == snapshot


@given(doc=json_value, text=st.text(max_size=30))
@OPTS
def test_strip_doc_keys_only_doc_change_is_invisible(doc, text) -> None:
    # Rewriting every doc string (outside `properties`) changes nothing
    # structurally: stripped forms stay equal.
    def rewrite(node, *, under_properties=False):
        if isinstance(node, dict):
            return {
                k: (
                    text
                    if k in ("description", "summary")
                    and isinstance(v, str)
                    and not under_properties
                    else rewrite(v, under_properties=k == "properties")
                )
                for k, v in node.items()
            }
        if isinstance(node, list):
            return [rewrite(i) for i in node]
        return node

    assert SD.strip_doc_keys(doc) == SD.strip_doc_keys(rewrite(doc))


def _mini_spec(*, description="docs", params=(), schema_type="object"):
    return {
        "openapi": "3.1.0",
        "paths": {
            "/p": {
                "get": {
                    "operationId": "x",
                    "description": description,
                    "parameters": [{"name": n, "in": "query"} for n in params],
                    "responses": {
                        "200": {
                            "description": description,
                            "content": {
                                "application/json": {
                                    "schema": {"type": schema_type, "properties": {}}
                                }
                            },
                        }
                    },
                }
            }
        },
        "components": {"schemas": {"Thing": {"type": "object", "properties": {}}}},
    }


@given(text=st.text(max_size=40))
@OPTS
def test_structural_diff_identical_is_clean_and_description_only(text) -> None:
    spec = _mini_spec(params=["a"])
    assert SD.structural_diff(spec, copy.deepcopy(spec))["has_structural_changes"] is False
    changed = _mini_spec(params=["a"], description=text)
    assert SD.structural_diff(spec, changed)["has_structural_changes"] is False


@given(params=st.lists(
    st.from_regex(r"[a-z][a-z0-9_]*", fullmatch=True),
    min_size=1,
    max_size=4,
    unique=True,
))
@OPTS
def test_structural_diff_symmetry_and_param_sensitivity(params) -> None:
    base = _mini_spec(params=[])
    changed = _mini_spec(params=params)
    forward = SD.structural_diff(base, changed)
    backward = SD.structural_diff(changed, base)
    assert forward["has_structural_changes"] is True
    assert backward["has_structural_changes"] is True


def test_deep_diff_notes_limit_regression() -> None:
    # Regression from the property below: sibling added/removed keys
    # appended past `limit` because only the entry check consulted it.
    notes: list[str] = []
    SD.deep_diff_notes({}, {"A": None, "A0": None}, "$", notes, 1)
    assert len(notes) == 1


@given(a=json_value, b=json_value, limit=st.integers(min_value=0, max_value=10))
@OPTS
def test_deep_diff_notes_respects_limit_and_identity(a, b, limit) -> None:
    notes: list[str] = []
    SD.deep_diff_notes(a, a, "$", notes, limit)
    assert notes == []
    notes = []
    SD.deep_diff_notes(a, b, "$", notes, limit)
    assert len(notes) <= limit
    if a != b and limit > 0:
        assert notes != []


# ---------------------------------------------------------------------------
# _union_error_codes / trail helpers / overlay_target_base
# ---------------------------------------------------------------------------

_code = st.from_regex(r"[a-z][a-z0-9_]*", fullmatch=True)
_variant = st.one_of(
    st.dictionaries(st.sampled_from(["enum"]), st.lists(_code, max_size=4), min_size=1, max_size=1),
    st.dictionaries(st.sampled_from(["const"]), _code, min_size=1, max_size=1),
    st.dictionaries(
        st.sampled_from(["type", "$ref"]), st.text(max_size=10), min_size=1, max_size=1
    ),
    st.builds(lambda: "not-a-dict"),
)


def _union_oracle(node):
    if not isinstance(node, dict):
        return None
    variants = node.get("anyOf") if "anyOf" in node else node.get("oneOf")
    if variants is None:
        return None
    values: list[str] = []
    for variant in variants:
        if not isinstance(variant, dict):
            continue
        if isinstance(variant.get("enum"), list):
            values.extend(str(v) for v in variant["enum"])
        elif "const" in variant:
            values.append(str(variant["const"]))
    return values or None


@given(
    combiner=st.sampled_from(["anyOf", "oneOf"]),
    variants=st.lists(_variant, max_size=6),
)
@OPTS
def test_union_error_codes_matches_oracle(combiner, variants) -> None:
    node = {combiner: variants}
    assert SD._union_error_codes(node) == _union_oracle(node)


@given(node=json_value)
@OPTS
def test_union_error_codes_none_for_non_unions(node) -> None:
    if isinstance(node, dict) and ("anyOf" in node or "oneOf" in node):
        return
    assert SD._union_error_codes(node) is None


@given(key=any_key)
@OPTS
def test_trail_key_forms(key) -> None:
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
        assert SD.trail_key(key) == f".{key}"
    else:
        assert SD.trail_key(key) == f"['{key}']"
    assert SD.make_trail("$", key) == f"${SD.trail_key(key)}"
    assert SD.make_index_trail("$", 3) == "$[3]"


@given(
    base=st.from_regex(r"[A-Za-z0-9_]+", fullmatch=True),
    leaf=st.sampled_from(["format", "example", "description", "enum"]),
)
@OPTS
def test_overlay_target_base_strips_one_leaf_and_is_idempotent(base, leaf) -> None:
    assume(not base.endswith(("format", "example", "description", "enum")))
    target = f"$.x.{base}.{leaf}"
    stripped = SD.overlay_target_base(target)
    assert stripped == f"$.x.{base}"
    assert SD.overlay_target_base(stripped) == stripped


@given(text=st.text(max_size=30))
@OPTS
def test_overlay_target_base_value_bracket_normalizes(text) -> None:
    assume("'" not in text and "[" not in text and "]" not in text)
    target = f"$.x['value']{text}"
    result = SD.overlay_target_base(target)
    assert "['value']" not in result
    assert result.startswith("$.x.value")


# ---------------------------------------------------------------------------
# attio_cli normalizers
# ---------------------------------------------------------------------------


@given(
    candidates=st.lists(
        st.one_of(st.none(), st.text(max_size=25)), max_size=12
    )
)
@OPTS
def test_normalize_emails_contract(candidates) -> None:
    result = normalize_emails(candidates)
    # Oracle: stripped, non-empty, first occurrence wins, case-insensitive dedupe.
    expected: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        if candidate is None:
            continue
        email = candidate.strip()
        if email and email.casefold() not in seen:
            seen.add(email.casefold())
            expected.append(email)
    assert result == expected
    assert normalize_emails(result) == result


@given(text=st.text(max_size=300))
@OPTS
def test_format_domain_contract(text) -> None:
    result = _format_domain(text)
    if result is None:
        return
    assert result == text.strip().lower()
    assert "." in result and len(result) <= MAX_DOMAIN_LENGTH
    assert all(
        re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?", label)
        and 1 <= len(label) <= 63
        for label in result.split(".")
    )
    assert _format_domain(result) == result


@given(text=st.text(max_size=80))
@OPTS
def test_format_linkedin_contract(text) -> None:
    result = _format_linkedin(text)
    if result is None:
        return
    assert len(result) == 1
    assert result[0].startswith("https://www.linkedin.com/in/")
    assert not result[0].endswith("/")
    assert _format_linkedin(result[0]) == result


def test_format_linkedin_empty_handle_is_none() -> None:
    # Regression from the property below: a profile URL whose handle is
    # only slashes canonicalized to a URL ending in `/in/`.
    assert _format_linkedin("https://www.linkedin.com/in/") is None
    assert _format_linkedin("https://www.linkedin.com/in///") is None


@st.composite
def emails(draw):
    local = draw(st.from_regex(r"[A-Za-z0-9._%+-]+", fullmatch=True))
    domain = draw(st.from_regex(r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}", fullmatch=True))
    pad = draw(st.sampled_from(["", " ", "  ", "\t"]))
    return f"{pad}{local}@{domain}{pad}"


@given(email=emails())
@OPTS
def test_normalized_email_contract(email) -> None:
    result = _normalized_email(email)
    assert result == email.strip().casefold()
    assert result == result.strip() and "@" in result
    assert _normalized_email(result) == result


@given(text=st.text(max_size=30))
@OPTS
def test_normalized_email_rejects_non_emails(text) -> None:
    if "@" in text.strip().casefold() and text.strip():
        return
    with pytest.raises(CLIError):
        _normalized_email(text)


@given(value=json_value)
@OPTS
def test_jsonable_json_roundtrip(value) -> None:
    # Keys that are not strings get stringified; everything else survives
    # a dumps/loads round trip unchanged.
    assert json.loads(json.dumps(_jsonable(value))) == _jsonable(value)


@st.composite
def quoted_bodies(draw):
    quote = draw(st.sampled_from(['"', "'"]))
    alphabet = draw(st.sampled_from(["abc XYZ_09", "plain-text!@#%"]))
    body = draw(st.text(st.sampled_from(alphabet), max_size=25))
    return quote, body


@given(pair=quoted_bodies(), trailing=st.sampled_from(["", " ", " # comment", "\t# note"]))
@OPTS
def test_parse_quoted_dotenv_roundtrip(pair, trailing) -> None:
    quote, body = pair
    parsed = _parse_quoted_dotenv_value(f"{quote}{body}{quote}{trailing}", Path("x.env"), 1)
    assert parsed == body


@given(body=st.text(max_size=25))
@OPTS
def test_parse_quoted_dotenv_unterminated_raises(body) -> None:
    assume('"' not in body and "\\" not in body)
    with pytest.raises(CLIError):
        _parse_quoted_dotenv_value(f'"{body}', Path("x.env"), 7)


@given(
    body=st.text(st.sampled_from("abcXYZ_019 "), max_size=20),
    esc=st.sampled_from(list("nrt\"\\")),
    expected=st.sampled_from(["\n", "\r", "\t", '"', "\\"]),
)
@OPTS
def test_parse_quoted_dotenv_double_quote_escapes(body, esc, expected) -> None:
    mapping = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}
    if mapping[esc] != expected:
        return
    parsed = _parse_quoted_dotenv_value(f'"{body}\\{esc}"', Path("x.env"), 1)
    assert parsed == body + expected


