"""Spec for agent.py — the agent loop (step 3c).

agent.py must provide:

    build_system_prompt(restaurant, now) -> str
        `now` is a datetime. The prompt must contain:
          - today's date as YYYY-MM-DD and the weekday name in English
          - restaurant["hours"] and restaurant["no_booking_window"]
          - restaurant["phone"]
        (plus your own rules: role, reply in the guest's language,
         plain text with no markdown, confirm before submitting...)

    run_turn(client, messages, system, tools, restaurant, store,
             model="claude-haiku-5-5", max_iterations=5) -> str
        One guest turn. `messages` already ends with the guest's message.
        Loop:
          1. call client.messages.create(model=..., max_tokens=..., system=...,
             tools=..., messages=...)
          2. append {"role": "assistant", "content": response.content}
             (the WHOLE content list — thinking blocks included)
          3. stop_reason == "tool_use":
               for every block with type "tool_use", run
               handlers.run_tool(block.name, block.input, restaurant, store)
               and collect {"type": "tool_result", "tool_use_id": block.id,
                            "content": <result string>}
               append ONE {"role": "user", "content": [all tool_results]}
               and go back to 1.
             stop_reason == "end_turn":
               return the text of all "text" blocks joined together.
             anything else (e.g. "max_tokens"):
               return a fallback message that contains restaurant["phone"].
          4. after max_iterations model calls without an answer:
               return the same kind of fallback (with the phone).
        `messages` is changed in place, so the conversation keeps its history.

The tests use a FakeClient that returns scripted responses — no API, no cost.

Run:  pytest -v tests/test_agent.py
"""
from datetime import datetime
from types import SimpleNamespace

import agent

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


# ---------- fakes ----------

def text(t):
    return SimpleNamespace(type="text", text=t)


def thinking():
    return SimpleNamespace(type="thinking", thinking="", signature="sig")


def tool_call(id, name, input):
    return SimpleNamespace(type="tool_use", id=id, name=name, input=input)


def reply(stop_reason, *blocks):
    return SimpleNamespace(stop_reason=stop_reason, content=list(blocks))


