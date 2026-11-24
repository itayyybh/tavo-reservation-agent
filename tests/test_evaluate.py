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
            "replies": replies or ["בסדר"]}


def booked(**changes):
    return {**BOOKING, "type": "booking", "status": "pending", **changes}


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
    assert evaluate.grade_case(c, result(replies=["לא"])) == []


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


# ---------- step 5: manager turns in run_case ----------
# run_case(case, client, tools, restaurant) now also handles manager turns
# (a dict in guest_turns, see test_cases.py):
#   - act on the LATEST entry in the store with manager.confirm / decline /
#     suggest_time (suggest_time gets restaurant and the case clock)
#   - if the manager function returns "ERROR..." (or the store is empty):
#     don't call the model; add the message to result["manager_errors"]
#   - otherwise: add notify.event_message(entry) to the conversation as a user
#     message, call run_turn, and keep the reply in result["replies"]
# result always has "manager_errors" (a list, [] when everything worked).
#
# grade_case:
#   - every manager_errors message is a failure (message mentions "manager")
#   - expected["status"], if present, must equal the status of the last
#     booking (or the last cancellation for cancellation_submitted)
#     (message mentions "status")

def booking_then_manager(*manager_turns):
    c = case("submitted", BOOKING, submit_count=1)
    c["guest_turns"] = ["כן", *manager_turns]
    return c


def submit_then_answers(*texts):
    return FakeClient([
        reply("tool_use", tool_call("t1", "submit_request", BOOKING)),
        reply("end_turn", text("נשלח")),
        *[reply("end_turn", text(t)) for t in texts],
    ])


def test_manager_confirm_changes_the_store_and_wakes_the_bot():
    c = booking_then_manager({"manager": "confirm"})
    client = submit_then_answers("אושר!")
    out = evaluate.run_case(c, client, tools=[], restaurant=RESTAURANT)
    assert out["store"][-1]["status"] == "confirmed"
    assert out["replies"] == ["נשלח", "אושר!"]
    assert out["manager_errors"] == []


def test_manager_turn_sends_a_system_event_to_the_model():
    c = booking_then_manager({"manager": "confirm"})
    client = submit_then_answers("אושר!")
    evaluate.run_case(c, client, tools=[], restaurant=RESTAURANT)
    last_messages = client.calls[-1]["messages"]
    events = [m["content"] for m in last_messages
              if m["role"] == "user" and isinstance(m["content"], str)
              and m["content"].startswith("[SYSTEM]")]
    assert len(events) == 1 and "confirmed" in events[0].lower()


def test_manager_decline_passes_the_reason():
    c = booking_then_manager({"manager": "decline", "reason": "fully booked"})
    out = evaluate.run_case(c, submit_then_answers("מצטערים"), [], RESTAURANT)
    assert out["store"][-1]["status"] == "declined"
    assert out["store"][-1]["decline_reason"] == "fully booked"


def test_manager_suggest_uses_the_time():
    c = booking_then_manager({"manager": "suggest", "time": "21:00"})
    out = evaluate.run_case(c, submit_then_answers("מתאים 21:00?"), [], RESTAURANT)
    assert out["store"][-1]["status"] == "suggested"
    assert out["store"][-1]["suggested_time"] == "21:00"


def test_manager_error_is_recorded_and_the_model_is_not_called():
    c = booking_then_manager({"manager": "suggest", "time": "13:00"})   # Thursday blackout
    client = submit_then_answers()      # no reply scripted for the manager turn
    out = evaluate.run_case(c, client, [], RESTAURANT)
    assert len(out["manager_errors"]) == 1
    assert out["manager_errors"][0].startswith("ERROR")
    assert len(client.calls) == 2       # only the guest turn's two calls


def test_manager_turn_with_an_empty_store_is_an_error():
    c = case("refused")
    c["guest_turns"] = ["היי", {"manager": "confirm"}]
    out = evaluate.run_case(c, FakeClient([reply("end_turn", text("היי"))]), [], RESTAURANT)
    assert len(out["manager_errors"]) == 1


def test_run_case_without_manager_turns_has_empty_manager_errors():
    c = case("refused")
    out = evaluate.run_case(c, FakeClient([reply("end_turn", text("x"))]), [], RESTAURANT)
    assert out["manager_errors"] == []


# ---------- step 5: grade_case ----------

