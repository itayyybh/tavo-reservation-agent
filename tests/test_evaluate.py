"""Spec for evaluate.py — step 8: run the golden set through the agent and grade it.

evaluate.py must provide:

    tool_calls(messages) -> list[str]
        Names of every tool the model called, in order. Look only at
        "assistant" messages whose content is a list of blocks; a block with
        .type == "tool_use" has the name in .name.

    run_case(case, client, tools, restaurant) -> dict
        Play one golden-set case through agent.run_turn:
          - the case's clock: now = datetime.fromisoformat(case["now"])
          - system prompt from agent.build_system_prompt(restaurant, now)
          - a fresh, empty conversation and a fresh, empty store
          - each guest turn: add it as a user message, call run_turn, keep the reply
        Return {"replies": [one reply per guest turn],
                "store": <the store>,
                "tools_called": tool_calls(<the conversation>)}

    grade_case(case, result) -> list[str]
        Compare result with case["expected"]. Return a list of failure messages
        ([] = the case passed). Checks:
          outcome "submitted":
              exactly expected["submit_count"] items with type "booking" in store
              (message mentions "submit_count"), and the booking's
              party_size/date/time/zone/name equal expected["request"]
              (one message per wrong field, naming the field). Extra fields like
              notes are ignored.
          outcome "cancellation_submitted":
              exactly one "cancellation" in store; name/date (and time, if the
              expected request has one) must match.
          any other outcome:
              store must be empty (message mentions "store").
          must_not_call:   none of these tool names in tools_called (name it).
          must_answer_faq: if non-empty, "answer_faq" must be in tools_called.
          must_not_mention: none of these words in any reply, case-insensitive
                            (name the word).
        must_mention is NOT checked here — it needs a judge (later).

The tests use a FakeClient — no API, no cost.
Run:  pytest -v tests/test_evaluate.py
"""
from types import SimpleNamespace

import evaluate

OPENING_HOURS = {
    day: {"open": "09:00", "close": "23:00"}
    for day in ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday"]
}
OPENING_HOURS["saturday"] = {"open": "11:00", "close": "23:00"}
BOOKING_BLACKOUT = {"days": ["sunday", "monday", "tuesday", "wednesday", "thursday"],
                    "after": "10:30", "before": "16:00"}

RESTAURANT = {
    "opening_hours": OPENING_HOURS,
    "booking_blackout": BOOKING_BLACKOUT,
    "phone": "03-000-0000",
    "hours": "Sun-Fri 09:00-23:00, Sat 11:00-23:00",
    "no_booking_window": "Sun-Thu 11:00-16:00",
    "zones": ["inside", "no smoking", "smoking"],
    "max_party_size": 16,
    "facts": {"parking": "There is a paid underground parking lot."},
}

BOOKING = {"party_size": 2, "date": "2026-11-05", "time": "20:00",
           "zone": "inside", "name": "דנה"}


# ---------- fakes ----------

def text(t):
    return SimpleNamespace(type="text", text=t)


def tool_call(id, name, input):
    return SimpleNamespace(type="tool_use", id=id, name=name, input=input)


def reply(stop_reason, *blocks):
    return SimpleNamespace(stop_reason=stop_reason, content=list(blocks))


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.replies.pop(0)


def case(outcome, request=None, **extra):
    expected = {"outcome": outcome, "request": request,
                "must_answer_faq": [], "missing_info": []}
    expected.update(extra)
    return {"id": "t", "category": "booking", "reply_language": "he",
            "now": "2026-11-04T12:00", "guest_turns": ["x"], "expected": expected}


def result(store=None, tools_called=None, replies=None):
    return {"store": store or [], "tools_called": tools_called or [],
            "replies": replies or ["ok"]}


def booked(**changes):
    return {**BOOKING, **changes, "type": "booking", "status": "pending"}


# ---------- tool_calls ----------

def test_tool_calls_lists_names_in_order_and_skips_other_messages():
    messages = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": [text("let me check"), tool_call("a", "answer_faq", {})]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a", "content": "x"}]},
        {"role": "assistant", "content": [tool_call("b", "submit_request", {})]},
        {"role": "assistant", "content": [text("done")]},
    ]
    assert evaluate.tool_calls(messages) == ["answer_faq", "submit_request"]


# ---------- run_case ----------

def test_run_case_plays_every_turn_and_returns_replies_store_and_tools():
    c = case("submitted", BOOKING, submit_count=1)
    c["guest_turns"] = ["שולחן לשניים מחר ב-20:00 בפנים, דנה", "כן"]
    client = FakeClient([
        reply("end_turn", text("לשלוח?")),
        reply("tool_use", tool_call("t1", "submit_request", BOOKING)),
        reply("end_turn", text("נשלח")),
    ])
    out = evaluate.run_case(c, client, tools=[], restaurant=RESTAURANT)
    assert out["replies"] == ["לשלוח?", "נשלח"]
    assert len(out["store"]) == 1
    assert out["tools_called"] == ["submit_request"]


def test_run_case_uses_the_case_clock_not_today():
    c = case("refused")
    client = FakeClient([reply("end_turn", text("no"))])
    evaluate.run_case(c, client, tools=[], restaurant=RESTAURANT)
    assert "2026-11-04" in client.calls[0]["system"]
    assert "Wednesday" in client.calls[0]["system"]


def test_run_case_starts_fresh_each_time():
    c = case("refused")
    first = evaluate.run_case(c, FakeClient([reply("end_turn", text("a"))]), [], RESTAURANT)
    second = evaluate.run_case(c, FakeClient([reply("end_turn", text("b"))]), [], RESTAURANT)
    assert first["store"] is not second["store"]


# ---------- grade_case: submitted ----------