class FakeClient:
    """Pretends to be anthropic.Anthropic(). Returns the scripted replies in order
    and records every call so tests can look at what was sent."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.messages = self  # so client.messages.create(...) works

    def create(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.replies.pop(0)


def start(guest_text):
    return [{"role": "user", "content": guest_text}]


def run(client, messages, store=None):
    return agent.run_turn(
        client=client, messages=messages, system="SYSTEM", tools=[],
        restaurant=RESTAURANT, store=[] if store is None else store,
    )


# ---------- build_system_prompt ----------

def test_system_prompt_has_date_and_weekday():
    p = agent.build_system_prompt(RESTAURANT, datetime(2026, 11, 4, 12, 0))
    assert "2026-11-04" in p
    assert "Wednesday" in p


def test_system_prompt_has_hours_window_and_phone():
    p = agent.build_system_prompt(RESTAURANT, datetime(2026, 11, 4, 12, 0))
    assert RESTAURANT["hours"] in p
    assert RESTAURANT["no_booking_window"] in p
    assert RESTAURANT["phone"] in p


# ---------- run_turn: plain answer ----------

def test_plain_text_answer_is_returned():
    client = FakeClient([reply("end_turn", text("שלום! איך אפשר לעזור?"))])
    assert run(client, start("היי")) == "שלום! איך אפשר לעזור?"


def test_model_is_called_with_system_tools_and_model_name():
    client = FakeClient([reply("end_turn", text("hi"))])
    run(client, start("hi"))
    call = client.calls[0]
    assert call["system"] == "SYSTEM"
    assert call["tools"] == []
    assert call["model"] == "claude-haiku-5-5"
    assert call["max_tokens"] >= 1000


def test_assistant_reply_is_added_to_history():
    messages = start("hi")
    client = FakeClient([reply("end_turn", text("hello"))])
    run(client, messages)
    assert messages[-1]["role"] == "assistant"


def test_thinking_blocks_are_kept_but_not_returned():
    messages = start("hi")
    client = FakeClient([reply("end_turn", thinking(), text("hello"))])
    assert run(client, messages) == "hello"
    assert messages[-1]["content"][0].type == "thinking"


# ---------- run_turn: one tool call ----------

def faq_then_answer():
    return FakeClient([
        reply("tool_use", thinking(), tool_call("t1", "answer_faq", {"topic": "parking"})),
        reply("end_turn", text("יש חניון בתשלום")),
    ])


def test_tool_call_then_answer():
    assert run(faq_then_answer(), start("יש חניה?")) == "יש חניון בתשלום"


def test_tool_result_is_sent_back_with_the_matching_id():
    client = faq_then_answer()
    run(client, start("יש חניה?"))
    second_call_messages = client.calls[1]["messages"]
    tool_msg = second_call_messages[-1]
    assert tool_msg["role"] == "user"
    result = tool_msg["content"][0]
    assert result["type"] == "tool_result"
    assert result["tool_use_id"] == "t1"
    assert "underground parking" in result["content"]


def test_history_order_after_a_tool_call():
    messages = start("יש חניה?")
    run(faq_then_answer(), messages)
    assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant"]


def test_submit_request_reaches_the_store():
    store = []
    client = FakeClient([
        reply("tool_use", tool_call("t1", "submit_request", {
            "name": "דנה", "date": "2026-11-05", "time": "20:00",
            "party_size": 2, "zone": "inside"})),
        reply("end_turn", text("הבקשה נשלחה")),
    ])
    run(client, start("כן"), store)
    assert len(store) == 1 and store[0]["status"] == "pending"


def test_bad_tool_args_send_the_error_back_to_the_model():
    store = []
    client = FakeClient([
        reply("tool_use", tool_call("t1", "submit_request", {"name": "דנה"})),
        reply("end_turn", text("חסרים פרטים")),
    ])
    run(client, start("כן"), store)
    result = client.calls[1]["messages"][-1]["content"][0]["content"]
    assert result.startswith("ERROR")
    assert store == []


# ---------- run_turn: two tools in one reply ----------

def test_two_tool_calls_in_one_reply_get_one_user_message_with_two_results():
    client = FakeClient([
        reply("tool_use",
              tool_call("a", "answer_faq", {"topic": "parking"}),
              tool_call("b", "answer_faq", {"topic": "pool"})),
        reply("end_turn", text("ok")),
    ])
    run(client, start("?"))
    results = client.calls[1]["messages"][-1]["content"]
    assert [r["tool_use_id"] for r in results] == ["a", "b"]


# ---------- run_turn: safety ----------

def test_max_tokens_returns_fallback_with_phone():
    client = FakeClient([reply("max_tokens", text("חצי משפ"))])
    out = run(client, start("hi"))
    assert RESTAURANT["phone"] in out
    assert "חצי משפ" not in out


def test_loop_stops_after_max_iterations():
    looping = [reply("tool_use", tool_call(f"t{i}", "answer_faq", {"topic": "x"})) for i in range(10)]
    client = FakeClient(looping)
    out = agent.run_turn(client=client, messages=start("?"), system="S", tools=[],
                         restaurant=RESTAURANT, store=[], max_iterations=3)
    assert len(client.calls) == 3
    assert RESTAURANT["phone"] in out


# ---------- step 4: run_turn passes the clock to the tools ----------
# run_turn(..., now=None) passes now on to handlers.run_tool.

def test_run_turn_passes_now_so_past_bookings_are_refused():
    from datetime import datetime
    store = []
    client = FakeClient([
        reply("tool_use", tool_call("t1", "submit_request", {
            "name": "דנה", "date": "2026-11-03", "time": "20:00",
            "party_size": 2, "zone": "inside"})),
        reply("end_turn", text("אי אפשר")),
    ])
    agent.run_turn(client=client, messages=start("כן"), system="S", tools=[],
                   restaurant=RESTAURANT, store=store, now=datetime(2026, 11, 4, 12, 0))
    assert store == []
    assert client.calls[1]["messages"][-1]["content"][0]["content"].startswith("ERROR")


# ---------- step 5.2: run_turn passes the conversation id to the tools ----------
# run_turn(..., now=None, conversation_id=None) passes conversation_id on to
# handlers.run_tool. The model never sees it and never sends it.

def test_run_turn_passes_conversation_id_to_the_store():
    store = []
    client = FakeClient([
        reply("tool_use", tool_call("t1", "submit_request", {
            "name": "דנה", "date": "2026-11-05", "time": "20:00",
            "party_size": 2, "zone": "inside"})),
        reply("end_turn", text("הבקשה נשלחה")),
    ])
    agent.run_turn(client=client, messages=start("כן"), system="S", tools=[],
                   restaurant=RESTAURANT, store=store, conversation_id="c1")
    assert store[0]["conversation_id"] == "c1"


def test_conversation_id_is_not_sent_to_the_model():
    client = FakeClient([reply("end_turn", text("שלום"))])
    agent.run_turn(client=client, messages=start("היי"), system="S", tools=[],
                   restaurant=RESTAURANT, store=[], conversation_id="c1")
    assert "c1" not in str(client.calls[0])


# ---------- step 8b: counting tokens ----------
# run_turn(..., usage=None)
#   If usage is a dict, add each API call's numbers to it:
#     usage["input_tokens"]  += response.usage.input_tokens
#     usage["output_tokens"] += response.usage.output_tokens
#     usage["api_calls"]     += 1
#   Start missing keys at 0. A response with no .usage (like old fakes) counts
#   as 0 tokens but still 1 api call. usage=None -> do nothing (old callers).

def with_usage(response, input_tokens, output_tokens):
    response.usage = SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens)
    return response


def test_run_turn_adds_up_tokens_over_every_api_call():
    usage = {}
    client = FakeClient([
        with_usage(reply("tool_use", tool_call("t1", "answer_faq", {"topic": "parking"})), 1000, 50),
        with_usage(reply("end_turn", text("יש חניון")), 1100, 30),
    ])
    agent.run_turn(client=client, messages=start("יש חניה?"), system="S", tools=[],
                   restaurant=RESTAURANT, store=[], usage=usage)
    assert usage == {"input_tokens": 2100, "output_tokens": 80, "api_calls": 2}


def test_run_turn_keeps_adding_to_the_same_usage_dict():
    usage = {"input_tokens": 500, "output_tokens": 10, "api_calls": 1}
    client = FakeClient([with_usage(reply("end_turn", text("היי")), 100, 5)])
    agent.run_turn(client=client, messages=start("היי"), system="S", tools=[],
                   restaurant=RESTAURANT, store=[], usage=usage)
    assert usage == {"input_tokens": 600, "output_tokens": 15, "api_calls": 2}


def test_response_without_usage_counts_zero_tokens():
    usage = {}
    client = FakeClient([reply("end_turn", text("היי"))])
    agent.run_turn(client=client, messages=start("היי"), system="S", tools=[],
                   restaurant=RESTAURANT, store=[], usage=usage)
    assert usage == {"input_tokens": 0, "output_tokens": 0, "api_calls": 1}
