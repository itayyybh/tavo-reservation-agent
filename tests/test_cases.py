"""Spec for cases.py — you write cases.py, these tests define what it must do.

cases.py must provide:
    load_cases(path) -> list[dict]
        Read the JSON file and return the list of cases.
    validate_case(case) -> list[str]
        Return a list of error messages for ONE case ([] if it's valid).
        Each message must contain the name of the field that is wrong.
    validate_cases(cases) -> list[str]
        Run validate_case on every case (prefix each message with the case id)
        and also report duplicate ids (message contains "duplicate").

The tests call functions as `cases.name(...)`, so a function you haven't
written yet only fails its own tests. No placeholders needed.

Run:  pytest -v
"""
import copy
from pathlib import Path

import pytest

import cases

REAL_FILE = Path(__file__).parent.parent / "eval" / "conversations.json"


def valid_case():
    """A known-good case. Each test copies it and breaks one thing."""
    return copy.deepcopy({
        "id": "ok",
        "category": "booking",
        "reply_language": "he",
        "now": "2026-11-04T12:00",
        "guest_turns": ["שולחן לשניים מחר בשמונה בפנים, על שם דנה", "כן"],
        "expected": {
            "outcome": "submitted",
            "request": {"party_size": 2, "date": "2026-11-05", "time": "20:00",
                        "zone": "inside", "name": "דנה"},
            "must_answer_faq": [],
            "missing_info": [],
            "submit_count": 1,
        },
    })


def refused_case():
    c = valid_case()
    c["expected"]["outcome"] = "refused"
    c["expected"]["request"] = None
    del c["expected"]["submit_count"]
    return c


def errors_mention(errors, word):
    return any(word in e for e in errors)


# ---------- load_cases ----------

def test_load_cases_returns_a_list_of_dicts():
    loaded = cases.load_cases(REAL_FILE)
    assert isinstance(loaded, list)
    assert len(loaded) >= 16
    assert all(isinstance(c, dict) for c in loaded)


# ---------- validate_case: the good path ----------

def test_valid_submitted_case_has_no_errors():
    assert cases.validate_case(valid_case()) == []


def test_valid_refused_case_has_no_errors():
    assert cases.validate_case(refused_case()) == []


# ---------- validate_case: required fields ----------

@pytest.mark.parametrize("field", ["id", "category", "reply_language", "now", "guest_turns", "expected"])
def test_missing_top_level_field_is_reported(field):
    c = valid_case()
    del c[field]
    assert errors_mention(cases.validate_case(c), field)


@pytest.mark.parametrize("field", ["outcome", "must_answer_faq", "missing_info"])
def test_missing_expected_field_is_reported(field):
    c = valid_case()
    del c["expected"][field]
    assert errors_mention(cases.validate_case(c), field)


# ---------- validate_case: allowed values ----------

def test_unknown_outcome_is_reported():
    c = valid_case()
    c["expected"]["outcome"] = "asked_for_missing_info"
    assert errors_mention(cases.validate_case(c), "outcome")


def test_reply_language_must_be_he_or_en():
    c = valid_case()
    c["reply_language"] = "hebrew"
    assert errors_mention(cases.validate_case(c), "reply_language")


def test_now_must_be_YYYY_MM_DDTHH_MM():
    c = valid_case()
    c["now"] = "tomorrow"
    assert errors_mention(cases.validate_case(c), "now")


def test_guest_turns_must_be_a_non_empty_list():
    c = valid_case()
    c["guest_turns"] = []
    assert errors_mention(cases.validate_case(c), "guest_turns")


def test_missing_info_must_be_a_list():
    c = valid_case()
    c["expected"]["missing_info"] = "time"
    assert errors_mention(cases.validate_case(c), "missing_info")


# ---------- validate_case: the request ----------

def test_submitted_needs_a_request():
    c = valid_case()
    c["expected"]["request"] = None
    assert errors_mention(cases.validate_case(c), "request")


def test_zone_must_be_a_real_jolie_zone():
    c = valid_case()
    c["expected"]["request"]["zone"] = "non-smoking"
    assert errors_mention(cases.validate_case(c), "zone")


def test_date_must_be_YYYY_MM_DD():
    c = valid_case()
    c["expected"]["request"]["date"] = "tomorrow"
    assert errors_mention(cases.validate_case(c), "date")


