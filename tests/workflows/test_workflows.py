from __future__ import annotations

import pytest

from attio_workflows import (
    AmbiguousError,
    AttioWorkflows,
    InvalidPhoneError,
    NotFoundError,
    PartialSuccessError,
    VerificationError,
    add_note_for_person,
    apply_updates,
    batch_upsert_people,
    contact_intake,
    ensure_company,
    ensure_person,
    find_people_missing,
    normalize_phone,
    raise_for_envelope,
    set_person_phone,
)
from conftest import FakeTransport, make_record, person


def test_normalize_phone_e164_and_national():
    assert normalize_phone("+44 20 1234 5678").e164 == "+442012345678"
    assert normalize_phone("415-555-0132", "US").e164 == "+14155550132"
    assert normalize_phone("(415) 555-0132", "us").country_code == "US"
    with pytest.raises(InvalidPhoneError):
        normalize_phone("415-555-0132")  # ambiguous without country code
    with pytest.raises(InvalidPhoneError):
        normalize_phone("call-me")
    with pytest.raises(InvalidPhoneError):
        normalize_phone("41555", "US")


def test_set_person_phone_happy_path_call_order():
    transport = FakeTransport(people=[person()])
    result = set_person_phone(transport, "ada@example.com", "415-555-0132")
    assert result.phone.e164 == "+14155550132"
    assert result.record_url is not None and result.record_url.endswith("/person-1")
    # search -> update -> get (read-back); update() internally calls get() in the fake
    assert transport.calls[0] == "search"
    assert "update" in transport.calls and "get" in transport.calls
    assert transport.calls.index("update") < transport.calls.index("get")


def test_set_person_phone_by_name():
    transport = FakeTransport(people=[person()])
    result = set_person_phone(transport, "Ada Lovelace", "+14155550132")
    assert result.person.id.record_id == "person-1"


def test_set_person_phone_zero_matches():
    with pytest.raises(NotFoundError):
        set_person_phone(FakeTransport(), "nobody@example.com", "415-555-0132")


def test_set_person_phone_multiple_matches_never_guesses():
    transport = FakeTransport(people=[person("p1"), person("p2", email="ada2@example.com")])
    with pytest.raises(AmbiguousError) as exc:
        set_person_phone(transport, "Ada Lovelace", "415-555-0132")
    assert len(exc.value.candidates) == 2
    assert exc.value.candidates[0].email == "ada@example.com"
    assert "update" not in transport.calls


def test_set_person_phone_non_strict_picks_first_with_warning():
    transport = FakeTransport(people=[person("p1"), person("p2", email="ada2@example.com")])
    result = set_person_phone(transport, "Ada", "415-555-0132", strict=False)
    assert result.person.id.record_id == "p1"
    assert result.warnings and result.warnings[0]["code"] == "multiple_matches_selected_first"


def test_set_person_phone_bad_phone_writes_nothing():
    transport = FakeTransport(people=[person()])
    with pytest.raises(InvalidPhoneError):
        set_person_phone(transport, "ada@example.com", "415-555-0132", country_code="XX")
    assert "update" not in transport.calls


def test_dry_run_writes_nothing():
    transport = FakeTransport(people=[person()])
    result = set_person_phone(transport, "ada@example.com", "415-555-0132", dry_run=True)
    assert result.preview is not None and result.preview.dry_run
    assert result.preview.changes["phone_numbers"] == [{"original_phone_number": "+14155550132"}]
    assert "update" not in transport.calls and "create" not in transport.calls


def test_partial_success_envelope_is_failure():
    with pytest.raises(PartialSuccessError):
        raise_for_envelope({"success": True, "partial_success": True, "action": "updated",
                            "record_id": "p1", "warnings": [], "skipped_fields": [], "errors": []})
    with pytest.raises(PartialSuccessError):
        raise_for_envelope({"success": True, "partial_success": False, "action": "updated",
                            "record_id": "p1", "warnings": [], "skipped_fields": [],
                            "errors": [{"code": "x", "message": "boom"}]})
    ok = raise_for_envelope({"success": True, "partial_success": False, "action": "created",
                             "record_id": "p1", "warnings": [], "skipped_fields": [], "errors": []})
    assert ok.record_id == "p1"


def test_read_back_mismatch_is_failure():
    class LyingTransport(FakeTransport):
        def update(self, object_name, record_id, values):
            self.calls.append("update")
            return self.get(object_name, record_id)  # never applies values

    transport = LyingTransport(people=[person()])
    with pytest.raises(VerificationError) as exc:
        set_person_phone(transport, "ada@example.com", "415-555-0132")
    assert exc.value.field == "phone_numbers"


def test_ensure_person_create_then_noop_then_update():
    transport = FakeTransport()
    created = ensure_person(transport, "ada@example.com", {"name": "Ada Lovelace"})
    assert created.created is True
    again = ensure_person(transport, "ada@example.com")
    assert again.created is False and again.action == "existing"
    updated = ensure_person(transport, "ada@example.com", {"job_title": "Engineer"})
    assert updated.action == "updated"
    assert len(transport.people) == 1


def test_ensure_company_idempotent():
    transport = FakeTransport()
    first = ensure_company(transport, "Example.COM", {"name": ["Acme"]})
    second = ensure_company(transport, "example.com")
    assert first.created and not second.created
    assert len(transport.companies) == 1