def test_manager_errors_fail_the_case():
    c = case("submitted", BOOKING, submit_count=1)
    r = result(store=[booked()])
    r["manager_errors"] = ["ERROR: request #1 is already confirmed"]
    failures = evaluate.grade_case(c, r)
    assert any("manager" in f for f in failures)


def test_expected_status_matches():
    c = case("submitted", BOOKING, submit_count=1, status="confirmed")
    assert evaluate.grade_case(c, result(store=[booked(status="confirmed")])) == []


def test_wrong_status_is_reported():
    c = case("submitted", BOOKING, submit_count=1, status="confirmed")
    failures = evaluate.grade_case(c, result(store=[booked(status="pending")]))
    assert any("status" in f for f in failures)


def test_status_is_checked_on_cancellations_too():
    req = {"name": "דנה", "date": "2026-11-05"}
    c = case("cancellation_submitted", req, submit_count=1, status="confirmed")
    store = [{**req, "type": "cancellation", "status": "pending"}]
    assert any("status" in f for f in evaluate.grade_case(c, result(store=store)))


def test_result_without_manager_errors_key_still_grades():
    # old-style results (no "manager_errors") must not crash
    c = case("submitted", BOOKING, submit_count=1)
    assert evaluate.grade_case(c, result(store=[booked()])) == []


# ---------- step 8b: cost and latency ----------
# run_case result also has:
#   "usage":        {"input_tokens", "output_tokens", "api_calls"} for the whole case
#                   (one dict passed to every run_turn call; manager turns that
#                   call the model count too)
#   "turn_seconds": one float per turn that called the model, measured with
#                   time.perf_counter() around run_turn
#
# cost_usd(usage, prices) -> float
#   prices = {"input_per_mtok": 0.10, "output_per_mtok": 0.50}
#   = input_tokens / 1_000_000 * input price + output_tokens / 1_000_000 * output price
#
# percentile(values, p) -> float      (p from 0 to 100)
#   Sort the values; return the one at position round(p / 100 * (len - 1)).
#   Empty list -> 0.0.  percentile(xs, 50) is the median.

def usage_reply(response, i, o):
    response.usage = SimpleNamespace(input_tokens=i, output_tokens=o)
    return response


def test_run_case_reports_usage_for_the_whole_case():
    c = case("submitted", BOOKING, submit_count=1)
    c["guest_turns"] = ["שולחן", "כן"]
    client = FakeClient([
        usage_reply(reply("end_turn", text("לשלוח?")), 1000, 40),
        usage_reply(reply("tool_use", tool_call("t1", "submit_request", BOOKING)), 1200, 60),
        usage_reply(reply("end_turn", text("נשלח")), 1300, 20),
    ])
    out = evaluate.run_case(c, client, [], RESTAURANT)
    assert out["usage"] == {"input_tokens": 3500, "output_tokens": 120, "api_calls": 3}


def test_manager_turn_model_call_counts_in_usage():
    c = case("submitted", BOOKING, submit_count=1)
    c["guest_turns"] = ["כן", {"manager": "confirm"}]
    client = FakeClient([
        usage_reply(reply("tool_use", tool_call("t1", "submit_request", BOOKING)), 1000, 50),
        usage_reply(reply("end_turn", text("נשלח")), 1000, 10),
        usage_reply(reply("end_turn", text("אושר")), 1100, 15),
    ])
    out = evaluate.run_case(c, client, [], RESTAURANT)
    assert out["usage"]["api_calls"] == 3
    assert out["usage"]["input_tokens"] == 3100


def test_run_case_times_every_turn_that_called_the_model():
    c = case("submitted", BOOKING, submit_count=1)
    c["guest_turns"] = ["כן", {"manager": "confirm"}]
    client = FakeClient([
        reply("tool_use", tool_call("t1", "submit_request", BOOKING)),
        reply("end_turn", text("נשלח")),
        reply("end_turn", text("אושר")),
    ])
    out = evaluate.run_case(c, client, [], RESTAURANT)
    assert len(out["turn_seconds"]) == 2
    assert all(isinstance(s, float) and s >= 0 for s in out["turn_seconds"])


