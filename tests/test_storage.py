"""Spec for bug 1: requests and conversations are lost on restart.

STORE (requests) and SESSIONS (message history) live in memory in
demo/web.py. Every Render restart or deploy wipes them: pending requests
disappear from the manager's view, and when the manager confirms an old
request the guest is never told (web.py checks `conversation_id in SESSIONS`).

The fix keeps handlers.py and manager.py exactly as they are — they still work
on a plain list of dicts. A new module, storage.py, is the ONLY code that talks
to Postgres. web.py loads everything once at startup, and saves after every
change.

storage.py  (psycopg 3:  pip install "psycopg[binary]"  and add it to requirements.txt)

    connect(url) -> connection
        psycopg.connect(url, autocommit=True).

    init_db(conn)
        Create the tables if they don't exist. Safe to call on every startup.
            requests (id INTEGER PRIMARY KEY, data JSONB NOT NULL)
            messages (conversation_id TEXT PRIMARY KEY, data JSONB NOT NULL)
        `data` holds the whole entry / the whole message list as JSON.

    save_requests(conn, store)
        Upsert every entry by its "id": a new id is inserted, an existing id
        is replaced (INSERT ... ON CONFLICT (id) DO UPDATE). Never duplicates.

    load_requests(conn) -> list[dict]
        Every saved entry, sorted by id. [] when there are none.

    save_messages(conn, conversation_id, messages)
        Replace the conversation's saved history with `messages`.
        The agent puts Anthropic SDK objects in the history (response.content
        is a list of TextBlock / ToolUseBlock). They aren't JSON: anything with
        a .model_dump() method is saved as the dict model_dump() returns.

    load_messages(conn, conversation_id) -> list
        The saved history, as plain dicts and strings. [] for an unknown id.
        (The Anthropic API accepts dicts, so the loaded history can be sent
        straight back to the model.)

    load_all_messages(conn) -> dict
        conversation_id -> history, for every saved conversation. web.py uses
        it at startup to rebuild SESSIONS.

    delete_messages(conn, conversation_id)
        For /api/reset ("new chat"). Unknown id -> no error.

Running these tests needs the Docker Postgres and a separate test database
(so tests never touch your dev data):

    docker compose up -d
    docker compose exec db createdb -U tavo tavo_test

The tests use TEST_DATABASE_URL, or by default
    postgresql://tavo:tavo_dev@localhost:5432/tavo_test
They DROP and recreate the tables before every test — never point
TEST_DATABASE_URL at Supabase.
If psycopg isn't installed or the database isn't reachable, the whole file is
SKIPPED with the reason (pytest -rs shows it) — the other tests still run.

Save as tests/test_storage.py.  Run:  pytest -v -rs tests/test_storage.py
"""
import copy
import os

import pytest

import handlers
import manager
from tests.test_handlers import RESTAURANT, good_booking

psycopg = pytest.importorskip("psycopg", reason='pip install "psycopg[binary]"')
import storage  # noqa: E402  (after the skip, so a missing psycopg skips cleanly)

TEST_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://tavo:tavo_dev@localhost:5432/tavo_test"
)


@pytest.fixture
def conn():
    try:
        c = storage.connect(TEST_URL)
    except psycopg.OperationalError as e:
        pytest.skip(f"test database not reachable ({TEST_URL}): {e}")
    with c.cursor() as cur:
        cur.execute("DROP TABLE IF EXISTS requests, messages")
    storage.init_db(c)
    yield c
    c.close()


def reconnect(c):
    """A fresh connection = what web.py sees after a restart."""
    c.close()
    return storage.connect(TEST_URL)


class FakeBlock:
    """Stands in for an Anthropic SDK block (TextBlock / ToolUseBlock)."""

    def __init__(self, **fields):
        self.fields = fields

    def model_dump(self):
        return dict(self.fields)


# ---------- setup ----------

def test_init_db_twice_is_fine(conn):
    storage.init_db(conn)
    storage.init_db(conn)
    assert storage.load_requests(conn) == []


def test_empty_database_has_no_requests(conn):
    assert storage.load_requests(conn) == []


# ---------- requests ----------

def test_saved_requests_come_back_after_a_restart(conn):
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store, conversation_id="c1")
    storage.save_requests(conn, store)

    conn = reconnect(conn)
    assert storage.load_requests(conn) == store
    conn.close()


def test_hebrew_survives_the_round_trip(conn):
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store)
    store[0]["notes"] = "כיסא תינוק, יום הולדת 🎂"
    storage.save_requests(conn, store)
    assert storage.load_requests(conn)[0]["notes"] == "כיסא תינוק, יום הולדת 🎂"


def test_saving_again_updates_instead_of_duplicating(conn):
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store)
    storage.save_requests(conn, store)
    manager.confirm(store, 1)
    storage.save_requests(conn, store)

    loaded = storage.load_requests(conn)
    assert len(loaded) == 1
    assert loaded[0]["status"] == "confirmed"


