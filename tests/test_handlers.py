"""Spec for handlers.py — the code that RUNS the tools the model asks for.

The model never runs anything. It sends {"name": ..., "input": {...}};
your code runs the matching handler and sends back a text result.

handlers.py must provide (all return a str — that string goes back to the model):

    load_restaurant(path) -> dict
        Read data/restaurant.json. Must be ONE object (dict), not a list.

    submit_request(args, restaurant, store) -> str
        Validate args. If anything is wrong: return a message starting with
        "ERROR" that names every bad field, and store NOTHING.
        If valid: append a copy of args plus "type": "booking" and
        "status": "pending" to `store` (a list), and return a message that
        contains the word "pending".

    submit_cancellation(args, store) -> str
        Same idea. name + date required, time optional (but HH:MM if given).
        Valid -> append args plus "type": "cancellation", "status": "pending".

    answer_faq(args, restaurant) -> str
        restaurant["facts"] is a dict  topic -> sentence. Look up args["topic"]
        (trimmed, lowercased) and return that sentence.
        Unknown or empty topic -> a message containing "no information" AND the
        restaurant's phone number, so the model can suggest calling.

    with_faq_topics(tools, restaurant) -> list
        A copy of the tool list where answer_faq's topic gets
        "enum": the fact keys. Never changes the list it was given.

    run_tool(name, args, restaurant, store) -> str
        Call the right handler by tool name. Unknown name -> "ERROR ...".

The tests call functions as `handlers.name(...)`, so a function you haven't
written yet only fails its own tests.

Run:  pytest -v tests/test_handlers.py
"""
import copy
from pathlib import Path

import handlers

REAL_FILE = Path(__file__).parent.parent / "data" / "restaurant.json"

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
    "zones": ["inside", "no smoking", "smoking"],
    "max_party_size": 16,
    "facts": {
        "parking": "There is a paid underground parking lot.",
        "dogs": "We are dog-friendly.",
        "kosher": "We are not Kosher",
    },
}


def good_booking():
    return copy.deepcopy({
        "name": "דנה", "date": "2026-11-05", "time": "20:00",
        "party_size": 2, "zone": "inside",
    })


# ---------- load_restaurant ----------

def test_real_restaurant_file_is_one_object_with_the_needed_keys():
    r = handlers.load_restaurant(REAL_FILE)
    assert isinstance(r, dict)
    for key in ["phone", "zones", "max_party_size", "facts"]:
        assert key in r


# ---------- submit_request: valid ----------

def test_valid_booking_is_stored_as_pending():
    store = []
    result = handlers.submit_request(good_booking(), RESTAURANT, store)
    assert "pending" in result.lower()
    assert len(store) == 1
    assert store[0]["status"] == "pending"
    assert store[0]["type"] == "booking"
    assert store[0]["name"] == "דנה"


def test_notes_are_optional_and_kept():
    store = []
    args = good_booking()
    args["notes"] = "high chair"
    handlers.submit_request(args, RESTAURANT, store)
    assert store[0]["notes"] == "high chair"


def test_store_does_not_share_the_args_dict():
    store = []
    args = good_booking()
    handlers.submit_request(args, RESTAURANT, store)
    args["name"] = "changed later"
    assert store[0]["name"] == "דנה"


# ---------- submit_request: invalid -> ERROR, nothing stored ----------

def check_rejected(args, field):
    store = []
    result = handlers.submit_request(args, RESTAURANT, store)
    assert result.startswith("ERROR")
    assert field in result
    assert store == []


def test_missing_name_is_rejected():
    args = good_booking(); del args["name"]
    check_rejected(args, "name")


def test_unknown_zone_is_rejected():
    args = good_booking(); args["zone"] = "outside"
    check_rejected(args, "zone")


def test_bad_date_format_is_rejected():
    args = good_booking(); args["date"] = "tomorrow"
    check_rejected(args, "date")


def test_bad_time_format_is_rejected():
    args = good_booking(); args["time"] = "8pm"
    check_rejected(args, "time")


def test_party_over_max_is_rejected():
    args = good_booking(); args["party_size"] = 17
    check_rejected(args, "party_size")