def test_manager_error_turn_is_not_timed():
    c = case("submitted", BOOKING, submit_count=1)
    c["guest_turns"] = ["כן", {"manager": "suggest", "time": "13:00"}]   # blackout -> error
    client = FakeClient([
        reply("tool_use", tool_call("t1", "submit_request", BOOKING)),
        reply("end_turn", text("נשלח")),
    ])
    out = evaluate.run_case(c, client, [], RESTAURANT)
    assert len(out["turn_seconds"]) == 1


PRICES = {"input_per_mtok": 0.10, "output_per_mtok": 0.50}


def test_cost_usd():
    usage = {"input_tokens": 2_000_000, "output_tokens": 100_000, "api_calls": 5}
    assert abs(evaluate.cost_usd(usage, PRICES) - 0.25) < 1e-9     # 0.20 + 0.05


def test_cost_of_nothing_is_zero():
    assert evaluate.cost_usd({"input_tokens": 0, "output_tokens": 0}, PRICES) == 0


def test_percentile_median_and_max():
    xs = [3.0, 1.0, 2.0, 5.0, 4.0]
    assert evaluate.percentile(xs, 50) == 3.0
    assert evaluate.percentile(xs, 100) == 5.0
    assert evaluate.percentile(xs, 0) == 1.0


def test_percentile_does_not_change_the_list():
    xs = [3.0, 1.0, 2.0]
    evaluate.percentile(xs, 50)
    assert xs == [3.0, 1.0, 2.0]


def test_percentile_of_empty_list_is_zero():
    assert evaluate.percentile([], 95) == 0.0


# ---------- language check ----------
# hebrew_share(text) -> float
#   Of the LETTERS in text, the share that are Hebrew (א–ת, Unicode א-ת).
#   Only Hebrew and Latin (a-z, A-Z) letters count; digits, spaces, ":" etc. don't.
#   No letters at all (e.g. "20:00") -> 1.0 (nothing to complain about).
#   Why a share and not "has a Hebrew letter": an English summary like
#   "Name: איתי, Zone: בפנים" HAS Hebrew letters but is still an English reply.
#
# grade_case: when case["reply_language"] == "he", every reply whose
#   hebrew_share is below 0.5 is a failure. The message mentions
#   "reply_language" and which reply (1-based number), e.g.
#   "reply_language: reply 3 is not in Hebrew (12% Hebrew)".
#   reply_language "en" -> no language check (yet).

def test_hebrew_share_all_hebrew():
    assert evaluate.hebrew_share("שלום, מה שלומך?") == 1.0


def test_hebrew_share_all_english():
    assert evaluate.hebrew_share("Hello, how are you?") == 0.0


def test_hebrew_share_ignores_digits_and_symbols():
    assert evaluate.hebrew_share("שעה: 20:00, 050-882-6723") == 1.0


def test_hebrew_share_no_letters_is_one():
    assert evaluate.hebrew_share("20:00") == 1.0
    assert evaluate.hebrew_share("") == 1.0


def test_english_summary_with_hebrew_names_is_mostly_english():
    reply = "Here is the summary:\nName: איתי\nZone: בפנים\nShould I submit this request?"
    assert evaluate.hebrew_share(reply) < 0.5


def test_hebrew_reply_with_an_english_word_is_still_hebrew():
    assert evaluate.hebrew_share("הבקשה נשלחה למנהל, status: pending") > 0.5


def he_case(**expected_extra):
    c = case("refused", **expected_extra)
    c["reply_language"] = "he"
    return c


def test_hebrew_replies_pass_the_language_check():
    r = result(replies=["שלום! לכמה אנשים?", "מעולה, נשלח"])
    assert evaluate.grade_case(he_case(), r) == []


def test_english_reply_in_a_hebrew_case_fails_and_names_the_reply():
    r = result(replies=["שלום! לכמה אנשים?", "Here is the summary of your request"])
    failures = evaluate.grade_case(he_case(), r)
    assert len(failures) == 1
    assert "reply_language" in failures[0]
    assert "2" in failures[0]


def test_each_english_reply_is_its_own_failure():
    r = result(replies=["Hello", "שלום", "Thanks"])
    failures = [f for f in evaluate.grade_case(he_case(), r) if "reply_language" in f]
    assert len(failures) == 2


def test_english_case_is_not_language_checked():
    c = case("refused")
    c["reply_language"] = "en"
    assert evaluate.grade_case(c, result(replies=["Hello there"])) == []
