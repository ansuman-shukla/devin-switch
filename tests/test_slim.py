import fcntl
import json
import sqlite3
import time

import history_db
import pytest

from devin_switch import slim
from devin_switch.slim import Slimmed
from devin_switch.store import Store

DAY = 24 * 3600
PICTURE = history_db.PICTURE


@pytest.fixture(autouse=True)
def turned_on(store: Store) -> None:
    store.set_setting("slim_chats", True)


def message(database, name: str, node: int) -> dict:
    with sqlite3.connect(database) as connection:
        (text,) = connection.execute(
            "SELECT chat_message FROM message_nodes WHERE session_id = ? AND node_id = ?",
            (name, node),
        ).fetchone()
    return json.loads(text)


def found(database, word: str) -> int:
    with sqlite3.connect(database) as connection:
        (count,) = connection.execute(
            "SELECT count(*) FROM message_search WHERE message_search MATCH ?", (word,)
        ).fetchone()
    return count


def test_slim_keeps_what_an_idle_chat_still_shows_and_drops_the_rest(store: Store) -> None:
    now = float(int(time.time()))  # Whole seconds, so a chat can be idle for exactly 4 days.
    database = history_db.create(store)
    with sqlite3.connect(database) as connection:
        history_db.long_chat(connection, "idle", now - 4 * DAY)
        history_db.long_chat(connection, "recent", now - 4 * DAY + 1)
    untouched = history_db.nodes(database, "recent")

    assert slim.slim(store, now=now) == Slimmed(chats=1, rows=5, images=1, tool_calls=2, skipped=0)

    # The current chain and the summarized start stay; rewritten rows and the subagent go.
    assert history_db.nodes(database, "idle") == [0, 1, 2, 3, 20, 21, 22, 23, 24]
    assert history_db.nodes(database, "recent") == untouched
    with sqlite3.connect(database) as connection:
        heads = connection.execute("SELECT session_id FROM subagent_heads").fetchall()
        states = connection.execute(
            "SELECT session_id, tool_call_id FROM tool_call_state ORDER BY 1, 2"
        ).fetchall()
        connection.execute("INSERT INTO message_search(message_search) VALUES('integrity-check')")
    assert heads == [("recent",)]
    assert states == [("idle", "early"), ("idle", "run")] + [
        ("recent", call) for call in ("early", "inner", "run", "superseded")
    ]
    # Pictures an agent looked at go; the text beside them and the user's own pictures stay.
    assert "images" not in message(database, "idle", 3)
    assert message(database, "idle", 3)["content"] == "[Image 1]"
    assert message(database, "idle", 3)["tool_call_id"] == "early"
    assert message(database, "idle", 1)["images"] == PICTURE
    assert message(database, "recent", 3)["images"] == PICTURE
    # The parent's own record of the subagent, with its reply, stays.
    assert message(database, "idle", 23)["content"] == "Subagent completed: found it"
    # Search follows: what stayed is found once per chat, what went only in the other chat.
    assert found(database, "final") == 2 and found(database, "looking") == 2
    assert found(database, "superseded") == 1 and found(database, "subagent") == 1


def test_slim_leaves_an_open_chat_until_it_is_closed(store: Store) -> None:
    now = time.time()
    database = history_db.create(store)
    with sqlite3.connect(database) as connection:
        history_db.long_chat(connection, "open", now - 10 * DAY)
        history_db.long_chat(connection, "closed", now - 10 * DAY)
    locks = store.root / "shared/cli/session_locks"
    locks.mkdir()
    # A chat's native writes its pid into the lock file and keeps the file locked.
    (locks / "closed.lock").write_text("123")
    with (locks / "open.lock").open("w") as held:
        held.write("456")
        fcntl.flock(held, fcntl.LOCK_EX)
        assert slim.slim(store, now=now).chats == 1
        assert len(history_db.nodes(database, "open")) == 14
        assert len(history_db.nodes(database, "closed")) == 9

    assert slim.slim(store, now=now + DAY).chats == 1
    assert len(history_db.nodes(database, "open")) == 9