def test_party_size_must_be_an_int():
    args = good_booking(); args["party_size"] = "two"
    check_rejected(args, "party_size")


def test_all_bad_fields_are_reported_at_once():
    args = good_booking(); args["zone"] = "bar"; args["time"] = "late"
    result = handlers.submit_request(args, RESTAURANT, [])
    assert "zone" in result and "time" in result


# ---------- submit_cancellation ----------

def test_valid_cancellation_without_time_is_stored():
    store = []
    result = handlers.submit_cancellation({"name": "דנה", "date": "2026-11-05"}, store)
    assert "pending" in result.lower()
    assert store[0]["type"] == "cancellation"
    assert store[0]["status"] == "pending"


def test_cancellation_needs_a_date():
    store = []
    result = handlers.submit_cancellation({"name": "דנה"}, store)
    assert result.startswith("ERROR") and "date" in result
    assert store == []


def test_cancellation_time_if_given_must_be_HH_MM():
    store = []
    result = handlers.submit_cancellation({"name": "דנה", "date": "2026-11-05", "time": "evening"}, store)
    assert result.startswith("ERROR") and "time" in result
    assert store == []


# ---------- answer_faq ----------

def test_faq_returns_the_matching_fact():
    result = handlers.answer_faq({"topic": "parking"}, RESTAURANT)
    assert "underground parking" in result


def test_faq_match_is_case_insensitive():
    result = handlers.answer_faq({"topic": "KOSHER"}, RESTAURANT)
    assert "not Kosher" in result


def test_faq_does_not_return_unrelated_facts():
    result = handlers.answer_faq({"topic": "parking"}, RESTAURANT)
    assert "dog" not in result


def test_faq_no_match_says_so_and_gives_the_phone():
    result = handlers.answer_faq({"topic": "pool"}, RESTAURANT)
    assert "no information" in result.lower()
    assert "03-000-0000" in result


# ---------- run_tool ----------

def test_run_tool_routes_to_submit_request():
    store = []
    handlers.run_tool("submit_request", good_booking(), RESTAURANT, store)
    assert store[0]["type"] == "booking"


def test_run_tool_routes_to_answer_faq():
    result = handlers.run_tool("answer_faq", {"topic": "dogs"}, RESTAURANT, [])
    assert "dog-friendly" in result


def test_run_tool_unknown_name_is_an_error_not_a_crash():
    result = handlers.run_tool("delete_everything", {}, RESTAURANT, [])
    assert result.startswith("ERROR")


# ---------- answer_faq: facts by topic (Nov 12) ----------
# facts is now a dict  topic -> sentence. answer_faq looks the topic up directly
# (lowercased, spaces trimmed) instead of searching for a substring, and the
# model picks the topic from an enum built from those same keys.

def test_faq_is_a_direct_lookup_by_topic():
    r = {**RESTAURANT, "facts": {"address": "We are located at Nahalat Itzhak 18, Tel Aviv."}}
    assert handlers.answer_faq({"topic": "address"}, r) == "We are located at Nahalat Itzhak 18, Tel Aviv."


def test_faq_topic_is_trimmed_and_lowercased():
    assert "underground parking" in handlers.answer_faq({"topic": "  Parking "}, RESTAURANT)


def test_faq_no_longer_matches_part_of_a_word():
    result = handlers.answer_faq({"topic": "park"}, RESTAURANT)
    assert "no information" in result.lower()


def test_faq_empty_topic_is_no_information():
    result = handlers.answer_faq({"topic": ""}, RESTAURANT)
    assert "no information" in result.lower()
    assert "underground parking" not in result


def test_faq_missing_topic_key_does_not_crash():
    assert "no information" in handlers.answer_faq({}, RESTAURANT).lower()


def test_real_restaurant_facts_are_topic_to_sentence():
    facts = handlers.load_restaurant(REAL_FILE)["facts"]
    assert isinstance(facts, dict)
    assert all(isinstance(k, str) and isinstance(v, str) for k, v in facts.items())
    for topic in ["address", "name", "parking", "kosher"]:
        assert topic in facts


