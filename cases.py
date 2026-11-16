import json
import re

REQUIRED_TOP_LEVEL = {
    "id",
    "category",
    "reply_language",
    "now",
    "guest_turns",
    "expected",
}

REQUIRED_EXPECTED = {"outcome", "must_answer_faq", "missing_info"}

ALLOWED_OUTCOMES = {
    "submitted",
    "asked_for_info",
    "answered_faq",
    "refused",
    "redirect_to_phone",
    "cancellation_submitted",
}

MANAGER_ACTIONS = {
    "confirm",
    "decline",
    "suggest"
}

STATUSES = {
    "pending", 
    "confirmed",
    "declined",
    "suggested"
}

ZONES = {"inside", "no smoking", "smoking"}

ALLOWED_REPLY_LANGUAGES = {"he", "en"}

REQUIRED_REQUEST_ITEMS = {"date", "time", "party_size", "zone", "name"}


def load_cases(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def validate_case(case):
    errors = []
    expected = case.get("expected", {})
    missing_info = expected.get("missing_info", {})
    outcome = expected.get("outcome")
    now = case.get("now", "")
    now_pattern = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$"
    date_pattern = r"^\d{4}-\d{2}-\d{2}$"
    time_pattern = r"^\d{2}:\d{2}$"

    guest_turns = case.get("guest_turns", {})

    if not isinstance(guest_turns, list) or len(guest_turns) == 0:
        errors.append("guest_turns must be a non empty list")

    if guest_turns and not isinstance(guest_turns[0], str):
        errors.append("first turn is not a valid message")
    else:
      for turn in guest_turns:
          if isinstance(turn, dict):
              if turn.get("manager", "") in MANAGER_ACTIONS:
                  if turn["manager"] == "suggest":
                      if not re.fullmatch(time_pattern, turn.get("time", "")):
                          errors.append(f"time is not in the right pattern")
              else:
                errors.append("manager is not in this turn")
          elif isinstance (turn, str):
              pass
          else:
              errors.append("manager turn isnt a dict or a string")



    if not isinstance(missing_info, list):
        errors.append("missing_info must be a list")

    if not re.fullmatch(now_pattern, now):
        errors.append("now is not in the correct format")

    if case.get("reply_language") not in ALLOWED_REPLY_LANGUAGES:
        errors.append(f"reply_language {case.get("reply_language")!r}: is not he/en")

    for top_level in REQUIRED_TOP_LEVEL:
        if top_level not in case:
            errors.append(f"{top_level}: missing")

    for req_expected in REQUIRED_EXPECTED:
        if req_expected not in expected:
            errors.append(f"{req_expected}: missing")

    if outcome not in ALLOWED_OUTCOMES:
        errors.append(f"outcome: '{outcome}' is not an allowed outcome")

    if expected.get("status") and expected.get("status") not in STATUSES:
        errors.append("not a valid status")
    
    request = expected.get("request")

    if outcome == "submitted":
        if expected.get("submit_count") != 1:
            errors.append("submit_count must be exactly 1")
        if not isinstance(request, dict):
            errors.append("request: missing")
        else:
            zone = request.get("zone")
            if zone not in ZONES:
                errors.append(f"zone: {zone!r} is not a real zone")
            for item in REQUIRED_REQUEST_ITEMS:
                if item not in request:
                    errors.append(f"{item}: is missing from the request field")
            if not re.fullmatch(date_pattern, request.get("date")):
                errors.append("date is not the right pattern (YYYY-MM-DD)")
            if not re.fullmatch(time_pattern, request.get("time", "")):
                errors.append("time is not the right pattern (HH:MM)")
            if isinstance(request.get("party_size"), int):
                if not (1 <= (request.get("party_size")) <= 16):
                    errors.append("party_size must be between 1 and 16")
                if not isinstance(request.get("party_size"), int):
                    errors.append("party_size must be an int")
            if request.get("now"):
                errors.append("now shouldnt be in request")
    elif outcome != "cancellation_submitted" and request is not None:

        errors.append(f"request: must be null when outcome is {outcome!r}")

    return errors


def validate_cases(cases):
    all_errors = []
    for case in cases:
        case_id = case.get("id")
        errors = validate_case(case)
        for error in errors:
            all_errors.append(f"{case_id}: {error}")

    seen = set()
    for case in cases:
        case_id = case.get("id")
        if case_id in seen:
            all_errors.append(f"{case_id}: duplicate id")
        else:
            seen.add(case_id)

    return all_errors
