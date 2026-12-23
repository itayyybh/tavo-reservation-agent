"""Spec for bug 3: a guest can change another guest's booking.

Today update_request and accept_suggestion find a request by id only.
Ids are 1, 2, 3..., so a guest who writes "change request #2 to 8 people"
edits someone else's booking.

The fix: the CODE knows whose conversation this is (conversation_id, set by
run_turn, never by the model). A request can only be changed from the
conversation that created it.

    update_request(args, restaurant, store, now=None, conversation_id=None)
    accept_suggestion(args, store, conversation_id=None)

  - conversation_id given and the entry's conversation_id is different
    -> "ERROR ..." and the store is unchanged.
    Use the SAME error as an unknown id ("not found"): don't tell the guest
    that request #2 exists and belongs to someone else.
  - conversation_id given and it matches -> works exactly as today.
  - conversation_id is None -> no check (keeps the old tests and the CLI
    working). Production always passes one.

    run_tool passes conversation_id on to update_request and accept_suggestion.

Save as tests/test_ownership.py.  Run:  pytest -v tests/test_ownership.py
"""
import copy

import handlers
from tests.test_handlers import RESTAURANT, good_booking


def two_guests():
    """#1 belongs to guest "c1", #2 belongs to guest "c2"."""
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store, conversation_id="c1")
    handlers.submit_request(good_booking(), RESTAURANT, store, conversation_id="c2")
    return store


# ---------- update_request ----------

def test_guest_can_update_their_own_booking():
    store = two_guests()
    result = handlers.update_request(
        {"request_id": 1, "party_size": 4}, RESTAURANT, store, conversation_id="c1"
    )
    assert not result.startswith("ERROR")
    assert store[0]["party_size"] == 4


def test_guest_cannot_update_someone_elses_booking():
    store = two_guests()
    before = copy.deepcopy(store)
    result = handlers.update_request(
        {"request_id": 2, "party_size": 8}, RESTAURANT, store, conversation_id="c1"
    )
    assert result.startswith("ERROR")
    assert store == before


def test_foreign_booking_looks_like_an_unknown_id():
    store = two_guests()
    foreign = handlers.update_request(
        {"request_id": 2, "party_size": 8}, RESTAURANT, store, conversation_id="c1"
    )
    unknown = handlers.update_request(
        {"request_id": 99, "party_size": 8}, RESTAURANT, store, conversation_id="c1"
    )
    assert foreign == unknown


def test_cannot_update_a_confirmed_booking_of_someone_else():
    store = two_guests()
    store[1]["status"] = "confirmed"
    before = copy.deepcopy(store)
    handlers.update_request(
        {"request_id": 2, "time": "21:00"}, RESTAURANT, store, conversation_id="c1"
    )
    assert store == before


def test_model_cannot_pass_a_conversation_id_in_args():
    store = two_guests()
    before = copy.deepcopy(store)
    handlers.update_request(
        {"request_id": 2, "party_size": 8, "conversation_id": "c2"},
        RESTAURANT, store, conversation_id="c1",
    )
    assert store == before


# ---------- accept_suggestion ----------

def suggest(store, index):
    store[index]["status"] = "suggested"
    store[index]["suggested_time"] = "21:00"


def test_guest_can_accept_their_own_suggestion():
    store = two_guests()
    suggest(store, 0)
    handlers.accept_suggestion({"request_id": 1}, store, conversation_id="c1")
    assert store[0]["status"] == "confirmed"


def test_guest_cannot_accept_someone_elses_suggestion():
    store = two_guests()
    suggest(store, 1)
    before = copy.deepcopy(store)
    result = handlers.accept_suggestion({"request_id": 2}, store, conversation_id="c1")
    assert result.startswith("ERROR")
    assert store == before


# ---------- run_tool ----------

def test_run_tool_checks_ownership_on_update():
    store = two_guests()
    before = copy.deepcopy(store)
    handlers.run_tool(
        "update_request", {"request_id": 2, "party_size": 8},
        RESTAURANT, store, conversation_id="c1",
    )
    assert store == before


def test_run_tool_checks_ownership_on_accept_suggestion():
    store = two_guests()
    suggest(store, 1)
    before = copy.deepcopy(store)
    handlers.run_tool(
        "accept_suggestion", {"request_id": 2}, RESTAURANT, store, conversation_id="c1"
    )
    assert store == before


# ---------- the model can only change booking fields ----------
# update_request copies fields from args onto the booking. Only the fields
# the update_request tool offers may change:
#     name, date, time, party_size, zone, notes
# Anything else the model sends (status, conversation_id, id, type,
# suggested_time, updated, ...) is IGNORED: no error, and the allowed
# fields in the same call still update. Status and owner belong to code.

def test_model_cannot_set_the_status():
    # ("confirmed" happens to be reset to pending by the confirmed -> pending
    #  rule, so test with a status that rule doesn't touch.)
    store = two_guests()
    handlers.update_request(
        {"request_id": 1, "party_size": 4, "status": "declined"},
        RESTAURANT, store, conversation_id="c1",
    )
    assert store[0]["status"] == "pending"
    assert store[0]["party_size"] == 4          # the real change still applied


def test_model_cannot_give_a_booking_to_another_conversation():
    store = two_guests()
    handlers.update_request(
        {"request_id": 1, "party_size": 4, "conversation_id": "c2"},
        RESTAURANT, store, conversation_id="c1",
    )
    assert store[0]["conversation_id"] == "c1"


def test_model_cannot_change_id_or_type():
    store = two_guests()
    handlers.update_request(
        {"request_id": 1, "party_size": 4, "id": 7, "type": "cancellation"},
        RESTAURANT, store, conversation_id="c1",
    )
    assert store[0]["id"] == 1
    assert store[0]["type"] == "booking"


def test_every_tool_field_can_still_change():
    store = two_guests()
    change = {"name": "רון", "date": "2026-11-06", "time": "21:00",
              "party_size": 5, "zone": "smoking", "notes": "יום הולדת"}
    result = handlers.update_request(
        {"request_id": 1, **change}, RESTAURANT, store, conversation_id="c1"
    )
    assert not result.startswith("ERROR"), result
    for field, value in change.items():
        assert store[0][field] == value


# ---------- without a conversation_id (CLI, old tests) ----------

def test_no_conversation_id_means_no_check():
    store = two_guests()
    handlers.update_request({"request_id": 2, "party_size": 4}, RESTAURANT, store)
    assert store[1]["party_size"] == 4