# ---------- with_faq_topics(tools, restaurant) -> list ----------
# Returns a copy of the tool definitions where answer_faq's "topic" property has
# "enum" = the restaurant's fact keys, so the data stays the single source of truth.

FAQ_TOOL = {"name": "answer_faq", "description": "x",
            "input_schema": {"type": "object",
                             "properties": {"topic": {"type": "string", "description": "y"}},
                             "required": ["topic"]}}
OTHER_TOOL = {"name": "submit_request", "description": "z",
              "input_schema": {"type": "object", "properties": {}, "required": []}}


def test_with_faq_topics_sets_the_enum_from_the_fact_keys():
    tools = handlers.with_faq_topics([OTHER_TOOL, FAQ_TOOL], RESTAURANT)
    faq = [t for t in tools if t["name"] == "answer_faq"][0]
    assert sorted(faq["input_schema"]["properties"]["topic"]["enum"]) == ["dogs", "kosher", "parking"]


def test_with_faq_topics_does_not_change_the_original_tools():
    original = copy.deepcopy(FAQ_TOOL)
    handlers.with_faq_topics([FAQ_TOOL], RESTAURANT)
    assert FAQ_TOOL == original


def test_with_faq_topics_leaves_other_tools_alone():
    tools = handlers.with_faq_topics([OTHER_TOOL, FAQ_TOOL], RESTAURANT)
    assert [t for t in tools if t["name"] == "submit_request"][0] == OTHER_TOOL


# ---------- step 4: guardrails in code — opening hours, the 10:30–16:00 window, past dates ----------
#
# restaurant.json gets two STRUCTURED keys that code can read (keep the text ones for the prompt):
#   "opening_hours":    {"sunday": {"open": "09:00", "close": "23:00"}, ... "saturday": {...}}
#   "booking_blackout": {"days": ["sunday", ..., "thursday"], "after": "10:30", "before": "16:00"}
#
# submit_request(args, restaurant, store, now=None) adds, when date and time are well-formed:
#   - time must be >= that weekday's open and < its close              -> ERROR naming "time"
#   - on blackout days, a time strictly after "after" and strictly
#     before "before" is refused (10:30 and 16:00 themselves are fine)  -> ERROR naming "time"
#   - if now (a datetime) is given, date+time must be later than now    -> ERROR naming "date"
# run_tool(name, args, restaurant, store, now=None) passes now on to submit_request.
#
# Dates used below: 2026-11-07 Saturday, 2026-11-06 Friday, 2026-11-10 Tuesday.

from datetime import datetime

NOW = datetime(2026, 11, 4, 12, 0)   # Wednesday noon


def booking_at(date, time):
    args = good_booking()
    args["date"], args["time"] = date, time
    return args


def accepted(args, now=None):
    store = []
    result = handlers.submit_request(args, RESTAURANT, store, now=now)
    return len(store) == 1 and not result.startswith("ERROR")


def test_real_restaurant_file_has_structured_hours_and_blackout():
    r = handlers.load_restaurant(REAL_FILE)
    days = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"]
    assert all(d in r["opening_hours"] for d in days)
    assert set(r["booking_blackout"]) >= {"days", "after", "before"}


def test_saturday_before_opening_is_rejected():
    check_rejected(booking_at("2026-11-07", "10:00"), "time")


def test_saturday_at_opening_is_accepted():
    assert accepted(booking_at("2026-11-07", "11:00"))


def test_after_closing_is_rejected():
    check_rejected(booking_at("2026-11-06", "23:30"), "time")


def test_inside_the_weekday_window_is_rejected():
    check_rejected(booking_at("2026-11-10", "10:45"), "time")
    check_rejected(booking_at("2026-11-10", "15:59"), "time")


def test_window_edges_are_allowed():
    assert accepted(booking_at("2026-11-10", "10:30"))
    assert accepted(booking_at("2026-11-10", "16:00"))


def test_friday_midday_is_allowed():
    assert accepted(booking_at("2026-11-06", "13:00"))


