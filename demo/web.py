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
env vars: ANTHROPIC_API_KEY, DEMO_CODE (optional: DAILY_TURN_LIMIT, TRACE_DIR)

Tracing: each bot turn is appended to traces/<conversation_id>.jsonl (see write_trace).
The 'הורדת לוג' button downloads the current conversation's trace.
"""
import json
import os
import re
import secrets
from datetime import date
from datetime import datetime
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

import agent
import handlers
import manager
import notify

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

RESTAURANT = handlers.load_restaurant(ROOT / "data" / "restaurant.json")
TOOLS = handlers.with_faq_topics(
    json.loads((ROOT / "data" / "tools.json").read_text(encoding="utf-8")), RESTAURANT
)

STORE = []      # the fake "database" the manager sees — shared by all chats
SESSIONS = {}   # session id -> that chat's message history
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


def bot_turn(conversation_id, text):
    """Add one user-role message to a conversation and let the agent answer it.
    Used for guest messages AND for [SYSTEM] events from the manager."""
    conversation = SESSIONS.setdefault(conversation_id, [])
    now = datetime.now()
    start = len(conversation)
    conversation.append({"role": "user", "content": text})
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
        result = manager.suggest_time(STORE, request_id, body.time, RESTAURANT, now=datetime.now())
    else:
        result = f"ERROR: unknown action {body.action!r}"
    if result.startswith("ERROR"):
        return {"result": result}

    entry = next(e for e in STORE if e["id"] == request_id)
    conversation_id = entry.get("conversation_id")
    if conversation_id not in SESSIONS:     # chat was reset, or no conversation attached
        return {"result": result, "notified": None}
    if not take_daily_turn():
        return {"result": result, "notified": None}
    notification = bot_turn(conversation_id, notify.event_message(entry))
    OUTBOX.setdefault(conversation_id, []).append(notification)   # shown on the guest's own page
    return {"result": result, "notified": notification, "conversation_id": conversation_id}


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
    OUTBOX.pop(s.session_id, None)
    TURNS.pop(s.session_id, None)
    return {"ok": True}
