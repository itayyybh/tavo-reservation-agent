"""Web demo for the Tavo reservation agent.

A thin layer over your own code: every guest message goes through agent.run_turn,
exactly like chat.py — this file only adds a browser UI (Hebrew displays properly)
and a "manager view" of what landed in the store.

Step 5: the manager view has confirm / decline / suggest-time buttons. A click
calls manager.py, then notify.event_message builds a [SYSTEM] message, which is
added to THAT guest's conversation (found by the entry's conversation_id), and
run_turn lets the model write the notification. The guest didn't send anything:
the manager's click is the event that wakes the conversation up.

Online (step 10): the manager and the guest can be on DIFFERENT devices. A
manager decision is put in the guest's inbox; the guest page polls /api/inbox
and shows it. Everything under /api needs the access code (env DEMO_CODE), and
two limits keep a public URL from burning the API key: guest messages per chat
(MAX_TURNS_PER_CHAT) and model turns per day (DAILY_TURN_LIMIT).

Run from the project root (with .venv active):
    pip install -r requirements.txt
    uvicorn demo.web:app --reload
Then open http://127.0.0.1:8000  (with DEMO_CODE set in .env, enter that code)

Hosting: start command  uvicorn demo.web:app --host 0.0.0.0 --port $PORT
env vars: ANTHROPIC_API_KEY, DATABASE_URL, DEMO_CODE (optional: DAILY_TURN_LIMIT, TRACE_DIR)
Storage: with DATABASE_URL set, requests and conversations are kept in Postgres (storage.py)
and survive restarts. Without it everything lives in memory and a warning is printed.
WhatsApp: WA_TOKEN, WA_PHONE_NUMBER_ID, WA_VERIFY_TOKEN (optional: WA_APP_SECRET, WA_API_VERSION)
Webhook URL for Meta: https://<your host>/webhook

Tracing: each bot turn is appended to traces/<conversation_id>.jsonl (see write_trace).
The 'הורדת לוג' button downloads the current conversation's trace.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import date
from datetime import datetime
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel

import agent
import handlers
import manager
import notify
import storage
import whatsapp

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

RESTAURANT = handlers.load_restaurant(ROOT / "data" / "restaurant.json")
TOOLS = handlers.with_faq_topics(
    json.loads((ROOT / "data" / "tools.json").read_text(encoding="utf-8")), RESTAURANT
)

# Requests and conversations: loaded from Postgres at startup when DATABASE_URL is set,
# saved after every change (see save()). Without it, memory only — lost on restart.
DATABASE_URL = os.environ.get("DATABASE_URL", "")
if DATABASE_URL:
    DB = storage.connect(DATABASE_URL)
    storage.init_db(DB)
    STORE = storage.load_requests(DB)          # shared by all chats — the manager's list
    SESSIONS = storage.load_all_messages(DB)   # session id -> that chat's message history
    print(f"storage: Postgres — loaded {len(STORE)} requests, {len(SESSIONS)} conversations")
else:
    DB = None
    STORE = []
    SESSIONS = {}
    print("storage: WARNING — DATABASE_URL is not set; requests and conversations "
          "live in memory only and are lost on every restart")
OUTBOX = {}     # session id -> notifications waiting for that guest's page
TURNS = {}      # session id -> guest messages sent in that chat

DEMO_CODE = os.environ.get("DEMO_CODE", "")          # empty = no code (local use)
DAILY_TURN_LIMIT = int(os.environ.get("DAILY_TURN_LIMIT", "300"))
MAX_TURNS_PER_CHAT = 30
MAX_TEXT = 500
_usage_today = {"day": date.today(), "turns": 0}

# Tracing: every bot turn is appended to traces/<conversation_id>.jsonl — the guest
# message (or [SYSTEM] event), every tool call with its arguments and result, the
# reply, and that conversation's entries in the store afterwards. Enough to copy a
# bad conversation into eval/conversations.json and replay it.
# Holds guest names/phones: traces/ is gitignored. On Render's free tier the disk is
# wiped on restart, so download a trace (GET /api/trace/<id>) soon after a bug.
TRACE_DIR = Path(os.environ.get("TRACE_DIR", ROOT / "traces"))

# WhatsApp Cloud API (step 10). All values come from .env / Render Environment.
#   WA_TOKEN            access token (Meta app → WhatsApp → API Setup)
#   WA_PHONE_NUMBER_ID  the number's ID — not the phone number itself
#   WA_VERIFY_TOKEN     any string you choose; the same one goes in Meta's webhook settings
#   WA_APP_SECRET       optional: App settings → Basic → App secret. When set, every
#                       webhook POST must carry Meta's signature, so nobody else can
#                       fake guest messages into the bot.
WA_TOKEN = os.environ.get("WA_TOKEN", "")
WA_PHONE_NUMBER_ID = os.environ.get("WA_PHONE_NUMBER_ID", "")
WA_VERIFY_TOKEN = os.environ.get("WA_VERIFY_TOKEN", "")
WA_APP_SECRET = os.environ.get("WA_APP_SECRET", "")
WA_API_VERSION = os.environ.get("WA_API_VERSION", "v23.0")
WA_SEEN = set()     # message ids already handled (whatsapp.first_time) — Meta retries
WA_CHATS = set()    # conversation ids that came from WhatsApp (the guest's phone number)

_client = None


def get_client():
    """Create the API client on first use, so the page loads even before a key is set."""
    global _client
    if _client is None:
        _client = anthropic.Anthropic()
    return _client


app = FastAPI()


@app.middleware("http")
async def require_code(request: Request, call_next):
    """Every /api call needs the access code; the page itself loads without it."""
    if DEMO_CODE and request.url.path.startswith("/api/"):
        given = request.headers.get("x-demo-code", "")
        if not secrets.compare_digest(given.encode(), DEMO_CODE.encode()):
            return JSONResponse({"error": "code"}, status_code=401)
    return await call_next(request)


def take_daily_turn():
    """Count one model turn for today. False once today's limit is used up."""
    if _usage_today["day"] != date.today():
        _usage_today.update(day=date.today(), turns=0)
    if _usage_today["turns"] >= DAILY_TURN_LIMIT:
        return False
    _usage_today["turns"] += 1
    return True


