import json
import os
import re
import sqlite3
import stat
import subprocess
import time
import uuid
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from devin_switch import tool_folders
from devin_switch.native import Native
from devin_switch.store import (
    NATIVE_FOLDER,
    Account,
    Store,
    SwitchError,
    private_directory,
    write_json,
)


@dataclass(frozen=True)
class Run:
    id: str
    account: str
    project: str
    kind: str
    started_at: float
    session_id: str | None = None
    ended_at: float | None = None


def history(store: Store) -> list[dict]:
    database = store.root / "shared/cli/sessions.db"
    if not database.exists():
        return []
    try:
        with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=1) as connection:
            connection.row_factory = sqlite3.Row
            return [
                dict(row)
                for row in connection.execute(
                    "SELECT id, title, working_directory AS project, last_activity_at "
                    "FROM sessions WHERE hidden = 0 ORDER BY last_activity_at DESC, id"
                )
            ]
    except sqlite3.Error as exc:
        raise SwitchError(
            "Conversation history is unavailable. Check the native CLI and retry."
        ) from exc


def process_started(pid: int) -> str | None:
    result = subprocess.run(
        ("/bin/ps", "-p", str(pid), "-o", "lstart=,stat="),
        capture_output=True,
        text=True,
        timeout=2,
        env={**os.environ, "LC_ALL": "C", "TZ": "UTC"},
    )
    fields = result.stdout.split()
    if len(fields) != 6 or fields[-1].startswith("Z"):
        return None
    return " ".join(fields[:5])


def record_process(store: Store, run_id: str, pid: int, *, role: str) -> None:
    directory = store.root / "runtime"
    private_directory(directory)
    write_json(
        directory / f"{run_id}.json",
        {"pid": pid, "started": process_started(pid), "role": role},
    )


def active(store: Store, run: Run) -> bool:
    if not store.locked(f"run-{run.id}.lock"):
        return False
    try:
        process = json.loads((store.root / "runtime" / f"{run.id}.json").read_text())
        if (
            type(process["pid"]) is int
            and process["pid"] > 1
            and process["role"] in ("wrapper", "native")
        ):
            if process["role"] == "wrapper":
                return run.ended_at is None
            return (
                isinstance(process["started"], str)
                and process_started(process["pid"]) == process["started"]
            )
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        pass
    return run.ended_at is None


def runs(store: Store) -> list[dict]:
    directory = store.root / "runs"
    if not directory.exists():
        return []
    result = []
    for path in directory.glob("*.json"):
        try:
            run = Run(**json.loads(path.read_text()))
            if (
                run.id != path.stem
                or len(run.id) != 32
                or not all(c in "0123456789abcdef" for c in run.id)
            ):
                continue
            result.append({**asdict(run), "active": active(store, run)})
        except (OSError, ValueError, TypeError):
            continue
    return sorted(result, key=lambda run: run["started_at"])


class ChatMissing(SwitchError):
    pass


class ChatHeld(SwitchError):
    def __init__(self, message: str, pid: int | None = None):
        super().__init__(message)
        self.pid = pid


def holder(chat: dict, running: list[dict]) -> dict | None:
    return next(
        (
            run
            for run in running
            if run["active"] and run["kind"] == "chat" and run["session_id"] == chat["id"]
        ),
        None,
    )


