"""Spec for manager.py — what the MANAGER does with requests (step 5).

The manager is a human, not the model. These are plain functions the manager
panel calls; they are NOT model tools and never go in tools.json.

All of them take a request id, find that entry in `store` by its "id",
and return a str for the panel. Any problem -> a message starting "ERROR"
and the store stays exactly as it was.

    confirm(store, request_id) -> str
        Entry must exist and have status "pending" (bookings AND cancellations).
        -> status "confirmed". Message contains "#<id>" and "confirmed".

    decline(store, request_id, reason="") -> str
        Same rules as confirm. -> status "declined". If a reason is given,
        store it under "decline_reason". Message contains "#<id>" and "declined".

    suggest_time(store, request_id, new_time, restaurant, now=None) -> str
        Bookings only (a cancellation -> ERROR), status must be "pending".
        The booking WITH new_time must pass handlers.validate_booking
        (the manager can't suggest 13:00 on a Thursday either).
        -> status "suggested", "suggested_time": new_time.
        The booking's own "time" does NOT change yet — the guest hasn't agreed.
        Message contains "#<id>" and new_time.

Also: submit_cancellation must now give cancellations an "id" too (same rule
as bookings: the next number in the store), so the manager can point at them.

Run:  pytest -v tests/test_manager.py
"""
import copy
from datetime import datetime

import handlers
import manager

OPENING_HOURS = {
    day: {"open": "09:00", "close": "23:00"}
    for day in ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday"]
}
OPENING_HOURS["saturday"] = {"open": "11:00", "close": "23:00"}

RESTAURANT = {
    "opening_hours": OPENING_HOURS,
    "booking_blackout": {"days": ["sunday", "monday", "tuesday", "wednesday", "thursday"],
                         "after": "10:30", "before": "16:00"},
    "phone": "03-000-0000",
    "zones": ["inside", "no smoking", "smoking"],
    "max_party_size": 16,
    "facts": {},
}

NOW = datetime(2026, 11, 4, 12, 0)   # Wednesday noon


def booking():
    return {"name": "דנה", "date": "2026-11-05", "time": "20:00",   # Thursday
            "party_size": 2, "zone": "inside"}


def store_with_booking_and_cancellation():
    store = []
    handlers.submit_request(booking(), RESTAURANT, store)                                 # 1
    handlers.submit_cancellation({"name": "רון", "date": "2026-11-06"}, store)           # 2
    return store


def unchanged_after(action):
    """Run action(store) and check it returned ERROR and changed nothing."""
    store = store_with_booking_and_cancellation()
    before = copy.deepcopy(store)
    result = action(store)
    return result.startswith("ERROR") and store == before


# ---------- cancellations get ids ----------

def test_cancellation_gets_the_next_id():
    store = store_with_booking_and_cancellation()
    assert store[0]["id"] == 1
    assert store[1]["id"] == 2


# ---------- confirm ----------

def test_confirm_booking():
    store = store_with_booking_and_cancellation()
    result = manager.confirm(store, 1)
    assert store[0]["status"] == "confirmed"
    assert "#1" in result and "confirmed" in result.lower()


def test_confirm_cancellation():
    store = store_with_booking_and_cancellation()
    manager.confirm(store, 2)
    assert store[1]["status"] == "confirmed"


def test_confirm_leaves_other_requests_alone():
    store = store_with_booking_and_cancellation()
    manager.confirm(store, 1)
    assert store[1]["status"] == "pending"


def test_confirm_unknown_id_is_an_error():
    assert unchanged_after(lambda s: manager.confirm(s, 9))


def test_cannot_confirm_twice():
    store = store_with_booking_and_cancellation()
    manager.confirm(store, 1)
    before = copy.deepcopy(store)
    assert manager.confirm(store, 1).startswith("ERROR")
    assert store == before


def test_cannot_confirm_a_declined_request():
    store = store_with_booking_and_cancellation()
    manager.decline(store, 1)
    assert manager.confirm(store, 1).startswith("ERROR")
    assert store[0]["status"] == "declined"


def test_updated_request_is_still_pending_and_can_be_confirmed():
    store = store_with_booking_and_cancellation()
    handlers.update_request({"request_id": 1, "party_size": 4}, RESTAURANT, store)
    manager.confirm(store, 1)
    assert store[0]["status"] == "confirmed"


# ---------- decline ----------

def test_decline_with_reason():
    store = store_with_booking_and_cancellation()
    result = manager.decline(store, 1, reason="fully booked")
    assert store[0]["status"] == "declined"
    assert store[0]["decline_reason"] == "fully booked"
    assert "#1" in result and "declined" in result.lower()


def test_decline_without_reason():
    store = store_with_booking_and_cancellation()
    manager.decline(store, 1)
    assert store[0]["status"] == "declined"


def test_decline_unknown_id_is_an_error():
    assert unchanged_after(lambda s: manager.decline(s, 9))


def test_cannot_decline_a_confirmed_request():
    store = store_with_booking_and_cancellation()
    manager.confirm(store, 1)
    assert manager.decline(store, 1).startswith("ERROR")
    assert store[0]["status"] == "confirmed"


# ---------- suggest_time ----------

def test_suggest_time():
    store = store_with_booking_and_cancellation()
    result = manager.suggest_time(store, 1, "21:00", RESTAURANT, now=NOW)
    assert store[0]["status"] == "suggested"
    assert store[0]["suggested_time"] == "21:00"
    assert store[0]["time"] == "20:00"          # guest hasn't agreed yet
    assert "#1" in result and "21:00" in result


def test_suggest_time_must_pass_the_guardrails():
    # Thursday 13:00 is inside the no-booking window
    assert unchanged_after(lambda s: manager.suggest_time(s, 1, "13:00", RESTAURANT, now=NOW))


def test_suggest_time_bad_format_is_an_error():
    assert unchanged_after(lambda s: manager.suggest_time(s, 1, "9pm", RESTAURANT, now=NOW))


def test_cannot_suggest_a_time_for_a_cancellation():
    assert unchanged_after(lambda s: manager.suggest_time(s, 2, "21:00", RESTAURANT, now=NOW))


def test_suggest_time_unknown_id_is_an_error():
    assert unchanged_after(lambda s: manager.suggest_time(s, 9, "21:00", RESTAURANT, now=NOW))


def test_cannot_suggest_for_a_confirmed_request():
    store = store_with_booking_and_cancellation()
    manager.confirm(store, 1)
    assert manager.suggest_time(store, 1, "21:00", RESTAURANT, now=NOW).startswith("ERROR")
    assert store[0]["status"] == "confirmed"
