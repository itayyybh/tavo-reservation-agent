"""Spec for notify.py — turning a manager decision into a message for the model (step 5.3).

    event_message(entry) -> str
        entry is a store entry the manager just acted on.
        Returns a short text that will be injected into the guest's
        conversation. It always starts with "[SYSTEM]" (so the model knows the
        restaurant wrote it, not the guest) and contains "#<id>".

        booking, status "confirmed"  -> contains "confirmed", the date and the time
        booking, status "declined"   -> contains "declined"; plus the
                                        decline_reason when there is one
        booking, status "suggested"  -> contains the original time AND the
                                        suggested_time (the model must ask the
                                        guest if the new time works)
        cancellation "confirmed"     -> contains "cancellation" and "confirmed"
        cancellation "declined"      -> contains "cancellation" and "declined"
        anything else (e.g. still "pending") -> raise ValueError
            (a bug in OUR code, not something to tell the guest)

Run:  pytest -v tests/test_notify.py
"""
import pytest

import notify


def booking(**changes):
    entry = {"id": 3, "type": "booking", "status": "pending", "name": "רון",
             "date": "2026-11-05", "time": "20:00", "party_size": 6,
             "zone": "inside", "conversation_id": "c1"}
    entry.update(changes)
    return entry


def cancellation(**changes):
    entry = {"id": 4, "type": "cancellation", "status": "pending", "name": "רון",
             "date": "2026-11-05", "conversation_id": "c1"}
    entry.update(changes)
    return entry


def test_every_event_starts_with_the_system_marker():
    for entry in [booking(status="confirmed"), booking(status="declined"),
                  booking(status="suggested", suggested_time="21:00"),
                  cancellation(status="confirmed")]:
        assert notify.event_message(entry).startswith("[SYSTEM]")


def test_confirmed_booking():
    msg = notify.event_message(booking(status="confirmed"))
    assert "#3" in msg
    assert "confirmed" in msg.lower()
    assert "2026-11-05" in msg and "20:00" in msg


def test_declined_booking_with_reason():
    msg = notify.event_message(booking(status="declined", decline_reason="fully booked"))
    assert "#3" in msg
    assert "declined" in msg.lower()
    assert "fully booked" in msg


def test_declined_booking_without_reason():
    msg = notify.event_message(booking(status="declined"))
    assert "declined" in msg.lower()
    assert "None" not in msg            # don't print a missing reason


def test_suggested_time_mentions_both_times():
    msg = notify.event_message(booking(status="suggested", suggested_time="21:00"))
    assert "#3" in msg
    assert "20:00" in msg and "21:00" in msg


def test_confirmed_cancellation():
    msg = notify.event_message(cancellation(status="confirmed"))
    assert "#4" in msg
    assert "cancellation" in msg.lower() and "confirmed" in msg.lower()


def test_declined_cancellation():
    msg = notify.event_message(cancellation(status="declined"))
    assert "cancellation" in msg.lower() and "declined" in msg.lower()


def test_pending_entry_is_a_bug():
    with pytest.raises(ValueError):
        notify.event_message(booking())
