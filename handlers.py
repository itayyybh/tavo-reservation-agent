import json
import re
from datetime import datetime, timezone
import copy
from zoneinfo import ZoneInfo

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
TIME_PATTERN = r"^\d{2}:\d{2}$"
DAY_TRANSLATIOS = {
    "sunday": "ראשון",
    "monday": "שני",
    "tuesday": "שלישי",
    "wednesday": "רביעי",
    "thursday": "חמישי",
    "friday": "שישי",
    "saturday": "שבת",
}



def date_valid(date):
    if re.fullmatch(DATE_PATTERN, date):
        try:
            datetime.strptime(date, "%Y-%m-%d")
            return True
        except ValueError:
            return False
    return False

def time_valid(time):
    if re.fullmatch(TIME_PATTERN, time):
        try:
            datetime.strptime(time, "%H:%M")
            return True
        except ValueError: 
            return False
    return False



def hours_sentence(opening_hours):
    result = []
    for day in [
        "sunday",
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
    ]:
        result.append(
            f"{DAY_TRANSLATIOS[day]} {opening_hours[day]["open"]} - {opening_hours[day]["close"]}"
        )
    return "שעות פתיחה: " + ", ".join(result) + "."


def load_restaurant(path):
    with open(path, "r", encoding="utf-8") as f:
        restaurant = json.load(f)
    restaurant["facts"]["hours"] = hours_sentence(restaurant["opening_hours"])
    return restaurant


def answer_faq(args, restaurant):
    topic = args.get("topic", "").strip().lower()
    facts = restaurant["facts"]
    found = facts.get(topic, "")

    if found:
        return found
    else:
        return f"No information found. Suggest calling {restaurant["phone"]}."


def with_faq_topics(tools, restaurant):
    tools_copy = copy.deepcopy(tools)
    for tool in tools_copy:
        if tool["name"] == "answer_faq":
            tool["input_schema"]["properties"]["topic"]["enum"] = sorted(
                restaurant["facts"]
            )
    return tools_copy


def validate_booking(args, restaurant, now=None):
    errors = []
    required_fields = {"name", "date", "time", "party_size", "zone"}
    party_size = args.get("party_size")
    date_ok = date_valid(args.get("date", ""))
    time_ok = time_valid(args.get("time", ""))

    for field in required_fields:
        if field not in args:
            errors.append(f"{field} is missing")
    if not date_ok:
        errors.append("date is not a real date in YYYY-MM-DD")
    if not time_ok:
        errors.append("time is not valid")

    if time_ok and date_ok:
        weekday = datetime.strptime(args["date"], "%Y-%m-%d").strftime("%A").lower()

        hours = restaurant["opening_hours"][weekday]
        booking_blackout = restaurant["booking_blackout"]
        request_time = args["time"]

        if request_time < hours["open"] or request_time >= hours["close"]:
            errors.append(
                f"time: {request_time!r} is outside opening hours on {weekday} ({hours["open"]}–{hours["close"]})"
            )

        if (
            weekday in booking_blackout["days"]
            and booking_blackout["after"] < request_time < booking_blackout["before"]
        ):
            errors.append(
                f"time: no reservations between {booking_blackout["after"]} and {booking_blackout["before"]} on {weekday} — suggest {booking_blackout["after"]} or {booking_blackout["before"]}"
            )

        if now is not None:
            moment = datetime.strptime(
                f"{args["date"]} {request_time}", "%Y-%m-%d %H:%M"
            )
            if moment <= now:
                errors.append(
                    f"date: {args["date"]} {request_time} is in the past (now is {now:%Y-%m-%d %H:%M})"
                )

    if args.get("zone") not in restaurant["zones"]:
        errors.append(f"{args.get("zone")} is not a valid zone")

    if not isinstance(party_size, int) or not (
        1 <= party_size <= restaurant["max_party_size"]
    ):
        errors.append(
            f"party_size must be a number and in range 1 to {restaurant["max_party_size"]}"
        )

    return errors


