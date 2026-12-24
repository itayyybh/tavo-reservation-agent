import json
import psycopg
from psycopg.types.json import Jsonb


def connect(url):
    return psycopg.connect(url, autocommit=True)


def init_db(conn):
    with conn.cursor() as cur:
        cur.execute("""
          CREATE TABLE IF NOT EXISTS requests (
          id   INTEGER PRIMARY KEY,
          data JSONB NOT NULL
          )
          """)
        cur.execute("""
        CREATE TABLE IF NOT EXISTS messages (
        conversation_id  TEXT PRIMARY KEY,
        data JSONB NOT NULL 
        )
        """)


def load_requests(conn):
    with conn.cursor() as cur:
        cur.execute(""" 
        SELECT data FROM requests ORDER BY id
        """)

        rows = cur.fetchall()
        return [row[0] for row in rows]

def save_requests(conn, store):
    with conn.cursor() as cur:
        for entry in store:
            cur.execute(
              """
              INSERT INTO requests (id, data)  VALUES (%s, %s)
              ON CONFLICT (id) DO UPDATE SET data = EXCLUDED.data
              """, (entry["id"], Jsonb(entry))
              )

def save_messages(conn, conversation_id, messages):
    messages_txt = json.dumps(messages, default=(lambda obj: obj.model_dump()))
    messages_lst = json.loads(messages_txt)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO messages (conversation_id, data)
            VALUES (%s, %s) ON CONFLICT (conversation_id) DO UPDATE SET data = EXCLUDED.data
            """, (conversation_id, Jsonb(messages_lst))
        )

def load_messages(conn, conversation_id):
    with conn.cursor() as cur:
        cur.execute(
        """
        SELECT data FROM messages WHERE conversation_id = %s
        """, (conversation_id,)
        )
        row = cur.fetchone()
        if row is None:
            return []
        else:
            return row[0]

def load_all_messages(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT conversation_id, data FROM messages")
        rows = cur.fetchall()
        return {conversation_id: data for conversation_id, data in rows}


def delete_messages(conn, conversation_id):
    with conn.cursor() as cur:
        cur.execute("DELETE FROM messages WHERE conversation_id = %s", (conversation_id,))