def test_past_date_is_rejected_when_now_is_given():
    store = []
    result = handlers.submit_request(booking_at("2026-11-03", "20:00"), RESTAURANT, store, now=NOW)
    assert result.startswith("ERROR") and "date" in result
    assert store == []


def test_earlier_today_is_rejected():
    store = []
    handlers.submit_request(booking_at("2026-11-04", "09:30"), RESTAURANT, store, now=NOW)
    assert store == []


def test_later_today_is_accepted():
    assert accepted(booking_at("2026-11-04", "20:00"), now=NOW)


def test_run_tool_passes_now_to_submit_request():
    store = []
    result = handlers.run_tool("submit_request", booking_at("2026-11-03", "20:00"),
                               RESTAURANT, store, now=NOW)
    assert result.startswith("ERROR")
    assert store == []


# ---------- request ids ----------
# Every booking submit_request stores gets an "id": a whole number, 1 for the
# first entry in the store, and never the same as any other entry's id
# (cancellations live in the same store, so they count too).
# The success message tells the model the id as "#<id>" (e.g. "#1"), so it can
# point at that request later (update_request).
# A rejected request stores nothing, so it must not use up an id.

def test_first_booking_gets_id_1():
    store = []
    result = handlers.submit_request(good_booking(), RESTAURANT, store)
    assert store[0]["id"] == 1
    assert "#1" in result


def test_second_booking_gets_id_2():
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store)
    result = handlers.submit_request(good_booking(), RESTAURANT, store)
    assert store[1]["id"] == 2
    assert "#2" in result


def test_id_does_not_clash_with_a_cancellation_in_the_store():
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store)
    handlers.submit_cancellation({"name": "דנה", "date": "2026-11-05"}, store)
    handlers.submit_request(good_booking(), RESTAURANT, store)
    ids = [entry.get("id") for entry in store]
    assert store[-1]["id"] not in ids[:-1]


def test_rejected_request_does_not_use_up_an_id():
    store = []
    bad = good_booking()
    bad["party_size"] = 99
    handlers.submit_request(bad, RESTAURANT, store)
    handlers.submit_request(good_booking(), RESTAURANT, store)
    assert store[0]["id"] == 1


# ---------- update_request ----------
# update_request(args, restaurant, store, now=None) -> str
#   args = {"request_id": N, <only the fields that change>}
#   - Finds the BOOKING in store whose "id" is N. Missing request_id, no such
#     id, or the id belongs to a cancellation -> "ERROR ...", store untouched.
#   - The request after the change (old fields + new fields) must pass the
#     SAME checks as submit_request (format, zone, party size, opening hours,
#     blackout window, past). Any problem -> "ERROR ...", the stored request
#     stays exactly as it was.
#   - Valid -> change that entry IN PLACE: same position, same id, still
#     "pending", plus "updated": True so the manager sees it changed.
#     Nothing new is appended. Return a message containing "#<id>" and "updated".
#   - "request_id" itself is not a booking field: don't store it on the entry.
# run_tool("update_request", ...) routes here and passes now on.

def store_with_one_booking():
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store)   # becomes #1
    return store


def test_update_changes_the_request_in_place():
    store = store_with_one_booking()
    result = handlers.update_request({"request_id": 1, "party_size": 8}, RESTAURANT, store)
    assert len(store) == 1
    assert store[0]["party_size"] == 8
    assert store[0]["name"] == "דנה"          # untouched fields stay
    assert store[0]["id"] == 1
    assert store[0]["status"] == "pending"
    assert store[0]["updated"] is True
    assert "#1" in result and "updated" in result.lower()


def test_update_does_not_store_request_id_as_a_field():
    store = store_with_one_booking()
    handlers.update_request({"request_id": 1, "zone": "smoking"}, RESTAURANT, store)
    assert "request_id" not in store[0]
    assert store[0]["zone"] == "smoking"


def test_update_finds_the_right_request_among_several():
    store = store_with_one_booking()
    second = good_booking()
    second["name"] = "רון"
    handlers.submit_request(second, RESTAURANT, store)            # #2
    handlers.update_request({"request_id": 2, "time": "21:00"}, RESTAURANT, store)
    assert store[0]["time"] == "20:00"
    assert store[1]["time"] == "21:00"