def test_a_removed_field_is_removed_in_the_database_too(conn):
    # accept_suggestion pops "suggested_time" — the saved copy must not keep it.
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store)
    store[0]["status"] = "suggested"
    store[0]["suggested_time"] = "21:00"
    storage.save_requests(conn, store)
    handlers.accept_suggestion({"request_id": 1}, store)
    storage.save_requests(conn, store)
    assert "suggested_time" not in storage.load_requests(conn)[0]


def test_requests_load_sorted_by_id(conn):
    store = []
    for _ in range(3):
        handlers.submit_request(good_booking(), RESTAURANT, store)
    storage.save_requests(conn, list(reversed(store)))
    assert [e["id"] for e in storage.load_requests(conn)] == [1, 2, 3]


def test_ids_continue_after_a_restart(conn):
    # submit_request numbers requests len(store) + 1, so the loaded list must be
    # complete or a new booking would reuse an old id.
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store)
    handlers.submit_request(good_booking(), RESTAURANT, store)
    storage.save_requests(conn, store)

    conn = reconnect(conn)
    store = storage.load_requests(conn)
    handlers.submit_request(good_booking(), RESTAURANT, store)
    assert store[-1]["id"] == 3
    conn.close()


def test_manager_can_confirm_a_request_from_before_the_restart(conn):
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store, conversation_id="c1")
    storage.save_requests(conn, store)

    conn = reconnect(conn)
    store = storage.load_requests(conn)
    result = manager.confirm(store, 1)
    assert "confirmed" in result
    storage.save_requests(conn, store)
    assert storage.load_requests(conn)[0]["status"] == "confirmed"
    conn.close()


def test_saving_does_not_change_the_store(conn):
    store = []
    handlers.submit_request(good_booking(), RESTAURANT, store)
    before = copy.deepcopy(store)
    storage.save_requests(conn, store)
    assert store == before


# ---------- messages ----------

def test_unknown_conversation_has_no_messages(conn):
    assert storage.load_messages(conn, "nobody") == []


def test_plain_messages_round_trip(conn):
    history = [
        {"role": "user", "content": "שולחן ל-4 מחר ב-20:00"},
        {"role": "assistant", "content": [{"type": "text", "text": "על איזה שם?"}]},
    ]
    storage.save_messages(conn, "c1", history)
    assert storage.load_messages(conn, "c1") == history


def test_sdk_blocks_are_saved_as_dicts(conn):
    history = [
        {"role": "user", "content": "שולחן ל-2"},
        {"role": "assistant", "content": [
            FakeBlock(type="text", text="רגע"),
            FakeBlock(type="tool_use", id="tu_1", name="submit_request",
                      input={"name": "דנה", "party_size": 2}),
        ]},
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "tu_1", "content": "Request #1 sent"},
        ]},
    ]
    storage.save_messages(conn, "c1", history)
    loaded = storage.load_messages(conn, "c1")
    assert loaded[1]["content"][0] == {"type": "text", "text": "רגע"}
    assert loaded[1]["content"][1]["input"] == {"name": "דנה", "party_size": 2}
    assert loaded[2] == history[2]


def test_saving_messages_does_not_change_the_live_history(conn):
    block = FakeBlock(type="text", text="רגע")
    history = [{"role": "assistant", "content": [block]}]
    storage.save_messages(conn, "c1", history)
    assert history[0]["content"][0] is block     # web.py keeps using this list


def test_saving_messages_replaces_the_old_history(conn):
    storage.save_messages(conn, "c1", [{"role": "user", "content": "שלום"}])
    longer = [
        {"role": "user", "content": "שלום"},
        {"role": "assistant", "content": [{"type": "text", "text": "היי"}]},
    ]
    storage.save_messages(conn, "c1", longer)
    assert storage.load_messages(conn, "c1") == longer


def test_conversations_are_kept_apart(conn):
    storage.save_messages(conn, "c1", [{"role": "user", "content": "אחד"}])
    storage.save_messages(conn, "c2", [{"role": "user", "content": "שתיים"}])
    assert storage.load_messages(conn, "c1") == [{"role": "user", "content": "אחד"}]
    assert storage.load_messages(conn, "c2") == [{"role": "user", "content": "שתיים"}]


def test_load_all_messages_rebuilds_every_session(conn):
    storage.save_messages(conn, "c1", [{"role": "user", "content": "אחד"}])
    storage.save_messages(conn, "972501234567", [{"role": "user", "content": "שתיים"}])

    conn = reconnect(conn)
    sessions = storage.load_all_messages(conn)
    assert sessions == {
        "c1": [{"role": "user", "content": "אחד"}],
        "972501234567": [{"role": "user", "content": "שתיים"}],
    }
    conn.close()


def test_load_all_messages_on_an_empty_database(conn):
    assert storage.load_all_messages(conn) == {}


def test_delete_messages(conn):
    storage.save_messages(conn, "c1", [{"role": "user", "content": "אחד"}])
    storage.save_messages(conn, "c2", [{"role": "user", "content": "שתיים"}])
    storage.delete_messages(conn, "c1")
    assert storage.load_messages(conn, "c1") == []
    assert storage.load_messages(conn, "c2") != []


def test_delete_unknown_conversation_is_not_an_error(conn):
    storage.delete_messages(conn, "nobody")