def test_contact_intake_and_note_by_identity():
    transport = FakeTransport()
    result = contact_intake(
        transport, "Ada Lovelace", "ada@example.com",
        phone="415-555-0132", company_domain="example.com", notes="Met at conf",
    )
    assert result.person_created and result.company_created
    assert result.note is not None
    assert transport.notes[0]["parent_record_id"] == result.person.id.record_id

    note_result = add_note_for_person(transport, "ada@example.com", "Follow-up", "Hello")
    assert note_result.note is not None


def test_batch_upsert_resumable_failed_only():
    transport = FakeTransport(people=[person()])
    batch = batch_upsert_people(transport, [
        {"email": "ada@example.com", "job_title": "Engineer"},
        {"email": "bad", "job_title": "Nope"},
        {"email": "grace@example.com", "name": "Grace Hopper"},
    ])
    assert batch.succeeded == 2
    assert batch.failed_records == [{"email": "bad", "job_title": "Nope"}]
    # Resume with only the failed record, fixed.
    resumed = batch_upsert_people(transport, [{"email": "bad@example.com", "name": "Bad Example"}])
    assert resumed.succeeded == 1
    assert len(transport.people) == 3


def test_find_missing_and_apply_updates():
    ada = person()
    missing = make_record("p2", {"email_addresses": [{"email_address": "b@example.com"}],
                                 "phone_numbers": [{"original_phone_number": "+14155550132"}]})
    transport = FakeTransport(people=[ada, missing])
    assert [r.id.record_id for r in find_people_missing(transport, "phone_numbers")] == ["person-1"]
    out = apply_updates(transport, [{"email": "ada@example.com", "fields": {"phone": "415-555-0132", "phone_country_code": "US"}}])
    assert out[0].id.record_id == "person-1"
    assert out[0].values["phone_numbers"] == [{"original_phone_number": "+14155550132"}]


def test_facade_and_env_credential(monkeypatch):
    monkeypatch.setenv("ATTIO_API_KEY", "test-key-not-real")
    transport = FakeTransport(people=[person()])
    workflows = AttioWorkflows(transport)
    result = workflows.set_person_phone("ada@example.com", "415-555-0132")
    assert result.phone.e164 == "+14155550132"
    monkeypatch.delenv("ATTIO_API_KEY")
    from attio_workflows import MissingCredentialsError, api_key_from_env

    with pytest.raises(MissingCredentialsError):
        api_key_from_env()


def test_italian_leading_zero_preserved():
    assert normalize_phone("06 6982 0000", "IT").e164 == "+390669820000"
    assert normalize_phone("020 1234 5678", "GB").e164 == "+442012345678"


def test_partial_first_name_preserves_last_name():
    transport = FakeTransport(people=[person()])
    from attio_workflows import set_person_fields
    record, preview, _ = set_person_fields(transport, "ada@example.com", {"first_name": "Augusta"})
    assert record.values["name"][0]["last_name"] == "Lovelace"
    assert record.values["name"][0]["full_name"] == "Augusta Lovelace"


def test_additional_emails_merge_existing():
    from attio_workflows import set_person_fields
    transport = FakeTransport(people=[person()])
    record, _, _ = set_person_fields(transport, "ada@example.com", {"additional_emails": ["ada2@example.com"]})
    emails = {e["email_address"] for e in record.values["email_addresses"]}
    assert emails == {"ada@example.com", "ada2@example.com"}


def test_ensure_existing_applies_explicit_additional_email():
    transport = FakeTransport(people=[person()])
    result = ensure_person(transport, "ada@example.com", {"additional_emails": ["ada2@example.com"]})
    assert result.action == "updated"
    emails = {e["email_address"] for e in result.record.values["email_addresses"]}
    assert emails == {"ada@example.com", "ada2@example.com"}


def test_verify_structured_location_and_company_ref():
    from attio_workflows import verify_fields
    transport_record = make_record("p1", {
        "primary_location": [{"locality": "London", "region": None, "postcode": None, "country_code": "GB", "latitude": 1.0, "created_at": "x"}],
        "associated_company": [{"target_object": "companies", "target_record_id": "c1"}],
        "custom_checkbox": [{"value": False}],
        "custom_number": [{"value": 0}],
    })
    verify_fields(transport_record, {
        "primary_location": [{"locality": "London", "region": None, "country_code": "GB", "line_1": None}],
        "associated_company": [{"target_object": "companies", "domains": [{"domain": "example.com"}]}],
        "custom_checkbox": [{"value": False}],
        "custom_number": [{"value": 0}],
    })


def test_verify_empty_list_requires_clear_and_all_phones():
    from attio_workflows import verify_fields
    rec = make_record("p1", {"custom_text": [{"value": "old"}], "phone_numbers": [{"original_phone_number": "+14155550132"}]})
    with pytest.raises(VerificationError):
        verify_fields(rec, {"custom_text": []})
    with pytest.raises(VerificationError):
        verify_fields(rec, {"phone_numbers": [{"original_phone_number": "+14155550132"}, {"original_phone_number": "+442012345678"}]})


def test_verify_national_phone_with_country_code():
    from attio_workflows import verify_fields
    rec = make_record("p1", {"phone_numbers": [{"original_phone_number": "020 1234 5678", "country_code": "GB", "phone_number": "+442012345678"}]})
    verify_fields(rec, {"phone_numbers": [{"original_phone_number": "020 1234 5678", "country_code": "GB"}]})
    rec2 = make_record("p1", {"phone_numbers": [{"original_phone_number": "020 1234 5678", "country_code": "GB"}]})
    verify_fields(rec2, {"phone_numbers": [{"original_phone_number": "020 1234 5678", "country_code": "GB"}]})
