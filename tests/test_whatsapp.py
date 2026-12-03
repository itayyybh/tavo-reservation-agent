"""Spec for whatsapp.py — turning WhatsApp webhooks into bot turns (step 10).

Meta (or the BSP) POSTs a JSON "webhook" to our server for every event on the
number. Most events are NOT guest messages (delivery receipts, read receipts),
and Meta may send the SAME message twice if we answer slowly. These pure
functions decide what reaches the bot; the server plumbing (demo/web.py) calls
them.

whatsapp.py must provide:

    parse_incoming(payload) -> list[dict]
        payload = the webhook JSON (a dict). Shape:
          {"object": "whatsapp_business_account",
           "entry": [{"changes": [{"field": "messages",
                                    "value": {"contacts": [...],
                                              "messages": [...]      # guest messages
                                              # or "statuses": [...] # receipts
                                             }}]}]}
        Return one dict per TEXT message, in order:
            {"id": <message id>, "from": <sender phone>, "text": <body>}
        - "from" is the sender's number as Meta sends it (e.g. "972501234567").
        - Skip anything that is not a text message (images, voice, stickers…)
          and payloads with only "statuses".
        - A payload can hold several entries / changes / messages: return all.
        - Missing keys anywhere -> just fewer results, never a crash.

    build_reply(to, text) -> dict
        The JSON body for sending a text message through the Cloud API:
            {"messaging_product": "whatsapp", "to": to,
             "type": "text", "text": {"body": text}}

    first_time(message_id, seen) -> bool
        seen is a set of message ids already handled.
        New id -> add it to seen and return True.
        Already in seen -> return False (Meta retried: don't answer twice).

Run:  pytest -v tests/test_whatsapp.py
"""
import copy

import whatsapp


def text_message(id, sender, body):
    return {"from": sender, "id": id, "timestamp": "1764500000",
            "type": "text", "text": {"body": body}}


def webhook(*messages, statuses=None):
    value = {"messaging_product": "whatsapp",
             "metadata": {"display_phone_number": "972500000000", "phone_number_id": "123"},
             "contacts": [{"profile": {"name": "דנה"}, "wa_id": "972501234567"}]}
    if messages:
        value["messages"] = list(messages)
    if statuses:
        value["statuses"] = statuses
    return {"object": "whatsapp_business_account",
            "entry": [{"id": "WABA_ID", "changes": [{"field": "messages", "value": value}]}]}


# ---------- parse_incoming ----------

def test_one_text_message():
    payload = webhook(text_message("wamid.1", "972501234567", "שולחן ל-4 מחר ב-20:00"))
    assert whatsapp.parse_incoming(payload) == [
        {"id": "wamid.1", "from": "972501234567", "text": "שולחן ל-4 מחר ב-20:00"}]


def test_several_messages_keep_their_order():
    payload = webhook(text_message("wamid.1", "972501234567", "היי"),
                      text_message("wamid.2", "972501234567", "יש חניה?"))
    assert [m["id"] for m in whatsapp.parse_incoming(payload)] == ["wamid.1", "wamid.2"]


def test_status_receipts_are_not_messages():
    payload = webhook(statuses=[{"id": "wamid.9", "status": "read",
                                 "recipient_id": "972501234567"}])
    assert whatsapp.parse_incoming(payload) == []


def test_non_text_messages_are_skipped():
    image = {"from": "972501234567", "id": "wamid.3", "type": "image",
             "image": {"id": "MEDIA", "mime_type": "image/jpeg"}}
    payload = webhook(image, text_message("wamid.4", "972501234567", "תודה"))
    assert [m["id"] for m in whatsapp.parse_incoming(payload)] == ["wamid.4"]


def test_messages_from_several_entries_are_all_returned():
    a = webhook(text_message("wamid.1", "972501111111", "היי"))
    b = webhook(text_message("wamid.2", "972502222222", "שלום"))
    payload = {"object": "whatsapp_business_account", "entry": a["entry"] + b["entry"]}
    assert [m["from"] for m in whatsapp.parse_incoming(payload)] == ["972501111111", "972502222222"]


def test_empty_or_strange_payloads_do_not_crash():
    assert whatsapp.parse_incoming({}) == []
    assert whatsapp.parse_incoming({"entry": []}) == []
    assert whatsapp.parse_incoming({"entry": [{"changes": [{"value": {}}]}]}) == []


def test_parse_does_not_change_the_payload():
    payload = webhook(text_message("wamid.1", "972501234567", "היי"))
    before = copy.deepcopy(payload)
    whatsapp.parse_incoming(payload)
    assert payload == before


# ---------- build_reply ----------

def test_build_reply():
    assert whatsapp.build_reply("972501234567", "הבקשה נשלחה למנהל") == {
        "messaging_product": "whatsapp", "to": "972501234567",
        "type": "text", "text": {"body": "הבקשה נשלחה למנהל"}}


# ---------- first_time (Meta retries the same webhook) ----------

def test_first_time_then_duplicate():
    seen = set()
    assert whatsapp.first_time("wamid.1", seen) is True
    assert whatsapp.first_time("wamid.1", seen) is False
    assert seen == {"wamid.1"}


def test_different_ids_are_both_new():
    seen = set()
    assert whatsapp.first_time("wamid.1", seen) is True
    assert whatsapp.first_time("wamid.2", seen) is True
