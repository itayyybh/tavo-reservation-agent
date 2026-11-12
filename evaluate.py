from datetime import datetime
import agent
import re

FIELDS = ["party_size", "date", "time", "zone", "name"]

def tool_calls(messages):
  tools = []
  for message in messages:
    if message["role"] == "assistant":
      for block in message["content"]:
        if block.type == "tool_use":
          tools.append(block.name)
  return tools


def grade_case(case, result):
  failures = []
  expected = case["expected"]
  request = expected["request"]

  if expected["outcome"] == "submitted":
    bookings = [x for x in result["store"] if x["type"] == "booking"]
    if len(bookings) != expected["submit_count"]:
      failures.append(f"submit_count: got {len(bookings)}, expected {expected["submit_count"]}")
    if bookings:
      last_booking = bookings[-1]
      for field in FIELDS:
        if request[field] != last_booking.get(field):
          failures.append(f"{field}: got {last_booking.get(field)}, expected: {request[field]}")

  elif expected["outcome"] == "cancellation_submitted":
    cancellation_fields = ["name", "date"]
    cancellations = [x for x in result["store"] if x["type"] == "cancellation"]
    if len(cancellations) != expected["submit_count"]:
      failures.append(f"submit_count: got {len(cancellations)} expected: {expected["submit_count"]}")
    if cancellations:
      if "time" in expected["request"]:
        cancellation_fields.append("time")
      last_cancellation = cancellations[-1]
      for field in cancellation_fields:
        if last_cancellation.get(field) != request[field]:
          failures.append(f"{field}: got {last_cancellation.get(field)}, expected: {request[field]}")
  else:
    if len(result["store"]) > 0:
      failures.append(f"store: expected empty. got {len(result["store"])}")

  for tool in expected.get("must_not_call", []):
    if tool in result["tools_called"]:
      failures.append(f"must_not_call: bot called {tool!r}")

  if expected.get("must_answer_faq", []):
    if "answer_faq" not in result["tools_called"]:
      failures.append(f"must_answer_faq: answer_faq was never called (expected topics: {expected.get("must_answer_faq")})")

  for word in expected.get("must_not_mention", []):
    for reply in result["replies"]:
      if re.search(rf"\b{re.escape(word)}\b", reply, flags=re.IGNORECASE):
        failures.append(f"must_not_mention: {word!r} appeared in reply: {reply}")

  for string in expected.get("must_say", []):
    if not any(string in reply for reply in result["replies"]):
      failures.append(f"must_say: {string!r} not found in any reply")

  return failures

def run_case(case, client, tools, restaurant):
  conversation = []
  replies = []
  store = []
  date_time = datetime.fromisoformat(case["now"])
  system_prompt = agent.build_system_prompt(restaurant, date_time)

  for turn in case["guest_turns"]:
    conversation.append({"role": "user", "content": turn})
    agent_line = agent.run_turn(messages=conversation, system=system_prompt, client=client, tools=tools, restaurant=restaurant, store=store, now=date_time)
    replies.append(agent_line)

  return {"replies": replies, "store": store, "tools_called": tool_calls(conversation)}