def run_pid(store: Store, run_id: str) -> int | None:
    try:
        pid = json.loads((store.root / "runtime" / f"{run_id}.json").read_text())["pid"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return pid if type(pid) is int else None


PRUNE_AGE = 7 * 24 * 3600
PRUNE_INTERVAL = 24 * 3600
# `<name>.<identity>.bin`: the identity is the start of the digest the native stores inside.
CACHE_COPY = re.compile(r".+\.[0-9a-f]{16}\.bin")


def prune(store: Store, *, now: float | None = None) -> int:
    """Delete the bookkeeping of launches that finished over a week ago, at most once a day.

    Every chat open scans all launch records, and they were never removed. Only inactive runs
    go, with their PID stamp, lock and lifecycle files; chats, history and the chats' saved
    logins (`acp/sessions`) are never touched.
    """
    now = time.time() if now is None else now
    if not store.due("runs-pruned.json", PRUNE_INTERVAL, now):
        return 0
    removed = 0
    for run in runs(store):
        finished = run["ended_at"] or run["started_at"]
        controller = f"acp-controller-{run['id']}.lock"
        if run["active"] or now - finished < PRUNE_AGE or store.locked(controller):
            continue
        for path in (
            store.root / "runs" / f"{run['id']}.json",
            store.root / "runtime" / f"{run['id']}.json",
            store.root / f"run-{run['id']}.lock",
            store.root / controller,
            store.root / "acp" / "lifecycle" / f"{run['id']}.json",
            store.root / "acp" / "requests" / f"{run['id']}.json",
        ):
            path.unlink(missing_ok=True)
        removed += 1
    return removed


def prune_logs(store: Store, *, now: float | None = None) -> int:
    """Delete native CLI log files not written to for a week, at most once a day.

    Every native writes its own log file and none was ever removed. A running native keeps
    writing, so its file stays fresh. Only regular files directly inside `shared/cli/logs`
    go: history, session locks, transcripts and plugins beside it are never touched.
    """
    now = time.time() if now is None else now
    if not store.due("logs-pruned.json", PRUNE_INTERVAL, now):
        return 0
    folder = store.root / "shared" / "cli" / "logs"
    if not folder.is_dir():
        return 0
    removed = 0
    for path in folder.iterdir():
        if path.is_symlink() or not path.is_file() or now - path.stat().st_mtime < PRUNE_AGE:
            continue
        path.unlink()
        removed += 1
    return removed


def stale_copy(path: Path, now: float) -> bool:
    """Whether this is a regular file named like a cache copy and not written for a week."""
    if not CACHE_COPY.fullmatch(path.name):
        return False
    try:
        info = path.lstat()
    except FileNotFoundError:
        # Gone since the listing: its native replaced it, or another window's upkeep ran.
        return False
    return stat.S_ISREG(info.st_mode) and now - info.st_mtime >= PRUNE_AGE


def prune_cache(store: Store, *, now: float | None = None) -> int:
    """Delete native cache copies not written for a week, at most once a day.

    The native keeps what it fetched (model list, user status, team settings, ...) in a
    login's `cache/devin/cli` as `<name>.<identity>.bin`, and the identity covers the API
    server address. Every relayed native is told its relay's own loopback address, so each
    chat start writes copies no later native can read, and none was ever removed. Only
    regular files with such a name directly in that folder go, and only in logins nothing
    runs on: a login in use waits for a later run.
    """
    now = time.time() if now is None else now
    if not store.due("cache-pruned.json", PRUNE_INTERVAL, now):
        return 0
    stale: dict[str, list[Path]] = {}
    for base in tool_folders.logins(store):
        folder = base / "cache" / NATIVE_FOLDER / "cli"
        # A link on the way there would delete outside this login.
        if folder.resolve() != base.resolve() / "cache" / NATIVE_FOLDER / "cli":
            continue
        try:
            copies = [path for path in tool_folders.entries(folder) if stale_copy(path, now)]
        except OSError:
            continue  # A folder that cannot be listed: the other logins are still pruned.
        if copies:
            stale[base.name] = copies
    # Asked only when something is stale; unknown processes count as every login in use.
    running = tool_folders.running_logins(store) if stale else set()
    if running is None:
        return 0
    removed = 0
    for name, copies in stale.items():
        if name in running or store.in_use(name):
            continue
        for path in copies:
            try:
                path.unlink()
            except OSError:
                continue  # Gone meanwhile, or it cannot be removed: the rest still goes.
            removed += 1
    return removed


def resume_blocker(chat: dict, running: list[dict]) -> str | None:
    if holder(chat, running):
        return "This chat already has an open CLI launch. Close it before resuming again."
    return None


def overview(store: Store) -> dict:
    running = runs(store)
    try:
        chats = history(store)
        error = None
    except SwitchError as exc:
        chats, error = [], str(exc)
    for chat in chats:
        launches = [run for run in running if run["session_id"] == chat["id"]]
        chat["account"] = launches[-1]["account"] if launches else None
        chat["active"] = any(run["active"] for run in launches)
        chat["resume_blocked"] = resume_blocker(chat, running)
    return {"runs": running, "sessions": chats, "history_error": error}


def available(store: Store, session_id: str) -> dict:
    """A saved chat no other launch holds; GUI natives load it from any folder."""
    chat = next((chat for chat in history(store) if chat["id"] == session_id), None)
    if chat is None:
        raise ChatMissing(
            "This conversation is no longer in shared history. Refresh and choose another."
        )
    running = runs(store)
    if blocker := resume_blocker(chat, running):
        raise ChatHeld(blocker, run_pid(store, holder(chat, running)["id"]))
    return chat


def resumable(store: Store, session_id: str) -> dict:
    chat = available(store, session_id)
    if not Path(chat["project"]).is_dir():
        raise SwitchError("This conversation's project folder no longer exists.")
    return chat


def resume_arguments(
    store: Store, arguments: tuple[str, ...], project: Path
) -> tuple[tuple[str, ...], str | None]:
    arguments = list(arguments)
    session_id = None
    index = 0
    while index < len(arguments):
        value = arguments[index]
        if value == "--":
            break
        if value in ("-p", "--print", "--export"):
            if index + 1 < len(arguments) and not arguments[index + 1].startswith("-"):
                index += 1
        elif value in ("--continue", "-c"):
            chat = next((chat for chat in history(store) if chat["project"] == str(project)), None)
            if chat is None:
                raise SwitchError("No conversation in this folder yet. Choose Start new first.")
            session_id = chat["id"]
            arguments[index : index + 1] = ["--resume", session_id]
            index += 1
        elif value in ("--resume", "-r"):
            if index + 1 >= len(arguments) or arguments[index + 1].startswith("-"):
                raise SwitchError(
                    "Choose an exact conversation with ds sessions, then use --resume ID."
                )
            index += 1
            session_id = arguments[index]
        elif value.startswith("--resume="):
            session_id = value.split("=", 1)[1]
            if not session_id:
                raise SwitchError("Choose an exact conversation with --resume ID.")
        elif value.startswith("-r") and len(value) > 2:
            session_id = value[2:]
        elif value in (
            "--model",
            "--config",
            "--permission-mode",
            "--prompt-file",
            "--respect-workspace-trust",
        ):
            index += 1
        index += 1
    if session_id:
        chat = resumable(store, session_id)
        if chat["project"] != str(project):
            raise SwitchError(
                "Open this conversation from its original project folder or use the app."
            )
    return tuple(arguments), session_id


def own_config(arguments: tuple[str, ...]) -> bool:
    """Whether the arguments name the user's own CLI config: such a launch is left as it is."""
    for value in arguments:
        if value == "--":
            break
        if value.partition("=")[0] == "--config":
            return True
    return False


def adopt(store: Store, run_id: str, account: Account) -> None:
    """Record that a live run now uses another login; the caller holds the store lock."""
    path = store.root / "runs" / f"{run_id}.json"
    write_json(path, {**json.loads(path.read_text()), "account": account.name})


@contextmanager
def managed(
    native: Native,
    name: str | None,
    arguments: tuple[str, ...],
    *,
    kind: str = "chat",
    can_handoff: bool = False,
) -> Iterator[tuple[Native, Account, tuple[str, ...]]]:
    store = native.store
    with ExitStack() as stack:
        with store.lock(timeout=5):
            account = store.account(name) if name else store.selected()
            exclusive = kind == "login" or arguments[:1] == ("auth",)
            account_fd = stack.enter_context(store.account_lock(account, shared=not exclusive))
        if kind != "login":
            # A network call that can take seconds: only the account lock is held for it.
            native.require_login(account)
        with store.lock(timeout=5):
            project = Path.cwd().resolve()
            session_id = None
            if kind == "chat":
                arguments, session_id = resume_arguments(store, arguments, project)
            run = Run(uuid.uuid4().hex, account.name, str(project), kind, time.time(), session_id)
            run_fd = stack.enter_context(store.lock(f"run-{run.id}.lock"))
            directory = store.root / "runs"
            private_directory(directory)
            record_process(store, run.id, os.getpid(), role="wrapper")
            write_json(directory / f"{run.id}.json", asdict(run))
        try:
            runner = replace(
                native,
                lock_fds=(account_fd, run_fd),
                run_id=run.id if can_handoff else None,
                launch_id=run.id,
                relays=kind == "chat" and not own_config(arguments),
            )
            yield runner, account, arguments
        finally:
            path = directory / f"{run.id}.json"
            try:
                # Its relay may have moved the run to another login meanwhile.
                saved = json.loads(path.read_text())
            except (OSError, ValueError):
                saved = asdict(run)
            write_json(path, {**saved, "ended_at": time.time()})