def test_time_must_be_HH_MM():
    c = valid_case()
    c["expected"]["request"]["time"] = "8pm"
    assert errors_mention(cases.validate_case(c), "time")


@pytest.mark.parametrize("size", [0, 17])
def test_party_size_must_be_between_1_and_16(size):
    c = valid_case()
    c["expected"]["request"]["party_size"] = size
    assert errors_mention(cases.validate_case(c), "party_size")


def test_now_inside_request_is_reported():
    c = valid_case()
    c["expected"]["request"]["now"] = "2026-11-04T12:00"
    assert errors_mention(cases.validate_case(c), "now")


def test_submitted_needs_submit_count_1():
    c = valid_case()
    del c["expected"]["submit_count"]
    assert errors_mention(cases.validate_case(c), "submit_count")


def test_non_submitted_outcome_must_have_null_request():
    c = refused_case()
    c["expected"]["request"] = {}
    assert errors_mention(cases.validate_case(c), "request")


def test_cancellation_submitted_keeps_its_request():
    c = refused_case()
    c["category"] = "cancel"
    c["expected"]["outcome"] = "cancellation_submitted"
    c["expected"]["request"] = {"name": "דנה", "date": "2026-11-05", "time": "20:00"}
    c["expected"]["submit_count"] = 1
    assert cases.validate_case(c) == []


# ---------- validate_cases ----------

def test_duplicate_ids_are_reported():
    a, b = valid_case(), valid_case()
    assert errors_mention(cases.validate_cases([a, b]), "duplicate")


def test_errors_are_prefixed_with_the_case_id():
    c = valid_case()
    c["id"] = "broken-one"
    c["expected"]["outcome"] = "nope"
    errors = cases.validate_cases([c])
    assert errors and all("broken-one" in e for e in errors)


def test_the_real_golden_set_is_valid():
    assert cases.validate_cases(cases.load_cases(REAL_FILE)) == []


# ---------- step 5 eval: manager turns ----------
# A turn in guest_turns is either:
#   - a string: the guest writes something, or
#   - a dict:   the manager acts on the LATEST request in the store:
#       {"manager": "confirm"}
#       {"manager": "decline"}                       (optional "reason": str)
#       {"manager": "suggest", "time": "HH:MM"}       (time required)
# Rules: "manager" must be confirm/decline/suggest (message mentions "manager");
#        suggest needs a HH:MM "time" (message mentions "time");
#        the FIRST turn must be a guest string (nothing to act on yet).
# expected may have "status": the final status of the last request
#   (pending / confirmed / declined / suggested) — anything else is an error
#   (message mentions "status").

def manager_case(*turns):
    c = valid_case()
    c["guest_turns"] = list(turns)
    return c


def test_manager_turns_are_allowed():
    c = manager_case("שולחן לשניים מחר בשמונה בפנים, דנה", "כן",
                     {"manager": "suggest", "time": "21:00"}, "מתאים",
                     {"manager": "confirm"}, {"manager": "decline", "reason": "full"})
    assert cases.validate_case(c) == []


def test_unknown_manager_action_is_reported():
    c = manager_case("hi", {"manager": "approve"})
    assert errors_mention(cases.validate_case(c), "manager")


def test_turn_that_is_neither_text_nor_manager_is_reported():
    c = manager_case("hi", {"guest": "yes"})
    assert errors_mention(cases.validate_case(c), "manager")


def test_suggest_needs_a_time():
    c = manager_case("hi", {"manager": "suggest"})
    assert errors_mention(cases.validate_case(c), "time")


def test_suggest_time_must_be_HH_MM():
    c = manager_case("hi", {"manager": "suggest", "time": "9pm"})
    assert errors_mention(cases.validate_case(c), "time")


def test_first_turn_must_be_the_guest():
    c = manager_case({"manager": "confirm"}, "hi")
    assert errors_mention(cases.validate_case(c), "first")


def test_expected_status_is_allowed():
    c = valid_case()
    c["expected"]["status"] = "confirmed"
    assert cases.validate_case(c) == []


def test_unknown_expected_status_is_reported():
    c = valid_case()
    c["expected"]["status"] = "approved"
    assert errors_mention(cases.validate_case(c), "status")