def submit_request(args, restaurant, store, now=None, conversation_id=None):
    errors = validate_booking(args, restaurant, now=now)

    if errors:
        return f"ERROR: {'; '.join(errors)}"
    else:
        args_copy = args.copy()
        args_copy["type"] = "booking"
        args_copy["status"] = "pending"
        args_copy["id"] = len(store) + 1
        args_copy["conversation_id"] = conversation_id
        store.append(args_copy)
        return f"Request #{args_copy["id"]} sent to the manager status: pending,  tell the guest you'll update them once it's confirmed"


def update_request(args, restaurant, store, now=None, conversation_id=None):
    allowList = ["name", "date", "time", "party_size", "zone", "notes"]
    req_id = args.get("request_id", "")
    if not req_id:
        return "ERROR: no id found on the request"

    for entry in store:
        if entry["conversation_id"] == conversation_id or conversation_id is None:
            if entry["type"] == "booking" and req_id == entry["id"]:
                booking_copy = entry.copy()
                for field in args:
                    if field in allowList:
                        booking_copy[field] = args[field]
                errors = validate_booking(booking_copy, restaurant, now=now)
                if errors:
                    return f"ERROR: {'; '.join(errors)}"
                else:
                    entry.update(booking_copy)
                    if entry["status"] == "suggested" or entry["status"] == "confirmed":
                        entry["status"] = "pending"
                        entry.pop("suggested_time", None)
                    entry["updated"] = True
                    return f"request #{entry["id"]} updated, status: pending, tell the guest the change was sent to the manager and tell the guest they will be updated once it's confirmed"

    return "ERROR: entry not found"


def submit_cancellation(args, store, conversation_id=None):
    errors = []
    required_fields = {"name", "date"}
    for field in required_fields:
        if field not in args:
            errors.append(f"{field} is missing")

    if not date_valid(args.get("date", "")):
        errors.append("date is not a valid date in YYYY-MM-DD pattern")

    if "time" in args:
        if not time_valid(args.get("time", "")):
            errors.append("time is not valid")

    if errors:
        return f"ERROR: {"; ".join(errors)}"
    else:
        valid = args.copy()
        valid["type"] = "cancellation"
        valid["status"] = "pending"
        valid["id"] = len(store) + 1
        valid["conversation_id"] = conversation_id
        store.append(valid)
        return f"Cancellation request #{valid["id"]}  sent to the manager, status: pending, tell the guest you'll update them once the request is confirmed"


def accept_suggestion(args, store, conversation_id=None):
    if not args.get("request_id"):
        return "ERROR: no id"
    for entry in store:
        if entry["conversation_id"] == conversation_id or conversation_id is None:
            if entry.get("id", "") == args["request_id"]:
                if entry["status"] == "suggested":
                    entry["time"] = entry["suggested_time"]
                    entry.pop("suggested_time")
                    entry["status"] = "confirmed"
                    return f"request #{entry["id"]} confirmed"
                return f"ERROR: status is {entry["status"]}, not suggested"
    return "ERROR: request not found"

def israel_now(utc_now=None):
    if utc_now is None:
        utc_now = datetime.now(timezone.utc)

    converted = utc_now.astimezone(ZoneInfo("Asia/Jerusalem"))
    return converted.replace(tzinfo=None)

def run_tool(name, args, restaurant, store, now=None, conversation_id=None):
    if name == "submit_request":
        return submit_request(
            args, restaurant, store, now=now, conversation_id=conversation_id
        )

    elif name == "submit_cancellation":
        return submit_cancellation(args, store, conversation_id=conversation_id)

    elif name == "answer_faq":
        return answer_faq(args, restaurant)

    elif name == "update_request":
        return update_request(args, restaurant, store, now=now, conversation_id=conversation_id)

    elif name == "accept_suggestion":
        return accept_suggestion(args, store, conversation_id=conversation_id)

    else:
        return f"ERROR: unknown tool {name!r}"