def test_slim_runs_once_a_day_and_does_not_read_an_unchanged_chat_again(store: Store) -> None:
    now = time.time()
    database = history_db.create(store)
    with sqlite3.connect(database) as connection:
        history_db.long_chat(connection, "idle", now - 5 * DAY)
        history_db.long_chat(connection, "later", now - 3.5 * DAY)
    assert slim.slim(store, now=now).chats == 1
    assert slim.slim(store, now=now + DAY - 1) is None
    assert len(history_db.nodes(database, "later")) == 14
    with sqlite3.connect(database) as connection:
        history_db.row(connection, "idle", 30, 24, "assistant", "left over")

    # A day later the other chat is idle long enough; the slimmed one was not used since.
    assert slim.slim(store, now=now + DAY) == Slimmed(
        chats=1, rows=5, images=1, tool_calls=2, skipped=0
    )
    assert 30 in history_db.nodes(database, "idle")
    # Used again (a load moves its last activity), then idle again: slimmed again.
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE sessions SET last_activity_at = ? WHERE id = 'idle'", (int(now - 4.5 * DAY),)
        )
    assert slim.slim(store, now=now + 2 * DAY) == Slimmed(
        chats=1, rows=1, images=0, tool_calls=0, skipped=0
    )
    assert 30 not in history_db.nodes(database, "idle")
    assert slim.slim(store, now=now + 3 * DAY) == Slimmed(
        chats=0, rows=0, images=0, tool_calls=0, skipped=0
    )


@pytest.mark.parametrize("case", ["no history", "not a database", "newer schema", "older schema"])
def test_slim_touches_nothing_it_was_not_verified_on(store: Store, case: str) -> None:
    now = time.time()
    if case in ("no history", "not a database"):
        if case == "not a database":
            (store.root / "shared/cli").mkdir(parents=True, exist_ok=True)
            (store.root / "shared/cli/sessions.db").write_text("something else " * 100)
        assert slim.slim(store, now=now) is None
        assert slim.status(store).startswith("Slimming is on:")
        assert not (store.root / slim.MARKER).exists()
        return
    database = history_db.create(store, version=21 if case == "newer schema" else 19)
    with sqlite3.connect(database) as connection:
        history_db.long_chat(connection, "idle", now - 10 * DAY)
    assert slim.slim(store, now=now) is None
    assert len(history_db.nodes(database, "idle")) == 14
    # That did not count as the day's run: once the format is the verified one, it runs.
    with sqlite3.connect(database) as connection:
        connection.execute("DELETE FROM refinery_schema_history")
        connection.execute("INSERT INTO refinery_schema_history (version) VALUES (20)")
    assert slim.slim(store, now=now).chats == 1


@pytest.mark.parametrize(
    "case", ["no head", "head row missing", "hidden", "odd name", "odd summary link"]
)
def test_slim_skips_a_chat_it_does_not_understand(store: Store, case: str) -> None:
    now = time.time()
    database = history_db.create(store)
    name = "../odd" if case == "odd name" else "odd"
    with sqlite3.connect(database) as connection:
        history_db.long_chat(connection, name, now - 10 * DAY)
        history_db.long_chat(connection, "fine", now - 10 * DAY)
        if case == "no head":
            connection.execute("UPDATE sessions SET main_chain_id = NULL WHERE id = ?", (name,))
        elif case == "head row missing":
            connection.execute("UPDATE sessions SET main_chain_id = 99 WHERE id = ?", (name,))
        elif case == "hidden":
            connection.execute("UPDATE sessions SET hidden = 1 WHERE id = ?", (name,))
        elif case == "odd summary link":
            connection.execute(
                "UPDATE message_nodes SET metadata = ? WHERE session_id = ? AND node_id = 21",
                ('{"summarized_from": "three"}', name),
            )

    assert slim.slim(store, now=now).chats == 1
    assert len(history_db.nodes(database, name)) == 14
    assert len(history_db.nodes(database, "fine")) == 9