def test_update_missing_request_id_is_an_error():
    store = store_with_one_booking()
    before = copy.deepcopy(store)
    result = handlers.update_request({"party_size": 8}, RESTAURANT, store)
    assert result.startswith("ERROR")
    assert store == before


def test_update_unknown_id_is_an_error():
    store = store_with_one_booking()
    before = copy.deepcopy(store)
    result = handlers.update_request({"request_id": 7, "party_size": 8}, RESTAURANT, store)
    assert result.startswith("ERROR")
    assert store == before


def test_cannot_update_a_cancellation():
    store = store_with_one_booking()
    handlers.submit_cancellation({"name": "דנה", "date": "2026-11-05"}, store)
    store[1]["id"] = 2   # whatever id a cancellation has, it's not a booking
    before = copy.deepcopy(store)
    result = handlers.update_request({"request_id": 2, "party_size": 8}, RESTAURANT, store)
    assert result.startswith("ERROR")
    assert store == before


def test_update_over_max_party_is_rejected_and_old_request_kept():
    store = store_with_one_booking()
    before = copy.deepcopy(store)
    result = handlers.update_request({"request_id": 1, "party_size": 17}, RESTAURANT, store)
    assert result.startswith("ERROR")
    assert store == before


def test_update_into_blackout_window_is_rejected():
    store = store_with_one_booking()          # 2026-11-05 is a Thursday
    before = copy.deepcopy(store)
    result = handlers.update_request({"request_id": 1, "time": "13:00"}, RESTAURANT, store)
    assert result.startswith("ERROR")
    assert store == before


def test_update_bad_zone_is_rejected():
    store = store_with_one_booking()
    before = copy.deepcopy(store)
    result = handlers.update_request({"request_id": 1, "zone": "bar"}, RESTAURANT, store)
    assert result.startswith("ERROR")
    assert store == before


def test_update_into_the_past_is_rejected():
    store = store_with_one_booking()
    before = copy.deepcopy(store)
    result = handlers.update_request({"request_id": 1, "date": "2026-11-03"},
                                     RESTAURANT, store, now=NOW)
    assert result.startswith("ERROR")
    assert store == before


def test_run_tool_routes_to_update_request_with_now():
    store = store_with_one_booking()
    result = handlers.run_tool("update_request", {"request_id": 1, "date": "2026-11-03"},
                               RESTAURANT, store, now=NOW)
    assert result.startswith("ERROR")          # proves now reached the guardrail
    ok = handlers.run_tool("update_request", {"request_id": 1, "party_size": 4},
                           RESTAURANT, store, now=NOW)
    assert not ok.startswith("ERROR")
    assert store[0]["party_size"] == 4


# ---------- step 5.2: conversation_id ----------
# submit_request(args, restaurant, store, now=None, conversation_id=None)
# submit_cancellation(args, store, conversation_id=None)
#   When conversation_id is given, save it on the stored entry under
#   "conversation_id". CODE sets it, after copying args — so even if the model
#   puts a "conversation_id" in args, the real one wins.
#   When it's not given, the entry has no conversation_id (or None).
# run_tool(name, args, restaurant, store, now=None, conversation_id=None)
#   passes conversation_id on to submit_request and submit_cancellation.
# update_request keeps the entry's conversation_id as it was.

def test_booking_remembers_its_conversation():
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store, conversation_id="c1")
    assert store[0]["conversation_id"] == "c1"


def test_booking_without_conversation_id_still_works():
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store)
    assert store[0].get("conversation_id") is None


def test_model_cannot_choose_the_conversation_id():
    store = []
    args = good_booking()
    args["conversation_id"] = "someone-else"
    handlers.submit_request(args, RESTAURANT, store, conversation_id="c1")
    assert store[0]["conversation_id"] == "c1"


def test_cancellation_remembers_its_conversation():
    store = []
    handlers.submit_cancellation({"name": "דנה", "date": "2026-11-05"}, store,
                                 conversation_id="c1")
    assert store[0]["conversation_id"] == "c1"


