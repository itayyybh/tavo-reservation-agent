"""Web demo for the Tavo reservation agent.

A thin layer over your own code: every guest message goes through agent.run_turn,
exactly like chat.py — this file only adds a browser UI (Hebrew displays properly)
and a "manager view" of what landed in the store.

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


@app.get("/")
def page():
    return FileResponse(Path(__file__).parent / "index.html")


@app.post("/api/chat")
def chat(msg: GuestMessage):
    conversation = SESSIONS.setdefault(msg.session_id, [])
    now = datetime.now()
    conversation.append({"role": "user", "content": msg.text})
    reply = agent.run_turn(
        client=get_client(),
        messages=conversation,
        system=agent.build_system_prompt(RESTAURANT, now),
        tools=TOOLS,
        restaurant=RESTAURANT,
        store=STORE,
        now=now,
    )
    return {"reply": reply}


@app.get("/api/requests")
def requests_for_manager():
    return STORE


@app.post("/api/reset")
def reset(s: Session):
    SESSIONS.pop(s.session_id, None)
    return {"ok": True}
