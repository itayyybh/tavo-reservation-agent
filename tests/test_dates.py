"""Spec for bug 2: dates and the clock.

Part A: a date or time that doesn't exist crashes the conversation.
  DATE_PATTERN / TIME_PATTERN only check the SHAPE ("2026-02-31" and "20:75"
  match). Then datetime.strptime raises ValueError inside validate_booking,
  and the whole turn dies instead of the model getting an ERROR it can fix.

  validate_booking(args, restaurant, now=None) -> list of errors
    A date that isn't a real calendar date -> an error that names "date",
    never an exception. Same for a time that isn't a real time ("20:75",
    "25:00") -> an error that names "time".
  submit_request / update_request -> "ERROR ...", store unchanged.
  submit_cancellation -> "ERROR ..." for an unreal date or time too
    (today it accepts "2026-02-31").

Part B: at night the bot gets the day wrong.
  Render's server runs in UTC. datetime.now() there is 2 hours behind Israel
  (3 in summer), so at 00:30 in Tel Aviv the bot still thinks it's
  yesterday: "today", "tomorrow" and the past-date check are all off.

  israel_now(utc_now=None) -> datetime
    The current wall-clock time in Asia/Jerusalem, as a NAIVE datetime
    (no tzinfo), so it compares with the booking moments validate_booking
    builds. Use zoneinfo.ZoneInfo("Asia/Jerusalem") — it knows summer time.
    utc_now: an aware UTC datetime to convert instead of the real clock
    (that's how the tests control the time). None -> the real clock.

  Then every place that makes "now" for the bot uses handlers.israel_now()
  instead of datetime.now(): demo/web.py lines 208 and 251, chat.py lines
  20 and 31. (web.py line 190 only times a reply — it can stay.)

Save as tests/test_dates.py.  Run:  pytest -v tests/test_dates.py
"""
import copy
from datetime import datetime, timezone

import handlers
from tests.test_handlers import RESTAURANT, good_booking


def booking(**changes):
    args = good_booking()
    args.update(changes)
    return args


# ---------- Part A: dates and times that don't exist ----------

def test_february_31_is_an_error_not_a_crash():
    errors = handlers.validate_booking(booking(date="2026-02-31"), RESTAURANT)
    assert any("date" in e for e in errors)


def test_month_13_is_an_error_not_a_crash():
    errors = handlers.validate_booking(booking(date="2026-13-01"), RESTAURANT)
    assert any("date" in e for e in errors)


def test_day_zero_is_an_error_not_a_crash():
    errors = handlers.validate_booking(booking(date="2026-11-00"), RESTAURANT)
    assert any("date" in e for e in errors)


def test_unreal_date_with_a_clock_is_an_error_not_a_crash():
    now = datetime(2026, 11, 4, 12, 0)
    errors = handlers.validate_booking(booking(date="2026-02-31"), RESTAURANT, now=now)
    assert any("date" in e for e in errors)


def test_minute_75_is_an_error_not_a_crash():
    now = datetime(2026, 11, 4, 12, 0)
    errors = handlers.validate_booking(booking(time="20:75"), RESTAURANT, now=now)
    assert any("time" in e for e in errors)


def test_hour_25_is_an_error():
    errors = handlers.validate_booking(booking(time="25:00"), RESTAURANT)
    assert any("time" in e for e in errors)


def test_leap_day_2028_is_a_real_date():
    # 2028 is a leap year: Feb 29 exists. Only check nothing complains about
    # the date itself (the restaurant's other rules may still apply).
    errors = handlers.validate_booking(booking(date="2028-02-29"), RESTAURANT)
    assert not any(e.startswith("date") for e in errors)


def test_leap_day_2027_does_not_exist():
    errors = handlers.validate_booking(booking(date="2027-02-29"), RESTAURANT)
    assert any("date" in e for e in errors)


def test_submit_with_unreal_date_stores_nothing():
    store = []
    result = handlers.submit_request(booking(date="2026-02-31"), RESTAURANT, store)
    assert result.startswith("ERROR")
    assert store == []


def test_update_to_unreal_date_keeps_the_old_booking():
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store)
    before = copy.deepcopy(store)
    result = handlers.update_request({"request_id": 1, "date": "2026-02-31"}, RESTAURANT, store)
    assert result.startswith("ERROR")
    assert store == before


def test_run_tool_returns_an_error_for_unreal_date():
    # Through the same path the agent uses — must come back as a string.
    store = []
    result = handlers.run_tool(
        "submit_request", booking(date="2026-02-31"), RESTAURANT, store,
        now=datetime(2026, 11, 4, 12, 0),
    )
    assert result.startswith("ERROR")


def test_cancellation_with_unreal_date_is_an_error():
    store = []
    result = handlers.submit_cancellation({"name": "דנה", "date": "2026-02-31"}, store)
    assert result.startswith("ERROR")
    assert store == []


def test_cancellation_with_unreal_time_is_an_error():
    store = []
    result = handlers.submit_cancellation(
        {"name": "דנה", "date": "2026-11-05", "time": "25:00"}, store
    )
    assert result.startswith("ERROR")
    assert store == []


# ---------- Part B: Israel time ----------

def utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


def test_winter_israel_is_utc_plus_2():
    assert handlers.israel_now(utc(2026, 12, 23, 10, 0)) == datetime(2026, 12, 23, 12, 0)


def test_summer_israel_is_utc_plus_3():
    assert handlers.israel_now(utc(2026, 7, 1, 10, 0)) == datetime(2026, 7, 1, 13, 0)


def test_after_midnight_in_israel_is_already_the_next_day():
    # 22:30 UTC on Thursday = 00:30 Friday in Tel Aviv.
    now = handlers.israel_now(utc(2026, 12, 24, 22, 30))
    assert now == datetime(2026, 12, 25, 0, 30)
    assert now.strftime("%A") == "Friday"


def test_israel_now_is_naive():
    assert handlers.israel_now(utc(2026, 12, 23, 10, 0)).tzinfo is None


def test_israel_now_without_an_argument_uses_the_real_clock():
    real = handlers.israel_now()
    expected = handlers.israel_now(datetime.now(timezone.utc))
    assert abs((expected - real).total_seconds()) < 5


def test_tonight_after_midnight_tomorrows_booking_is_not_in_the_past():
    # 00:30 Friday in Israel. A booking for Friday 20:00 is today, not the past,
    # and a booking for Thursday 20:00 is in the past.
    now = handlers.israel_now(utc(2026, 12, 24, 22, 30))
    friday = handlers.validate_booking(booking(date="2026-12-25", time="20:00"), RESTAURANT, now=now)
    thursday = handlers.validate_booking(booking(date="2026-12-24", time="20:00"), RESTAURANT, now=now)
    assert not any("past" in e for e in friday)
    assert any("past" in e for e in thursday)