def test_rejected_booking_stores_nothing_even_with_conversation_id():
    store = []
    bad = good_booking()
    bad["party_size"] = 99
    handlers.submit_request(bad, RESTAURANT, store, conversation_id="c1")
    assert store == []


def test_run_tool_passes_conversation_id_to_both_submits():
    store = []
    handlers.run_tool("submit_request", good_booking(), RESTAURANT, store,
                      conversation_id="c1")
    handlers.run_tool("submit_cancellation", {"name": "דנה", "date": "2026-11-05"},
                      RESTAURANT, store, conversation_id="c1")
    assert [e["conversation_id"] for e in store] == ["c1", "c1"]


def test_update_keeps_the_conversation_id():
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store, conversation_id="c1")
    handlers.update_request({"request_id": 1, "party_size": 4}, RESTAURANT, store)
    assert store[0]["conversation_id"] == "c1"


# ---------- step 5.3: answering a suggested time ----------
# accept_suggestion(args, store) -> str        (a MODEL tool)
#   args = {"request_id": N}. The booking must have status "suggested".
#   -> "time" becomes the suggested_time, "suggested_time" is removed,
#      status "confirmed" (the manager already offered it — option A).
#   Message contains "#<id>" and "confirmed".
#   Missing id / unknown id / not "suggested" -> "ERROR ...", store unchanged.
#   The model never sends the time — code takes it from the store.
#
# The guest says NO to the suggested time (option B): the model uses
# update_request with the time the guest wants instead. update_request on a
# "suggested" booking -> status back to "pending", "suggested_time" removed
# (the manager has to look at it again).
#
# run_tool routes "accept_suggestion".

def store_with_suggestion():
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store)       # #1, 20:00
    store[0]["status"] = "suggested"          # what manager.suggest_time leaves
    store[0]["suggested_time"] = "21:00"
    return store


def test_accept_suggestion_confirms_the_new_time():
    store = store_with_suggestion()
    result = handlers.accept_suggestion({"request_id": 1}, store)
    assert store[0]["time"] == "21:00"
    assert store[0]["status"] == "confirmed"
    assert "suggested_time" not in store[0]
    assert "#1" in result and "confirmed" in result.lower()


def test_accept_suggestion_ignores_a_time_sent_by_the_model():
    store = store_with_suggestion()
    handlers.accept_suggestion({"request_id": 1, "time": "22:30"}, store)
    assert store[0]["time"] == "21:00"


def test_accept_suggestion_on_a_pending_request_is_an_error():
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store)
    before = copy.deepcopy(store)
    assert handlers.accept_suggestion({"request_id": 1}, store).startswith("ERROR")
    assert store == before


def test_accept_suggestion_unknown_id_is_an_error():
    store = store_with_suggestion()
    before = copy.deepcopy(store)
    assert handlers.accept_suggestion({"request_id": 9}, store).startswith("ERROR")
    assert store == before


def test_accept_suggestion_missing_id_is_an_error():
    store = store_with_suggestion()
    before = copy.deepcopy(store)
    assert handlers.accept_suggestion({}, store).startswith("ERROR")
    assert store == before


def test_run_tool_routes_to_accept_suggestion():
    store = store_with_suggestion()
    handlers.run_tool("accept_suggestion", {"request_id": 1}, RESTAURANT, store)
    assert store[0]["status"] == "confirmed"


def test_guest_asks_for_another_time_instead_of_the_suggestion():
    store = store_with_suggestion()
    handlers.update_request({"request_id": 1, "time": "19:00"}, RESTAURANT, store)
    assert store[0]["time"] == "19:00"
    assert store[0]["status"] == "pending"
    assert "suggested_time" not in store[0]


def test_update_on_a_pending_request_stays_pending():
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store)
    handlers.update_request({"request_id": 1, "party_size": 4}, RESTAURANT, store)
    assert store[0]["status"] == "pending"