class GuestMessage(BaseModel):
    session_id: str
    text: str


class Session(BaseModel):
    session_id: str


class ManagerAction(BaseModel):
    action: str            # "confirm" | "decline" | "suggest"
    reason: str = ""       # decline only
    time: str = ""         # suggest only, HH:MM


@app.get("/")
def page():
    return FileResponse(Path(__file__).parent / "index.html")


def trace_path(conversation_id):
    """traces/<id>.jsonl. The id comes from the browser, so only safe characters
    reach the file name (no '../' tricks)."""
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", str(conversation_id))[:80] or "unknown"
    return TRACE_DIR / f"{safe}.jsonl"


def to_plain(block):
    """A message content block as plain JSON: SDK objects (text / tool_use) or our dicts (tool_result)."""
    if isinstance(block, dict):
        return block
    if hasattr(block, "model_dump"):
        return block.model_dump(exclude_none=True)
    return str(block)


def steps_of(new_messages):
    """What happened inside one run_turn, in order: tool calls, their results, the text."""
    steps = []
    for m in new_messages:
        content = m["content"]
        if isinstance(content, str):
            continue                       # the input message itself; logged separately
        for b in map(to_plain, content):
            kind = b.get("type") if isinstance(b, dict) else None
            if kind == "tool_use":
                steps.append({"tool_call": b.get("name"), "args": b.get("input")})
            elif kind == "tool_result":
                steps.append({"tool_result": b.get("content")})
            elif kind == "text":
                steps.append({"text": b.get("text")})
    return steps


def write_trace(conversation_id, text, new_messages, reply, started):
    """Append one record per bot turn. Never lets a logging problem break the chat."""
    try:
        record = {
            "time": started.isoformat(timespec="seconds"),
            "seconds": round((datetime.now() - started).total_seconds(), 2),
            "conversation_id": conversation_id,
            "input": text,
            "steps": steps_of(new_messages),
            "reply": reply,
            "store_after": [e for e in STORE if e.get("conversation_id") == conversation_id],
        }
        TRACE_DIR.mkdir(parents=True, exist_ok=True)
        with trace_path(conversation_id).open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    except Exception as e:                 # noqa: BLE001 — tracing must not take the bot down
        print(f"trace failed: {e!r}")


