"""Web demo for the Tavo reservation agent.

A thin layer over your own code: every guest message goes through agent.run_turn,
exactly like chat.py — this file only adds a browser UI (Hebrew displays properly)
and a "manager view" of what landed in the store.

Step 5: the manager view has confirm / decline / suggest-time buttons. A click
calls manager.py, then notify.event_message builds a [SYSTEM] message, which is
added to THAT guest's conversation (found by the entry's conversation_id), and
run_turn lets the model write the notification. The guest didn't send anything:
the manager's click is the event that wakes the conversation up.

Run from the project root (with .venv active):
    pip install fastapi uvicorn
    uvicorn demo.web:app --reload
Then open http://127.0.0.1:8000
"""
import json
from datetime import datetime
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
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

_client = None


def get_client():
    """Create the API client on first use, so the page loads even before a key is set."""
    global _client
    if _client is None:
        _client = anthropic.Anthropic()
    return _client


app = FastAPI()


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


def bot_turn(conversation_id, text):
    """Add one user-role message to a conversation and let the agent answer it.
    Used for guest messages AND for [SYSTEM] events from the manager."""
    conversation = SESSIONS.setdefault(conversation_id, [])
    now = datetime.now()
    conversation.append({"role": "user", "content": text})
    return agent.run_turn(
        client=get_client(),
        messages=conversation,
        system=agent.build_system_prompt(RESTAURANT, now),
        tools=TOOLS,
        restaurant=RESTAURANT,
        store=STORE,
        now=now,
        conversation_id=conversation_id,
    )


@app.post("/api/chat")
def chat(msg: GuestMessage):
    return {"reply": bot_turn(msg.session_id, msg.text)}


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
    notification = bot_turn(conversation_id, notify.event_message(entry))
    return {"result": result, "notified": notification, "conversation_id": conversation_id}


@app.get("/api/requests")
def requests_for_manager():
    return STORE


@app.post("/api/reset")
def reset(s: Session):
    SESSIONS.pop(s.session_id, None)
    return {"ok": True}