# ---------- opening hours as an FAQ fact ----------
# Guests ask "פתוחים עד 11?" and answer_faq had no "hours" topic, so the bot
# sent them to the phone. The hours already live in opening_hours: build the
# fact FROM them, never type a second copy.
#
# hours_sentence(opening_hours) -> str
#   One Hebrew sentence listing every day, Sunday first, with its Hebrew name
#   and "open–close", e.g.  "שעות פתיחה: ראשון 09:00–23:00, שני 09:00–23:00, ...,
#   שבת 11:00–23:00."
#   Day names: sunday ראשון, monday שני, tuesday שלישי, wednesday רביעי,
#   thursday חמישי, friday שישי, saturday שבת.
#   (One line per day is fine: the model rephrases it for the guest.)
#
# load_restaurant(path) adds facts["hours"] = hours_sentence(opening_hours),
#   so every caller (chat, eval, demo) gets it — and with_faq_topics then puts
#   "hours" in the topic enum by itself.

HEBREW_DAYS = ["ראשון", "שני", "שלישי", "רביעי", "חמישי", "שישי", "שבת"]


def test_hours_sentence_names_every_day_with_its_hours():
    s = handlers.hours_sentence(OPENING_HOURS)
    for day in HEBREW_DAYS:
        assert day in s
    assert "09:00" in s and "11:00" in s and "23:00" in s


def test_hours_sentence_starts_with_sunday_and_ends_with_saturday():
    s = handlers.hours_sentence(OPENING_HOURS)
    positions = [s.index(day) for day in ["ראשון", "שני", "חמישי", "שבת"]]
    assert positions == sorted(positions)


def test_hours_sentence_puts_each_day_next_to_its_own_hours():
    s = handlers.hours_sentence(OPENING_HOURS)
    assert "שבת 11:00" in s
    assert "שישי 09:00" in s


def test_hours_sentence_follows_the_data_not_a_typed_copy():
    hours = copy.deepcopy(OPENING_HOURS)
    hours["saturday"] = {"open": "12:30", "close": "22:00"}
    s = handlers.hours_sentence(hours)
    assert "12:30" in s and "22:00" in s


def test_real_restaurant_gets_an_hours_fact():
    r = handlers.load_restaurant(REAL_FILE)
    assert "hours" in r["facts"]
    assert "שבת" in r["facts"]["hours"]


def test_hours_fact_is_built_from_the_file(tmp_path):
    data = handlers.load_restaurant(REAL_FILE)
    data["facts"].pop("hours")
    data["opening_hours"]["saturday"] = {"open": "12:30", "close": "22:00"}
    path = tmp_path / "restaurant.json"
    import json
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert "12:30" in handlers.load_restaurant(path)["facts"]["hours"]


def test_answer_faq_can_answer_hours():
    r = handlers.load_restaurant(REAL_FILE)
    assert "23:00" in handlers.answer_faq({"topic": "hours"}, r)


def test_hours_is_in_the_topic_enum():
    r = handlers.load_restaurant(REAL_FILE)
    tools = [{"name": "answer_faq", "description": "x",
              "input_schema": {"type": "object", "properties": {"topic": {"type": "string"}},
                               "required": ["topic"]}}]
    topics = handlers.with_faq_topics(tools, r)[0]["input_schema"]["properties"]["topic"]["enum"]
    assert "hours" in topics


# ---------- changing a booking the manager already confirmed ----------
# Bug from the demo (Nov 30): the guest changed a confirmed booking (5 -> 7
# guests) and it stayed "confirmed" — the manager never saw the change, and the
# manager panel had no buttons for it. A change to a confirmed booking must go
# back to "pending" so the manager approves it again.

def test_update_on_a_confirmed_booking_goes_back_to_pending():
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store)
    store[0]["status"] = "confirmed"          # what manager.confirm leaves
    handlers.update_request({"request_id": 1, "party_size": 7}, RESTAURANT, store)
    assert store[0]["party_size"] == 7
    assert store[0]["status"] == "pending"
    assert store[0]["updated"] is True


def test_rejected_change_to_a_confirmed_booking_keeps_it_confirmed():
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store)
    store[0]["status"] = "confirmed"
    before = copy.deepcopy(store)
    result = handlers.update_request({"request_id": 1, "party_size": 17}, RESTAURANT, store)
    assert result.startswith("ERROR")
    assert store == before                    # a bad change must not un-confirm it