def save(conversation_id=None):
    """Write the requests (and one conversation, if given) to Postgres. No-op without a DB.
    A failed save is logged, not raised: the guest still gets a reply and the data is
    still in memory — but the log line means it won't survive a restart."""
    if DB is None:
        return
    try:
        storage.save_requests(DB, STORE)
        if conversation_id is not None and conversation_id in SESSIONS:
            storage.save_messages(DB, conversation_id, SESSIONS[conversation_id])
    except Exception as e:                 # noqa: BLE001 — saving must not take the bot down
        print(f"storage: SAVE FAILED ({conversation_id}): {e!r}")


def bot_turn(conversation_id, text):
    """Add one user-role message to a conversation and let the agent answer it.
    Used for guest messages AND for [SYSTEM] events from the manager."""
    conversation = SESSIONS.setdefault(conversation_id, [])
    now = handlers.israel_now()
    start = len(conversation)
    conversation.append({"role": "user", "content": text})
    try:
        reply = agent.run_turn(
            client=get_client(),
            messages=conversation,
            system=agent.build_system_prompt(RESTAURANT, now),
            tools=TOOLS,
            restaurant=RESTAURANT,
            store=STORE,
            now=now,
            conversation_id=conversation_id,
        )
    finally:
        save(conversation_id)   # even if the turn crashed after a request was submitted
    write_trace(conversation_id, text, conversation[start:], reply, now)
    return reply


@app.post("/api/chat")
def chat(msg: GuestMessage):
    text = msg.text.strip()[:MAX_TEXT]
    if not text:
        return {"reply": ""}
    if TURNS.get(msg.session_id, 0) >= MAX_TURNS_PER_CHAT:
        return {"reply": "הגעתם למגבלת ההודעות בשיחת הדמו הזאת. לחצו 'שיחה חדשה' כדי להתחיל מחדש."}
    if not take_daily_turn():
        return {"reply": "הדמו הגיע למגבלת השימוש היומית. נסו שוב מחר."}
    TURNS[msg.session_id] = TURNS.get(msg.session_id, 0) + 1
    return {"reply": bot_turn(msg.session_id, text)}


@app.get("/api/inbox")
def inbox(session_id: str):
    """Notifications the manager's decisions produced for this guest, oldest first."""
    return {"messages": OUTBOX.pop(session_id, [])}


@app.post("/api/manager/{request_id}")
def manager_action(request_id: int, body: ManagerAction):
    if body.action == "confirm":
        result = manager.confirm(STORE, request_id)
    elif body.action == "decline":
        result = manager.decline(STORE, request_id, reason=body.reason)
    elif body.action == "suggest":
        result = manager.suggest_time(STORE, request_id, body.time, RESTAURANT, now=handlers.israel_now())
    else:
        result = f"ERROR: unknown action {body.action!r}"
    if result.startswith("ERROR"):
        return {"result": result}
    save()   # the decision is kept even if the guest isn't notified below

    entry = next(e for e in STORE if e["id"] == request_id)
    conversation_id = entry.get("conversation_id")
    if conversation_id not in SESSIONS:     # chat was reset, or no conversation attached
        return {"result": result, "notified": None}
    if not take_daily_turn():
        return {"result": result, "notified": None}
    notification = bot_turn(conversation_id, notify.event_message(entry))
    if conversation_id in WA_CHATS:
        send_whatsapp(conversation_id, notification)                # guest is on WhatsApp
    else:
        OUTBOX.setdefault(conversation_id, []).append(notification)   # shown on the guest's own page
    return {"result": result, "notified": notification, "conversation_id": conversation_id}


# ---------- WhatsApp webhook ----------
# Lives outside /api on purpose: Meta can't send the demo access code.
# The guest's phone number ("from") is the conversation_id, so every booking the
# bot submits carries it, and manager decisions find their way back to that chat.