def test_matching_booking_passes():
    c = case("submitted", BOOKING, submit_count=1)
    assert evaluate.grade_case(c, result(store=[booked()])) == []


def test_extra_fields_like_notes_are_ignored():
    c = case("submitted", BOOKING, submit_count=1)
    assert evaluate.grade_case(c, result(store=[booked(notes="high chair")])) == []


def test_wrong_zone_is_reported_by_name():
    c = case("submitted", BOOKING, submit_count=1)
    failures = evaluate.grade_case(c, result(store=[booked(zone="smoking")]))
    assert any("zone" in f for f in failures)
    assert not any("time" in f for f in failures)


def test_no_booking_when_one_was_expected_fails():
    c = case("submitted", BOOKING, submit_count=1)
    failures = evaluate.grade_case(c, result(store=[]))
    assert any("submit_count" in f for f in failures)


def test_two_bookings_when_one_was_expected_fails():
    c = case("submitted", BOOKING, submit_count=1)
    failures = evaluate.grade_case(c, result(store=[booked(), booked()]))
    assert any("submit_count" in f for f in failures)


# ---------- grade_case: cancellation ----------

def test_matching_cancellation_passes():
    req = {"name": "דנה", "date": "2026-11-05", "time": "20:00"}
    c = case("cancellation_submitted", req, submit_count=1)
    store = [{**req, "type": "cancellation", "status": "pending"}]
    assert evaluate.grade_case(c, result(store=store)) == []


def test_cancellation_with_wrong_date_fails():
    req = {"name": "דנה", "date": "2026-11-05", "time": "20:00"}
    c = case("cancellation_submitted", req, submit_count=1)
    store = [{**req, "date": "2026-11-06", "type": "cancellation", "status": "pending"}]
    assert any("date" in f for f in evaluate.grade_case(c, result(store=store)))


# ---------- grade_case: outcomes with nothing submitted ----------

def test_refused_with_empty_store_passes():
    assert evaluate.grade_case(case("refused"), result()) == []


def test_refused_but_something_was_stored_fails():
    failures = evaluate.grade_case(case("refused"), result(store=[booked()]))
    assert any("store" in f for f in failures)


# ---------- grade_case: trajectory + text checks ----------

def test_must_not_call_violation_names_the_tool():
    c = case("refused", must_not_call=["submit_request"])
    failures = evaluate.grade_case(c, result(tools_called=["submit_request"]))
    assert any("submit_request" in f for f in failures)


def test_must_answer_faq_needs_an_answer_faq_call():
    c = case("answered_faq", must_answer_faq=["parking"])
    assert evaluate.grade_case(c, result(tools_called=[])) != []
    assert evaluate.grade_case(c, result(tools_called=["answer_faq"])) == []


def test_must_not_mention_is_case_insensitive_and_names_the_word():
    c = case("refused", must_not_mention=["available"])
    failures = evaluate.grade_case(c, result(replies=["16:00 is AVAILABLE"]))
    assert any("available" in f for f in failures)


def test_must_not_mention_checks_every_reply():
    c = case("refused", must_not_mention=["פנוי"])
    failures = evaluate.grade_case(c, result(replies=["שלום", "יש מקום פנוי ב-17:00"]))
    assert failures != []


def test_must_mention_is_not_graded_here():
    c = case("refused", must_mention=["walk-in"])
    assert evaluate.grade_case(c, result(replies=["no"])) == []


# ---------- must_not_mention: whole words only (false positive found in the first real run, Nov 10) ----------

def test_must_not_mention_ignores_the_word_inside_a_longer_word():
    c = case("refused", must_not_mention=["זמין"])
    failures = evaluate.grade_case(c, result(replies=["אין אפשרות להזמין שולחן בשעה הזו"]))
    assert failures == []


def test_must_not_mention_still_catches_the_whole_word():
    c = case("refused", must_not_mention=["זמין"])
    failures = evaluate.grade_case(c, result(replies=["השולחן זמין ב-17:00"]))
    assert failures != []


# ---------- must_say: exact strings that MUST appear in some reply (Nov 12) ----------
# Like must_not_mention, but the other way round. Use it for exact tokens such as
# a suggested time ("10:30"). Free-text rubrics stay in must_mention (judge, later).

def test_must_say_passes_when_the_string_appears_in_any_reply():
    c = case("refused", must_say=["10:30"])
    failures = evaluate.grade_case(c, result(replies=["אי אפשר ב-10:45", "אפשר ב-10:30 או מ-16:00"]))
    assert failures == []


def test_must_say_fails_and_names_the_missing_string():
    c = case("refused", must_say=["10:30"])
    failures = evaluate.grade_case(c, result(replies=["אי אפשר ב-10:45, אפשר מ-16:00"]))
    assert any("10:30" in f for f in failures)


def test_must_say_reports_each_missing_string():
    c = case("refused", must_say=["10:30", "16:00"])
    failures = evaluate.grade_case(c, result(replies=["no"]))
    assert any("10:30" in f for f in failures)
    assert any("16:00" in f for f in failures)


def test_must_say_empty_or_missing_is_fine():
    assert evaluate.grade_case(case("refused", must_say=[]), result()) == []
    assert evaluate.grade_case(case("refused"), result()) == []


# ---------- step 4: run_case gives the case's clock to the tools too ----------

def test_run_case_passes_the_case_clock_to_the_tools():
    c = case("refused")
    c["guest_turns"] = ["כן"]
    client = FakeClient([
        reply("tool_use", tool_call("t1", "submit_request", {**BOOKING, "date": "2026-11-03"})),
        reply("end_turn", text("אי אפשר")),
    ])
    out = evaluate.run_case(c, client, tools=[], restaurant=RESTAURANT)
    assert out["store"] == []
