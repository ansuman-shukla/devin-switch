"""The native's history database as CLI 3000.14 creates it (schema version 20), for tests."""

import json
import sqlite3
from pathlib import Path

from devin_switch.store import Store

PICTURE = [{"base64_data": "QUJD" * 50, "mime_type": "image/png", "width": 4, "height": 4}]

SCHEMA = """
CREATE TABLE refinery_schema_history(
  version int4 PRIMARY KEY, name VARCHAR(255), applied_on VARCHAR(255), checksum VARCHAR(255));
CREATE TABLE sessions (
  id TEXT PRIMARY KEY,
  working_directory TEXT NOT NULL,
  backend_type TEXT NOT NULL,
  model TEXT NOT NULL,
  agent_mode TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  last_activity_at INTEGER NOT NULL, title TEXT, main_chain_id INTEGER,
  shell_last_seen_index INTEGER DEFAULT 0, cogs_json TEXT, workspace_dirs TEXT,
  hidden INTEGER NOT NULL DEFAULT 0, metadata TEXT);
CREATE TABLE message_nodes (
  row_id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT NOT NULL,
  node_id INTEGER NOT NULL,
  parent_node_id INTEGER,
  chat_message TEXT NOT NULL,
  created_at INTEGER NOT NULL, metadata TEXT,
  FOREIGN KEY (session_id) REFERENCES sessions(id),
  UNIQUE(session_id, node_id)
);
CREATE INDEX idx_message_nodes_session ON message_nodes(session_id);
CREATE TABLE subagent_heads (
  session_id TEXT NOT NULL, agent_id TEXT NOT NULL, chain_node_id INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (session_id, agent_id),
  FOREIGN KEY (session_id) REFERENCES sessions(id)
);
CREATE TABLE tool_call_state (
  session_id TEXT NOT NULL, tool_call_id TEXT NOT NULL,
  tool_call_json TEXT, tool_call_update_json TEXT, source_node_ids TEXT,
  PRIMARY KEY (session_id, tool_call_id),
  FOREIGN KEY (session_id) REFERENCES sessions(id)
);
CREATE VIRTUAL TABLE message_search USING fts5(
  content, content = '', contentless_delete = 1, tokenize = 'unicode61');
CREATE TRIGGER message_search_after_insert
AFTER INSERT ON message_nodes
WHEN CASE WHEN json_valid(new.chat_message) THEN
  (json_extract(new.chat_message, '$.role') = 'assistant'
   OR (json_extract(new.chat_message, '$.role') = 'user'
       AND json_extract(new.chat_message, '$.metadata.is_user_input') = 1))
  AND typeof(json_extract(new.chat_message, '$.content')) = 'text'
  AND json_extract(new.chat_message, '$.content') <> ''
ELSE 0 END
BEGIN
  INSERT INTO message_search (rowid, content)
  VALUES (new.row_id, json_extract(new.chat_message, '$.content'));
END;
CREATE TRIGGER message_search_after_delete
AFTER DELETE ON message_nodes
BEGIN
  DELETE FROM message_search WHERE rowid = old.row_id;
END;
CREATE TRIGGER message_search_after_update
AFTER UPDATE OF chat_message ON message_nodes
BEGIN
  DELETE FROM message_search WHERE rowid = old.row_id;
  INSERT INTO message_search (rowid, content)
  SELECT new.row_id, json_extract(new.chat_message, '$.content')
   WHERE CASE WHEN json_valid(new.chat_message) THEN
     (json_extract(new.chat_message, '$.role') = 'assistant'
      OR (json_extract(new.chat_message, '$.role') = 'user'
          AND json_extract(new.chat_message, '$.metadata.is_user_input') = 1))
     AND typeof(json_extract(new.chat_message, '$.content')) = 'text'
     AND json_extract(new.chat_message, '$.content') <> ''
   ELSE 0 END;
END;
"""


def create(store: Store, version: int = 20) -> Path:
    database = store.root / "shared/cli/sessions.db"
    database.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(SCHEMA)
        connection.executemany(
            "INSERT INTO refinery_schema_history (version, name) VALUES (?, ?)",
            [(number, f"migration {number}") for number in range(1, version + 1)],
        )
    return database