def send_whatsapp(to, text):
    """Send one text message through the Cloud API. Returns True on success."""
    if not (WA_TOKEN and WA_PHONE_NUMBER_ID):
        print("whatsapp: WA_TOKEN / WA_PHONE_NUMBER_ID not set, not sending")
        return False
    url = f"https://graph.facebook.com/{WA_API_VERSION}/{WA_PHONE_NUMBER_ID}/messages"
    try:
        r = httpx.post(url, json=whatsapp.build_reply(to, text),
                       headers={"Authorization": f"Bearer {WA_TOKEN}"}, timeout=15)
    except httpx.HTTPError as e:
        print(f"whatsapp: send failed: {e!r}")
        return False
    if r.status_code >= 300:
        print(f"whatsapp: send failed {r.status_code}: {r.text[:300]}")
        return False
    return True


def signature_ok(raw_body, header):
    """Meta signs each POST: 'sha256=' + HMAC-SHA256(app secret, raw body)."""
    if not WA_APP_SECRET:
        return True                        # not configured (local testing)
    expected = "sha256=" + hmac.new(WA_APP_SECRET.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header or "")


@app.get("/webhook")
def webhook_verify(request: Request):
    """Meta checks the URL once when you save it: echo hub.challenge if our token matches."""
    q = request.query_params
    if (WA_VERIFY_TOKEN and q.get("hub.mode") == "subscribe"
            and secrets.compare_digest(q.get("hub.verify_token", ""), WA_VERIFY_TOKEN)):
        return PlainTextResponse(q.get("hub.challenge", ""))
    return PlainTextResponse("forbidden", status_code=403)


def answer_whatsapp(sender, text):
    """One guest message → one bot turn → the reply back on WhatsApp."""
    if TURNS.get(sender, 0) >= MAX_TURNS_PER_CHAT or not take_daily_turn():
        reply = f"לא נוכל לענות כאן כרגע. אפשר להתקשר אלינו: {RESTAURANT['phone']}"
    else:
        TURNS[sender] = TURNS.get(sender, 0) + 1
        try:
            reply = bot_turn(sender, text[:MAX_TEXT])
        except Exception as e:             # noqa: BLE001 — the guest still gets an answer
            print(f"whatsapp: bot turn failed: {e!r}")
            reply = f"משהו השתבש אצלנו. אפשר להתקשר אלינו: {RESTAURANT['phone']}"
    if reply:
        send_whatsapp(sender, reply)


@app.post("/webhook")
async def webhook_receive(request: Request, background: BackgroundTasks):
    """Answer Meta with 200 at once (slow answers make it retry), then let the bot
    work in the background. Retries that still arrive are dropped by first_time."""
    raw = await request.body()
    if not signature_ok(raw, request.headers.get("x-hub-signature-256")):
        return PlainTextResponse("bad signature", status_code=403)
    try:
        payload = json.loads(raw)
    except ValueError:
        return PlainTextResponse("ok")     # not JSON: nothing to do, don't make Meta retry
    for msg in whatsapp.parse_incoming(payload):
        if not whatsapp.first_time(msg["id"], WA_SEEN):
            continue
        WA_CHATS.add(msg["from"])
        background.add_task(answer_whatsapp, msg["from"], msg["text"])
    return PlainTextResponse("ok")


@app.get("/api/requests")
def requests_for_manager():
    return STORE


@app.get("/api/trace/{conversation_id}")
def trace(conversation_id: str):
    """All trace records of one conversation (behind the access code like the rest of /api)."""
    path = trace_path(conversation_id)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


@app.post("/api/reset")
def reset(s: Session):
    SESSIONS.pop(s.session_id, None)
    if DB is not None:
        try:
            storage.delete_messages(DB, s.session_id)
        except Exception as e:             # noqa: BLE001
            print(f"storage: delete failed ({s.session_id}): {e!r}")
    OUTBOX.pop(s.session_id, None)
    TURNS.pop(s.session_id, None)
    return {"ok": True}
