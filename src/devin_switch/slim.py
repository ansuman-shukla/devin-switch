"""Keep the native's chat history light: drop what a chat left idle no longer shows.

The native never deletes a row of a chat. It rewrites a conversation as it goes (every rewrite
leaves the earlier rows behind), saves each subagent's whole transcript, and stores every
picture an agent looked at as base64. Measured on one store: of 11.5 GB of rows, 7.0 GB were
rows nothing pointed at any more, 2.6 GB subagent transcripts, and about 1 GB more pictures
in rows that stay.

What a chat still shows is its current chain (`sessions.main_chain_id`, up the parents) and
the earlier stretches its summaries point back at (`summarized_from` in a row's `metadata`
column). The native replays exactly those rows, verified on clones with the installed CLI:
deleting everything else changed no replayed update and no revert step.
"""

import json
import re
import sqlite3
import time
from contextlib import ExitStack
from dataclasses import dataclass

from devin_switch.store import Store, SwitchError, write_json

IDLE = 4 * 24 * 3600
INTERVAL = 24 * 3600
MARKER = "chats-slimmed.json"
LOCK = "chats-slim.lock"
# Each slimmed chat with its last use then: a chat nobody used since is not read again.
STATE = "chats-slim-state.json"
# The native's schema this was verified on (CLI 3000.14). Any other one is left alone.
SCHEMA = 20
# A native gives up on a database held for about 10 s; the largest chat took 1.9 s to slim.
BUSY_TIMEOUT = 5.0
CHAT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


@dataclass(frozen=True)
class Slimmed:
    chats: int  # Chats something was removed from.
    rows: int  # Rewritten rows and subagent transcripts.
    images: int  # Tool results whose pictures were removed.
    tool_calls: int  # Saved tool calls no remaining row mentions.
    skipped: int  # Chats left whole: the database was busy, or their rows are not as verified.


def enabled(store: Store) -> bool:
    """Off until the user turns it on: what it removes is gone for good."""
    try:
        settings = json.loads((store.root / "settings.json").read_text())
    except (OSError, ValueError):
        return False
    return isinstance(settings, dict) and settings.get("slim_chats") is True


def schema(store: Store) -> int | None:
    """The version of the native's history database, or None when it cannot be read."""
    database = store.root / "shared/cli/sessions.db"
    if not database.is_file():
        return None
    try:
        # Not read-only: that fails on a WAL database nobody else has open.
        connection = sqlite3.connect(database, timeout=1)
    except sqlite3.Error:
        return None
    try:
        return connection.execute("SELECT max(version) FROM refinery_schema_history").fetchone()[0]
    except sqlite3.Error:
        return None
    finally:
        connection.close()


def status(store: Store) -> str:
    if not enabled(store):
        return "Slimming is off: chats keep every row the native saved."
    found = schema(store)
    if found not in (None, SCHEMA):
        return (
            f"Slimming is on but paused: the native's history is in format {found}, and this "
            f"version of Switch was verified on format {SCHEMA}. Nothing is removed until then."
        )
    return (
        "Slimming is on: a chat not used for 4 days loses what it no longer shows (rewritten "
        "copies, subagent transcripts, pictures agents looked at). Your messages, the replies, "
        "tool cards and your own pictures stay."
    )


class Unreadable(Exception):
    """A chat whose rows do not look like the ones this was verified on."""


def shown(connection: sqlite3.Connection, chat: str, head: int) -> tuple[set[int], set[int]]:
    """The chat's rows as (still shown, all): the current chain and what its summaries cover."""
    parents: dict[int, int | None] = {}
    summarized: dict[int, int] = {}
    for node, parent, earlier in connection.execute(
        "SELECT node_id, parent_node_id, json_extract(metadata, '$.summarized_from')"
        " FROM message_nodes WHERE session_id = ?",
        (chat,),
    ):
        parents[node] = parent
        if earlier is not None:
            if not isinstance(earlier, int):
                raise Unreadable(chat)
            summarized[node] = earlier
    if head not in parents:
        raise Unreadable(chat)
    kept: set[int] = set()
    pending = [head]
    while pending:
        node: int | None = pending.pop()
        # A summary whose earlier chain is gone, or a loop, ends the walk there.
        while node is not None and node in parents and node not in kept:
            kept.add(node)
            if node in summarized:
                pending.append(summarized[node])
            node = parents[node]
    return kept, set(parents)


