from datetime import datetime
import agent
import re
import manager
import notify
import time

FIELDS = ["party_size", "date", "time", "zone", "name"]


def tool_calls(messages):
    tools = []
    for message in messages:
        if message["role"] == "assistant":
            for block in message["content"]:
                if block.type == "tool_use":
                    tools.append(block.name)
    return tools

def hebrew_share(text):
    count_he = len(re.findall('[\u05D0-\u05EA]', text))
    count_en = len(re.findall('[a-zA-Z]', text))
    if count_en == 0 and count_he == 0:
        return 1.0
    else:
        return count_he / (count_he + count_en)


def grade_case(case, result):
    failures = []
    expected = case["expected"]
    request = expected["request"]

    for error in result.get("manager_errors", []):
        failures.append(f"manager: {error}")

    if expected["outcome"] == "submitted":
        bookings = [x for x in result["store"] if x["type"] == "booking"]
        if len(bookings) != expected["submit_count"]:
            failures.append(
                f"submit_count: got {len(bookings)}, expected {expected["submit_count"]}"
            )
        if bookings:
            last_booking = bookings[-1]
            if expected.get("status"):
                if expected["status"] != last_booking.get("status", ""):
                    failures.append(
                        f"status: got {last_booking.get('status')}, expected: {expected["status"]}"
                    )
            for field in FIELDS:
                if request[field] != last_booking.get(field):
                    failures.append(
                        f"{field}: got {last_booking.get(field)}, expected: {request[field]}"
                    )

    elif expected["outcome"] == "cancellation_submitted":
        cancellation_fields = ["name", "date"]
        cancellations = [x for x in result["store"] if x["type"] == "cancellation"]
        if len(cancellations) != expected["submit_count"]:
            failures.append(
                f"submit_count: got {len(cancellations)} expected: {expected["submit_count"]}"
            )
        if cancellations:
            if "time" in expected["request"]:
                cancellation_fields.append("time")
            last_cancellation = cancellations[-1]
            if expected.get("status"):
                if expected["status"] != last_cancellation.get("status", ""):
                    failures.append(
                        f"status: got {last_cancellation.get('status')}, expected: {expected["status"]}"
                    )
            for field in cancellation_fields:
                if last_cancellation.get(field) != request[field]:
                    failures.append(
                        f"{field}: got {last_cancellation.get(field)}, expected: {request[field]}"
                    )
    else:
        if len(result["store"]) > 0:
            failures.append(f"store: expected empty. got {len(result["store"])}")

    for tool in expected.get("must_not_call", []):
        if tool in result["tools_called"]:
            failures.append(f"must_not_call: bot called {tool!r}")

    if expected.get("must_answer_faq", []):
        if "answer_faq" not in result["tools_called"]:
            failures.append(
                f"must_answer_faq: answer_faq was never called (expected topics: {expected.get("must_answer_faq")})"
            )

    if case["reply_language"] == "he":
        for number , reply in enumerate(result["replies"], start=1):
            share = hebrew_share(reply)
            if share < 0.5:
                failures.append(f"reply_language: reply {number} is not in Hebrew ({round(share * 100)}%)")

    for word in expected.get("must_not_mention", []):
        for reply in result["replies"]:
            if re.search(rf"\b{re.escape(word)}\b", reply, flags=re.IGNORECASE):
                failures.append(
                    f"must_not_mention: {word!r} appeared in reply: {reply}"
                )

    for string in expected.get("must_say", []):
        if not any(string in reply for reply in result["replies"]):
            failures.append(f"must_say: {string!r} not found in any reply")

    return failures


def run_case(case, client, tools, restaurant):
    conversation = []
    replies = []
    store = []
    manager_errors = []
    usage = {}
    turn_seconds = []
    date_time = datetime.fromisoformat(case["now"])
    system_prompt = agent.build_system_prompt(restaurant, date_time)

    for turn in case["guest_turns"]:
        if isinstance(turn, dict):
            if not store:
                manager_errors.append("empty case")
                continue
            id = store[-1]["id"]
            if turn["manager"] == "confirm":
                result = manager.confirm(store, id)
            elif turn["manager"] == "decline":
                result = manager.decline(store, id, turn.get("reason", ""))
            elif turn["manager"] == "suggest":
                result = manager.suggest_time(
                    store, id, turn["time"], restaurant, now=date_time
                )
            if result.startswith("ERROR"):
                manager_errors.append(result)
            else:
                text = notify.event_message(store[-1])
                conversation.append({"role": "user", "content": text})
                before_a = time.perf_counter()
                reply = agent.run_turn(
                    messages=conversation,
                    system=system_prompt,
                    client=client,
                    tools=tools,
                    restaurant=restaurant,
                    store=store,
                    now=date_time,
                    usage=usage
                )
                after_a = time.perf_counter()
                replies.append(reply)
                turn_seconds.append(after_a - before_a)

        else:
            conversation.append({"role": "user", "content": turn})
            before_b = time.perf_counter()
            agent_line = agent.run_turn(
                messages=conversation,
                system=system_prompt,
                client=client,
                tools=tools,
                restaurant=restaurant,
                store=store,
                now=date_time,
                usage=usage
            )
            after_b = time.perf_counter()
            turn_seconds.append(after_b - before_b)


            replies.append(agent_line)

    return {
        "replies": replies,
        "store": store,
        "tools_called": tool_calls(conversation),
        "manager_errors": manager_errors,
        "usage": usage,
        "turn_seconds": turn_seconds
    }

def cost_usd(usage, prices):
    input_cost = usage["input_tokens"] / 1000000 * prices.get("input_per_mtok", 0)
    output = usage["output_tokens"] / 1000000 * prices.get("output_per_mtok", 0)
    return input_cost + output

def percentile(values, p):
    if len(values) == 0:
        return 0.0
    else:
        sorted_values = sorted(values)
        return (sorted_values[round(p / 100 * (len(sorted_values) - 1))])


