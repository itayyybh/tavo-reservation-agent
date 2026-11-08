import json
import re

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
TIME_PATTERN = r"^\d{2}:\d{2}$"


def load_restaurant(path): 
  with open(path, "r", encoding="utf-8") as f:
    return json.load(f)

def answer_faq(args, restaurant):
  topic = args.get("topic", "").lower().replace("-", " ")
  facts = restaurant["facts"]
  found = [w for w in facts if topic in w.lower().replace("-", " ")]

  if found:
    return "\n".join(found)
  else:
    return f"No information found. Suggest calling {restaurant["phone"]}."

def submit_request(args, restaurant, store):
  errors = []
  required_fields = {"name", "date", "time", "party_size", "zone"}
  party_size = args.get("party_size")

  for field in required_fields:
    if field not in args:
      errors.append(f"{field} is missing")
  if not re.fullmatch(DATE_PATTERN, args.get("date", "")):
    errors.append("date is not in the right pattern - YYYY-MM-DD")
  if not re.fullmatch(TIME_PATTERN, args.get("time", "")):
    errors.append("time is not in the right pattern - HH:MM")

  if args.get("zone") not in restaurant["zones"]:
    errors.append(f"{args.get("zone")} is not a valid zone")

  if not isinstance(party_size, int) or not (1 <= party_size <= restaurant["max_party_size"]):
    errors.append(f"party_size must be a number and in range 1 to {restaurant["max_party_size"]}")
    
  if errors:
    return f"ERROR: {'; '.join(errors)}"
  else:
    args_copy = args.copy()
    args_copy["type"] = "booking"
    args_copy["status"] = "pending"
    store.append(args_copy)
    return "Request sent to the manager status: pending,  tell the guest you'll update them once it's confirmed"

def submit_cancellation(args, store):
  errors = []
  required_fields = {"name", "date"}
  for field in required_fields:
    if field not in args:
      errors.append(f"{field} is missing")

  if not re.fullmatch(DATE_PATTERN, args.get("date", "")):
    errors.append("date is not in the right pattern - YYYY-MM-DD")

  if "time" in args:
    if not re.fullmatch(TIME_PATTERN, args.get("time", "")):
      errors.append("time is not in the right pattern - HH:MM")

  if errors:
    return f"ERROR: {"; ".join(errors)}"
  else:
    valid = args.copy()
    valid["type"] = "cancellation"
    valid["status"] = "pending"
    store.append(valid)
    return "Cancellation request sent to the manager, status: pending, tell the guest you'll update them once the request is confirmed"

def run_tool(name, args, restaurant, store):
  if name == "submit_request":
    return submit_request(args, restaurant, store)

  elif name == "submit_cancellation":
    return submit_cancellation(args, store)

  elif name == "answer_faq":
    return answer_faq(args, restaurant)

  else:
    return f"ERROR: unknown tool {name!r}"