def slim_chat(connection: sqlite3.Connection, chat: str, head: int) -> tuple[int, int, int]:
    """Remove what the chat no longer shows; the caller's transaction makes it all or nothing."""
    kept, every = shown(connection, chat, head)
    gone = every - kept
    connection.executemany(
        "DELETE FROM subagent_heads WHERE session_id = ? AND agent_id = ?",
        [
            (chat, agent)
            for agent, node in connection.execute(
                "SELECT agent_id, chain_node_id FROM subagent_heads WHERE session_id = ?", (chat,)
            ).fetchall()
            if node not in kept
        ],
    )
    connection.executemany(
        "DELETE FROM message_nodes WHERE session_id = ? AND node_id = ?",
        [(chat, node) for node in gone],
    )
    # The native never replays a tool result's pictures to Desktop; the user's own are shown.
    images = connection.execute(
        "UPDATE message_nodes SET chat_message = json_remove(chat_message, '$.images')"
        " WHERE session_id = ? AND json_type(chat_message, '$.images') IS NOT NULL"
        " AND json_extract(chat_message, '$.role') = 'tool'",
        (chat,),
    ).rowcount
    tool_calls = connection.execute(
        # Compared as text: an id saved as a number must still match.
        "DELETE FROM tool_call_state WHERE session_id = :chat"
        " AND CAST(tool_call_id AS TEXT) NOT IN ("
        " SELECT CAST(json_extract(chat_message, '$.tool_call_id') AS TEXT) FROM message_nodes"
        "  WHERE session_id = :chat AND json_extract(chat_message, '$.tool_call_id') IS NOT NULL"
        " UNION"
        " SELECT CAST(json_extract(call.value, '$.id') AS TEXT)"
        "  FROM message_nodes, json_each(message_nodes.chat_message, '$.tool_calls') AS call"
        "  WHERE session_id = :chat AND json_extract(call.value, '$.id') IS NOT NULL)",
        {"chat": chat},
    ).rowcount
    return len(gone), images, tool_calls


def read_state(store: Store) -> dict[str, int]:
    try:
        state = json.loads((store.root / STATE).read_text())
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def slim_idle(
    connection: sqlite3.Connection, store: Store, chat: str, head: int, used: int
) -> tuple[int, int, int] | None:
    """Slim one chat in one transaction; None when it was used or opened meanwhile."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        # Checked with the write lock held: a native that opened the chat meanwhile holds its
        # lock file, and loading a chat moves its last use. One that opens it after the probe
        # waits for this transaction, which is far shorter than its patience.
        unchanged = connection.execute(
            "SELECT 1 FROM sessions WHERE id = ? AND main_chain_id = ? AND last_activity_at = ?"
            " AND hidden = 0",
            (chat, head, used),
        ).fetchone()
        if not unchanged or store.locked(f"shared/cli/session_locks/{chat}.lock"):
            connection.execute("ROLLBACK")
            return None
        removed = slim_chat(connection, chat, head)
        connection.execute("COMMIT")
        return removed
    except BaseException:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise


def slim(store: Store, *, now: float | None = None) -> Slimmed | None:
    """Slim every chat not used for `IDLE` and not open anywhere, at most once a day.

    Gone from such a chat: rows nothing points at, subagent transcripts (the parent chat keeps
    each subagent's launch and reply), the pictures in tool results, and the saved tool calls
    of deleted rows. Kept: every message the chat shows, the user's own pictures, the earlier
    stretches behind summaries. One transaction per chat. The file shrinks only when the
    database is next compacted; until then the freed pages are reused.
    """
    now = time.time() if now is None else now
    with ExitStack() as stack:
        try:
            stack.enter_context(store.lock(LOCK))
        except SwitchError:
            return None  # Another window's bridge is doing it.
        # The format is read before the day's run is recorded: an unreadable or unknown
        # database is looked at again the next time a window starts.
        if not enabled(store) or schema(store) != SCHEMA or not store.due(MARKER, INTERVAL, now):
            return None
        try:
            connection = sqlite3.connect(
                store.root / "shared/cli/sessions.db", timeout=BUSY_TIMEOUT, isolation_level=None
            )
            stack.callback(connection.close)
            idle = connection.execute(
                "SELECT id, main_chain_id, last_activity_at FROM sessions"
                " WHERE hidden = 0 AND last_activity_at <= ? ORDER BY last_activity_at",
                (now - IDLE,),
            ).fetchall()
        except sqlite3.Error:
            return None
        before = read_state(store)
        state = {chat: before[chat] for chat, _, used in idle if before.get(chat) == used}
        chats = rows = images = tool_calls = skipped = 0
        for chat, head, used in idle:
            if chat in state or head is None or not CHAT_ID.fullmatch(chat):
                continue
            try:
                removed = slim_idle(connection, store, chat, head, used)
            except (Unreadable, sqlite3.Error, OSError):
                # A native is writing, a row is not what it should be, or the chat's lock
                # file cannot be probed: the chat stays whole and the others are still done.
                skipped += 1
                continue
            if removed is None:
                continue
            state[chat] = used
            chats += any(removed)
            rows, images, tool_calls = (
                rows + removed[0],
                images + removed[1],
                tool_calls + removed[2],
            )
        write_json(store.root / STATE, state)
        return Slimmed(chats, rows, images, tool_calls, skipped)