def test_slim_follows_every_summary_and_survives_a_broken_link(store: Store) -> None:
    now = time.time()
    database = history_db.create(store)
    with sqlite3.connect(database) as connection:
        history_db.chat(connection, "twice", last_used=now - 10 * DAY, head=22)
        history_db.row(connection, "twice", 0, None, "user", "the very start")
        history_db.row(connection, "twice", 1, 0, "assistant", "dropped branch")
        history_db.row(connection, "twice", 10, None, "system", "first summary", summarized_from=0)
        history_db.row(connection, "twice", 11, 10, "user", "the middle")
        # A summary whose earlier chain is already gone, and one that points back at itself.
        history_db.row(
            connection, "twice", 20, None, "system", "second summary", summarized_from=11
        )
        history_db.row(connection, "twice", 21, 20, "system", "lost summary", summarized_from=77)
        history_db.row(connection, "twice", 22, 21, "system", "loop", summarized_from=22)

    assert slim.slim(store, now=now) == Slimmed(chats=1, rows=1, images=0, tool_calls=0, skipped=0)
    assert history_db.nodes(database, "twice") == [0, 10, 11, 20, 21, 22]


def test_slim_leaves_a_chat_for_another_day_when_the_database_is_busy(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = time.time()
    database = history_db.create(store)
    with sqlite3.connect(database) as connection:
        history_db.long_chat(connection, "idle", now - 10 * DAY)
    monkeypatch.setattr(slim, "BUSY_TIMEOUT", 0.05)
    writer = sqlite3.connect(database, isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    try:
        assert slim.slim(store, now=now) == Slimmed(
            chats=0, rows=0, images=0, tool_calls=0, skipped=1
        )
    finally:
        writer.execute("ROLLBACK")
        writer.close()
    assert len(history_db.nodes(database, "idle")) == 14

    assert slim.slim(store, now=now + DAY).chats == 1


def test_slim_changes_a_chat_completely_or_not_at_all(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = time.time()
    database = history_db.create(store)
    with sqlite3.connect(database) as connection:
        history_db.long_chat(connection, "idle", now - 10 * DAY)
        # Not JSON: the step that removes pictures fails after the rows were deleted.
        connection.execute(
            "INSERT INTO message_nodes (session_id, node_id, parent_node_id, chat_message,"
            " created_at) VALUES ('idle', 25, 24, 'not json', 1)"
        )
        connection.execute("UPDATE sessions SET main_chain_id = 25 WHERE id = 'idle'")
        # The chat after it is still slimmed.
        history_db.long_chat(connection, "next", now - 9 * DAY)

    assert slim.slim(store, now=now) == Slimmed(chats=1, rows=5, images=1, tool_calls=2, skipped=1)
    assert len(history_db.nodes(database, "idle")) == 15
    assert len(history_db.nodes(database, "next")) == 9
    with sqlite3.connect(database) as connection:
        idle = "WHERE session_id = 'idle'"
        assert connection.execute(f"SELECT count(*) FROM subagent_heads {idle}").fetchone() == (1,)
        assert connection.execute(f"SELECT count(*) FROM tool_call_state {idle}").fetchone() == (4,)


def test_slim_is_off_until_the_user_turns_it_on(store: Store, capsys) -> None:
    from devin_switch import cli, handoff

    now = time.time()
    database = history_db.create(store)
    with sqlite3.connect(database) as connection:
        history_db.long_chat(connection, "idle", now - 10 * DAY)
    settings = store.root / "settings.json"
    for off in (None, "not json", "[]", '{"slim_chats": "yes"}', '{"slim_chats": false}'):
        settings.unlink(missing_ok=True)
        if off is not None:
            settings.write_text(off)
        assert slim.slim(store, now=now) is None
    assert len(history_db.nodes(database, "idle")) == 14
    settings.unlink()
    handoff.set_auto_switch(store, False)

    assert cli.execute(cli.parser().parse_args(["slim-chats"]), store) == 0
    assert "off" in capsys.readouterr().out
    assert cli.execute(cli.parser().parse_args(["slim-chats", "on"]), store) == 0
    assert "Slimming is on:" in capsys.readouterr().out
    # The other settings stay, and being off earlier did not use up the day's run.
    assert json.loads(settings.read_text()) == {"auto_switch": False, "slim_chats": True}
    assert slim.slim(store, now=now).chats == 1

    assert cli.execute(cli.parser().parse_args(["slim-chats", "off"]), store) == 0
    assert "off" in capsys.readouterr().out
    assert json.loads(settings.read_text()) == {"auto_switch": False, "slim_chats": False}
    assert slim.slim(store, now=now + DAY) is None


def test_slim_status_says_when_the_native_changed_its_history_format(store: Store) -> None:
    assert slim.status(store).startswith("Slimming is on:")
    history_db.create(store, version=21)
    assert "paused" in slim.status(store) and "format 21" in slim.status(store)


def test_slim_runs_in_one_process_at_a_time(store: Store) -> None:
    now = time.time()
    database = history_db.create(store)
    with sqlite3.connect(database) as connection:
        history_db.long_chat(connection, "idle", now - 10 * DAY)
    with store.lock(slim.LOCK):
        assert slim.slim(store, now=now) is None
    assert len(history_db.nodes(database, "idle")) == 14
    # The window that lost the race did not use up the day's run.
    assert slim.slim(store, now=now).chats == 1


def test_slim_keeps_what_kept_rows_still_refer_to(store: Store) -> None:
    now = time.time()
    database = history_db.create(store)
    with sqlite3.connect(database) as connection:
        history_db.chat(connection, "chat", last_used=now - 10 * DAY, head=2)
        history_db.row(connection, "chat", 0, None, "user", "question")
        # A tool call nothing answered yet, and an answer whose id was saved as a number.
        calls = [history_db.tool_call("unanswered")]
        history_db.row(connection, "chat", 1, 0, "assistant", "working", tool_calls=calls)
        history_db.row(connection, "chat", 2, 1, "tool", "done", tool_call_id=5)
        for call in ("unanswered", "5", "orphan"):
            history_db.tool_state(connection, "chat", call)
        # A subagent head that points into the chain the chat shows.
        connection.execute("INSERT INTO subagent_heads VALUES ('chat', 'agent-1', 1, 1)")
        # A chat with nothing to remove is not counted as slimmed.
        history_db.chat(connection, "clean", last_used=now - 10 * DAY, head=0)
        history_db.row(connection, "clean", 0, None, "user", "only this")

    assert slim.slim(store, now=now) == Slimmed(chats=1, rows=0, images=0, tool_calls=1, skipped=0)
    with sqlite3.connect(database) as connection:
        states = connection.execute(
            "SELECT tool_call_id FROM tool_call_state ORDER BY 1"
        ).fetchall()
        heads = connection.execute("SELECT agent_id, chain_node_id FROM subagent_heads").fetchall()
    assert states == [("5",), ("unanswered",)]
    assert heads == [("agent-1", 1)]


@pytest.mark.parametrize("change", ["used", "head moved", "hidden"])
def test_slim_leaves_a_chat_that_changed_after_it_was_listed(
    store: Store, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    now = time.time()
    database = history_db.create(store)
    with sqlite3.connect(database) as connection:
        history_db.long_chat(connection, "idle", now - 10 * DAY)
    slim_idle = slim.slim_idle
    statement = {
        "used": "UPDATE sessions SET last_activity_at = last_activity_at + 1",
        "head moved": "UPDATE sessions SET main_chain_id = 23",
        "hidden": "UPDATE sessions SET hidden = 1",
    }[change]

    def changed_meanwhile(connection, *arguments):
        with sqlite3.connect(database) as other:
            other.execute(statement)
        return slim_idle(connection, *arguments)

    monkeypatch.setattr(slim, "slim_idle", changed_meanwhile)

    assert slim.slim(store, now=now) == Slimmed(chats=0, rows=0, images=0, tool_calls=0, skipped=0)
    assert len(history_db.nodes(database, "idle")) == 14


def test_slim_leaves_chats_whole_when_their_lock_cannot_be_probed(store: Store) -> None:
    now = time.time()
    database = history_db.create(store)
    with sqlite3.connect(database) as connection:
        history_db.long_chat(connection, "idle", now - 10 * DAY)
    (store.root / "shared/cli/session_locks").write_text("not a folder")

    assert slim.slim(store, now=now) == Slimmed(chats=0, rows=0, images=0, tool_calls=0, skipped=1)
    assert len(history_db.nodes(database, "idle")) == 14