def chat(connection: sqlite3.Connection, name: str, *, last_used: float, head: int | None) -> None:
    connection.execute(
        "INSERT INTO sessions (id, working_directory, backend_type, model, agent_mode, created_at,"
        " last_activity_at, title, main_chain_id)"
        " VALUES (?, '/work', 'local', 'model', 'bypass', 1, ?, ?, ?)",
        (name, int(last_used), f"Chat {name}", head),
    )


def row(
    connection: sqlite3.Connection,
    name: str,
    node: int,
    parent: int | None,
    role: str,
    content: str = "",
    *,
    summarized_from: int | None = None,
    metadata: str | None = None,
    **fields: object,
) -> None:
    message = {"message_id": f"{name}-{node}", "role": role, "content": content, **fields}
    if role == "user":
        message["metadata"] = {"is_user_input": True}
    if summarized_from is not None:
        metadata = json.dumps({"summarized_from": summarized_from, "is_system_prefix": None})
    connection.execute(
        "INSERT INTO message_nodes (session_id, node_id, parent_node_id, chat_message, created_at,"
        " metadata) VALUES (?, ?, ?, ?, 1, ?)",
        (name, node, parent, json.dumps(message), metadata),
    )


def tool_call(identifier: str) -> dict:
    """A tool call as the native saves it in an assistant row."""
    return {"id": identifier, "name": "read", "arguments": {}, "index": 0, "kind": "function"}


def tool_state(connection: sqlite3.Connection, name: str, call: str) -> None:
    connection.execute(
        "INSERT INTO tool_call_state (session_id, tool_call_id, tool_call_json) VALUES (?, ?, ?)",
        (name, call, json.dumps({"toolCallId": call})),
    )


def nodes(database: Path, name: str) -> list[int]:
    with sqlite3.connect(database) as connection:
        return [
            node
            for (node,) in connection.execute(
                "SELECT node_id FROM message_nodes WHERE session_id = ? ORDER BY node_id", (name,)
            )
        ]


def long_chat(connection: sqlite3.Connection, name: str, last_used: float) -> None:
    """A chat that was summarized once, used a subagent, and left rewritten rows behind."""
    chat(connection, name, last_used=last_used, head=24)
    # The first stretch of the chat, before the summary: still shown when the chat is opened.
    row(connection, name, 0, None, "system", "prefix")
    row(connection, name, 1, 0, "user", "first question", images=PICTURE)
    row(
        connection,
        name,
        2,
        1,
        "assistant",
        "looking at the picture",
        tool_calls=[tool_call("early")],
    )
    row(connection, name, 3, 2, "tool", "[Image 1]", tool_call_id="early", images=PICTURE)
    # A rewritten copy of that stretch that nothing points at any more.
    row(connection, name, 4, 2, "tool", "[Image 1]", tool_call_id="early", images=PICTURE)
    row(
        connection,
        name,
        5,
        4,
        "assistant",
        "superseded reply",
        tool_calls=[tool_call("superseded")],
    )
    # A subagent's own transcript.
    row(connection, name, 10, None, "system", "subagent prefix")
    row(connection, name, 11, 10, "assistant", "subagent step", tool_calls=[tool_call("inner")])
    row(connection, name, 12, 11, "tool", "[Image 1]", tool_call_id="inner", images=PICTURE)
    connection.execute("INSERT INTO subagent_heads VALUES (?, 'agent-1', 12, 1)", (name,))
    # The current chain: a new root, the summary pointing back at the first stretch, and on.
    row(connection, name, 20, None, "system", "prefix again")
    row(connection, name, 21, 20, "system", "summary of the start", summarized_from=3)
    row(
        connection,
        name,
        22,
        21,
        "assistant",
        "delegating the search",
        tool_calls=[tool_call("run")],
    )
    row(connection, name, 23, 22, "tool", "Subagent completed: found it", tool_call_id="run")
    row(connection, name, 24, 23, "assistant", "final answer", metadata="null")
    for call in ("early", "superseded", "inner", "run"):
        tool_state(connection, name, call)
