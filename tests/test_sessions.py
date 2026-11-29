import json
import os
import select
import sqlite3
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

import pytest

from devin_switch import cli, desktop
from devin_switch.native import Native
from devin_switch.store import Store, SwitchError


def seed_history(store: Store, project: Path) -> None:
    with sqlite3.connect(store.root / "shared/cli/sessions.db") as connection:
        connection.execute(
            "CREATE TABLE sessions (id TEXT, title TEXT, working_directory TEXT, "
            "created_at INTEGER, last_activity_at INTEGER, hidden INTEGER DEFAULT 0)"
        )
        connection.executemany(
            "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, 0)",
            [
                ("first-chat", "First task", str(project), 1, 2),
                ("second-chat", "Second task", str(project), 3, 4),
            ],
        )


def test_running_chat_does_not_lock_default_or_other_launches(
    signed_in: Native, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store = signed_in.store
    store.select(store.accounts()[0])
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "find_binary", lambda: signed_in.binary)
    monkeypatch.setattr(desktop, "find_binary", lambda: signed_in.binary)
    calls = []

    def interactive(self, account, arguments):
        calls.append(account.name)
        state = desktop.snapshot(store)
        running = [run for run in state["runs"] if run["active"]]
        assert len(running) == len(calls)
        assert running[0]["account"] == "ansuman-1"
        if len(calls) == 1:
            desktop.action(store, {"action": "select", "account": "ansuman-2"})
            desktop.action(store, {"action": "add", "account": "unused"})
            assert cli.execute(cli.parser().parse_args(["run"]), store) == 0
        return 0

    monkeypatch.setattr(Native, "interactive", interactive)
    assert cli.execute(cli.parser().parse_args(["run"]), store) == 0
    assert calls == ["ansuman-1", "ansuman-2"]
    assert store.selected().name == "ansuman-2"
    assert not any(run["active"] for run in desktop.snapshot(store)["runs"])


def test_same_account_can_run_two_repositories(
    signed_in: Native, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(cli, "find_binary", lambda: signed_in.binary)
    project = tmp_path / "other repo"
    project.mkdir()
    calls = []

    def interactive(self, account, arguments):
        calls.append(str(Path.cwd()))
        if len(calls) == 1:
            with monkeypatch.context() as context:
                context.chdir(project)
                assert (
                    cli.execute(
                        cli.parser().parse_args(["run", "--account", account.name]), self.store
                    )
                    == 0
                )
        return 0

    monkeypatch.setattr(Native, "interactive", interactive)
    assert (
        cli.execute(cli.parser().parse_args(["run", "--account", "ansuman-1"]), signed_in.store)
        == 0
    )
    assert len(calls) == 2 and calls[0] != calls[1]


def test_remove_requires_confirmation_and_preserves_shared_history(
    signed_in: Native, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store = signed_in.store
    seed_history(store, tmp_path)
    first, second = store.accounts()
    store.select(first)
    monkeypatch.setattr(desktop, "find_binary", lambda: signed_in.binary)
    with pytest.raises(SwitchError, match="Confirm"):
        desktop.action(store, {"action": "remove", "account": first.name})
    assert store.credentials(first).exists()
    desktop.action(store, {"action": "remove", "account": first.name, "confirmed": "true"})
    assert not store.directory(first.name).exists()
    assert store.credentials(second).exists()
    assert not (store.root / "selected").exists()
    assert len(desktop.snapshot(store)["sessions"]) == 2


def test_removal_and_rename_refuse_account_in_use(
    signed_in: Native, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "find_binary", lambda: signed_in.binary)

    def interactive(self, account, arguments):
        with pytest.raises(SwitchError, match="in use"):
            desktop.action(
                self.store, {"action": "remove", "account": account.name, "confirmed": "true"}
            )
        with self.store.lock(), pytest.raises(SwitchError, match="in use"):
            self.store.rename(account, "renamed")
        return 0

    monkeypatch.setattr(Native, "interactive", interactive)
    assert (
        cli.execute(cli.parser().parse_args(["run", "--account", "ansuman-1"]), signed_in.store)
        == 0
    )
    assert signed_in.store.credentials(signed_in.store.accounts()[0]).exists()


def test_live_gui_run_can_adopt_another_login_without_schema_change(
    signed_in: Native, tmp_path: Path
) -> None:
    from devin_switch import acp_state, sessions

    store = signed_in.store
    first, second = store.accounts()
    lease = acp_state.Lease(signed_in, first, tmp_path, None, chat=True)
    try:
        before = json.loads(lease.path.read_text())
        lease.adopt(second)
        after = json.loads(lease.path.read_text())
        assert set(after) == set(before)
        assert after == {**before, "account": second.name}
        for account in (first, second):
            with pytest.raises(SwitchError, match="in use"):
                desktop.action(
                    store, {"action": "remove", "account": account.name, "confirmed": "true"}
                )
        assert [run["account"] for run in sessions.runs(store)] == [second.name]
    finally:
        lease.close(ended=True)
    store.remove(second)


def test_exact_resume_uses_history_directory_and_rejects_duplicate(
    signed_in: Native, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store = signed_in.store
    seed_history(store, tmp_path)
    store.select(store.accounts()[0])
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "find_binary", lambda: signed_in.binary)
    monkeypatch.setattr(desktop, "find_binary", lambda: signed_in.binary)
    request = {"action": "resume_session", "account": "ansuman-2", "session": "first-chat"}
    reply = desktop.action(store, request)
    launcher = Path(reply["launcher"]).read_text()
    assert "--resume first-chat" in launcher
    assert "--continue" not in launcher
    assert store.selected().name == "ansuman-1"

    def interactive(self, account, arguments):
        assert arguments == ("--resume", "first-chat")
        state = desktop.snapshot(store)
        chat = next(chat for chat in state["sessions"] if chat["id"] == "first-chat")
        assert chat["active"] and chat["account"] == "ansuman-2"
        with pytest.raises(SwitchError, match="open"):
            desktop.action(store, request)
        return 0

    monkeypatch.setattr(Native, "interactive", interactive)
    assert (
        cli.execute(
            cli.parser().parse_args(
                ["run", "--account", "ansuman-2", "--", "--resume", "first-chat"]
            ),
            store,
        )
        == 0
    )
    assert not any(run["active"] for run in desktop.snapshot(store)["runs"])


def test_new_chat_allows_distinct_resume_and_new_launch(
    signed_in: Native, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seed_history(signed_in.store, tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "find_binary", lambda: signed_in.binary)
    monkeypatch.setattr(desktop, "find_binary", lambda: signed_in.binary)

    def interactive(self, account, arguments):
        assert desktop.action(
            self.store,
            {"action": "resume_session", "account": account.name, "session": "first-chat"},
        )["launcher"]
        assert desktop.action(
            self.store, {"action": "start", "account": account.name, "project": str(tmp_path)}
        )["launcher"]
        return 0

    monkeypatch.setattr(Native, "interactive", interactive)
    assert (
        cli.execute(cli.parser().parse_args(["run", "--account", "ansuman-1"]), signed_in.store)
        == 0
    )


def test_failed_run_releases_locks_and_hides_arguments(
    signed_in: Native, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "find_binary", lambda: signed_in.binary)

    def fail(*args):
        raise OSError("test failure")

    monkeypatch.setattr(Native, "interactive", fail)
    with pytest.raises(OSError):
        cli.execute(
            cli.parser().parse_args(["run", "--account", "ansuman-1", "--", "-p", "secret-prompt"]),
            signed_in.store,
        )
    state = desktop.snapshot(signed_in.store)
    assert not any(run["active"] for run in state["runs"])
    assert "secret-prompt" not in json.dumps(state)
    with signed_in.store.lock():
        signed_in.store.remove(signed_in.store.accounts()[0])


def test_inherited_session_database_cannot_escape_switch(native: Native, monkeypatch):
    monkeypatch.setenv("CHISEL_SESSION_DB", "/other/history.db")
    environment = native.environment(native.store.accounts()[0])
    assert environment["CHISEL_SESSION_DB"] == str(native.store.root / "shared/cli/sessions.db")


def test_separate_processes_share_account_without_blocking_manager(
    signed_in: Native, tmp_path: Path
):
    binary = tmp_path / "holding-cli"
    binary.write_text(
        "#!/usr/bin/env python3\n"
        "import sys\n"
        "if sys.argv[1:] == ['auth', 'status']:\n"
        "    print('Logged in as test@example.invalid')\n"
        "else:\n"
        "    print('ready', flush=True)\n"
        "    sys.stdin.read()\n"
    )
    binary.chmod(0o700)
    environment = {**os.environ, "DS_BINARY": str(binary)}
    store = signed_in.store
    with ExitStack() as stack:
        processes = []
        for _ in range(2):
            process = stack.enter_context(
                subprocess.Popen(
                    (sys.executable, "-m", "devin_switch.cli", "run", "--account", "ansuman-1"),
                    env=environment,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            )
            processes.append(process)
            assert select.select([process.stdout], [], [], 5)[0], "Runner did not become ready"
            assert process.stdout.readline() == b"ready\n"
        state = desktop.snapshot(store)
        assert len([run for run in state["runs"] if run["active"]]) == 2
        with store.lock():
            store.select(store.account("ansuman-2"))
            with pytest.raises(SwitchError, match="in use"):
                store.remove(store.account("ansuman-1"))
        for process in processes:
            process.communicate(timeout=5)
            assert process.returncode == 0
    assert not any(run["active"] for run in desktop.snapshot(store)["runs"])


def test_child_retains_lease_after_parent_closes_its_copy(store: Store):
    account = store.accounts()[0]
    with store.account_lock(account, shared=True) as descriptor:
        child = subprocess.Popen(
            (sys.executable, "-c", "import sys; sys.stdin.read()"),
            stdin=subprocess.PIPE,
            pass_fds=(descriptor,),
        )
    try:
        with pytest.raises(SwitchError, match="in use"), store.account_lock(account):
            pytest.fail("The child still owns its copy of the account lease")
    finally:
        child.communicate(timeout=5)
    with store.account_lock(account):
        pass


def test_history_read_failure_keeps_open_run_visible(
    signed_in: Native, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(cli, "find_binary", lambda: signed_in.binary)

    def interactive(self, account, arguments):
        (self.store.root / "shared/cli/sessions.db").write_text("not sqlite")
        state = desktop.snapshot(self.store)
        assert len([run for run in state["runs"] if run["active"]]) == 1
        assert state["history_error"] and not state["sessions"]
        return 0

    monkeypatch.setattr(Native, "interactive", interactive)
    assert (
        cli.execute(cli.parser().parse_args(["run", "--account", "ansuman-1"]), signed_in.store)
        == 0
    )


@pytest.mark.parametrize(
    "arguments", [("--continue",), ("-c",), ("--resume=second-chat",), ("-rsecond-chat",)]
)
def test_resume_flags_choose_exact_chat(signed_in: Native, tmp_path: Path, arguments):
    from devin_switch.sessions import resume_arguments

    seed_history(signed_in.store, tmp_path)
    forwarded, selected = resume_arguments(signed_in.store, arguments, tmp_path)
    assert selected == "second-chat"
    assert "--continue" not in forwarded and "-c" not in forwarded


def test_prompt_text_is_not_interpreted_as_resume_flag(signed_in: Native, tmp_path: Path):
    from devin_switch.sessions import resume_arguments

    for arguments in (
        ("--", "--continue"),
        ("-p", "explain --resume"),
        ("--print=--resume",),
        ("--model", "--continue"),
    ):
        assert resume_arguments(signed_in.store, arguments, tmp_path) == (arguments, None)


def test_print_mode_does_not_bypass_resume_guard(
    signed_in: Native, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from devin_switch.sessions import managed, resume_arguments

    seed_history(signed_in.store, tmp_path)
    monkeypatch.chdir(tmp_path)
    for arguments in (
        ("-p", "continue working", "--resume", "first-chat"),
        ("--print=hello", "-rfirst-chat"),
    ):
        assert resume_arguments(signed_in.store, arguments, tmp_path)[1] == "first-chat"
        with managed(signed_in, "ansuman-1", ("--resume", "first-chat"), kind="chat"):
            with (
                pytest.raises(SwitchError, match="open"),
                managed(signed_in, "ansuman-2", arguments),
            ):
                pytest.fail("A second process must not resume an open chat")


def test_profile_removal_never_follows_shared_or_external_links(store: Store, tmp_path: Path):
    account = store.accounts()[0]
    external = tmp_path / "external"
    external.mkdir()
    marker = external / "keep"
    marker.write_text("keep")
    (store.directory(account.name) / "linked").symlink_to(external, target_is_directory=True)
    shared_marker = store.root / "shared/cli/keep"
    shared_marker.write_text("keep")
    with store.lock():
        store.remove(account)
    assert marker.read_text() == shared_marker.read_text() == "keep"


def test_ended_legacy_launch_is_not_active_with_inherited_lock(store, tmp_path):
    from dataclasses import asdict

    from devin_switch import sessions
    from devin_switch.store import private_directory, write_json

    run = sessions.Run("a" * 32, "ansuman-1", str(tmp_path), "chat", 1, "first-chat", 2)
    private_directory(store.root / "runs")
    write_json(store.root / "runs" / f"{run.id}.json", asdict(run))
    with store.lock(f"run-{run.id}.lock"):
        assert not sessions.runs(store)[0]["active"]


@pytest.mark.parametrize("crash_wrapper", [False, True])
def test_cli_liveness_ignores_inherited_background_leases(signed_in, tmp_path, crash_wrapper):
    import signal
    import time

    from devin_switch import sessions

    binary = tmp_path / "background-cli"
    binary.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, subprocess, sys\n"
        "if sys.argv[1:] == ['auth', 'status']:\n"
        "    print('Logged in as offline@example.invalid')\n"
        "    sys.exit(0)\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], "
        "close_fds=False, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, "
        "stderr=subprocess.DEVNULL, start_new_session=True)\n"
        "print(json.dumps({'native': os.getpid(), 'background': child.pid}), flush=True)\n"
        "sys.stdin.read()\n"
    )
    binary.chmod(0o700)
    process = subprocess.Popen(
        (sys.executable, "-m", "devin_switch.cli", "run", "--account", "ansuman-1"),
        env={**os.environ, "DS_BINARY": str(binary)},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    pids = {}
    try:
        assert select.select([process.stdout], [], [], 5)[0]
        pids = json.loads(process.stdout.readline())
        run = sessions.runs(signed_in.store)[0]
        assert run["active"]
        if crash_wrapper:
            process.kill()
            process.wait(timeout=5)
            assert sessions.runs(signed_in.store)[0]["active"]
        process.stdin.close()
        deadline = time.monotonic() + 5
        while sessions.runs(signed_in.store)[0]["active"] and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not sessions.runs(signed_in.store)[0]["active"]
        assert signed_in.store.locked(f"run-{run['id']}.lock")
        os.kill(pids["background"], 0)
        if not crash_wrapper:
            assert process.wait(timeout=5) == 0
    finally:
        for pid in pids.values():
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)
        for stream in (process.stdin, process.stdout, process.stderr):
            stream.close()


def test_prune_removes_only_old_finished_launch_records(store, tmp_path):
    """Every chat open scans all launch records; old finished ones are only bookkeeping."""
    import uuid
    from dataclasses import asdict

    from devin_switch import sessions

    now = time.time()
    day = 24 * 3600
    root = store.root
    (root / "runs").mkdir(parents=True, exist_ok=True)

    def launch(started, ended, pid=999999):
        run = sessions.Run(
            uuid.uuid4().hex, "ansuman-1", str(tmp_path), "chat", started, "c", ended
        )
        (root / "runs" / f"{run.id}.json").write_text(json.dumps(asdict(run)))
        sessions.record_process(store, run.id, pid, role="native")
        for name in (f"run-{run.id}.lock", f"acp-controller-{run.id}.lock"):
            (root / name).touch()
        (root / "acp/lifecycle").mkdir(parents=True, exist_ok=True)
        (root / "acp/lifecycle" / f"{run.id}.json").write_text('"open"')
        return run.id

    old = launch(now - 9 * day, now - 8 * day)
    crashed = launch(now - 9 * day, None)  # killed before it could record its end
    recent = launch(now - 2 * day, now - day)
    binding = root / "acp/sessions/c.json"
    binding.parent.mkdir(parents=True)
    binding.write_text('{"session_id": "c", "account": "ansuman-1"}')
    with store.lock(f"run-{launch(now - 9 * day, None, os.getpid())}.lock"):
        live = [run["id"] for run in sessions.runs(store) if run["active"]]
        assert len(live) == 1
        assert sessions.prune(store, now=now) == 2
        remaining = {path.stem for path in (root / "runs").glob("*.json")}
        assert remaining == {recent, *live} and old not in remaining and crashed not in remaining
    for run_id in (old, crashed):
        assert not (root / "runtime" / f"{run_id}.json").exists()
        assert not (root / f"run-{run_id}.lock").exists()
        assert not (root / f"acp-controller-{run_id}.lock").exists()
        assert not (root / "acp/lifecycle" / f"{run_id}.json").exists()
    assert (root / f"run-{recent}.lock").exists() and binding.exists()
    # At most once a day, so it never repeats the scan on every window start.
    launch(now - 9 * day, now - 8 * day)
    assert sessions.prune(store, now=now + 3600) == 0
    # A day later: the new old launch and the one that was running before, now finished.
    assert sessions.prune(store, now=now + day + 1) == 2


def test_prune_logs_removes_only_native_logs_not_written_for_a_week(store, tmp_path):
    from devin_switch import sessions

    now = time.time()
    day = 24 * 3600
    cli_folder = store.root / "shared/cli"
    logs = cli_folder / "logs"
    # Nothing to do before any native has logged; that still counts as the day's run.
    assert not logs.exists()
    assert sessions.prune_logs(store, now=now - 2 * day) == 0
    assert not logs.exists()

    def aged(path, days, text="log"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        os.utime(path, (now - days * day, now - days * day))
        return path

    old = [aged(logs / "old-1.log", 8), aged(logs / "old-2.log", 7.001)]
    # A long-running native keeps writing its log, so it stays fresh.
    kept = [
        aged(logs / "running.log", 0),
        aged(logs / "recent.log", 6.999),
        aged(logs / "archive/old-nested.log", 30),
        aged(cli_folder / "sessions.db", 30, "history"),
        aged(cli_folder / "session_locks/chat.lock", 30),
        aged(cli_folder / "transcripts/chat.jsonl", 30, "transcript"),
        aged(cli_folder / "plugins/plugin.json", 30, "{}"),
        aged(store.root / "shared/summaries/old.md", 30),
    ]
    outside = aged(tmp_path / "outside.log", 30, "not a native log")
    (logs / "linked.log").symlink_to(outside)
    os.utime(logs / "archive", (now - 30 * day, now - 30 * day))

    assert sessions.prune_logs(store, now=now) == 2

    assert not any(path.exists() for path in old)
    assert all(path.exists() for path in kept)
    assert (logs / "linked.log").is_symlink() and outside.read_text() == "not a native log"
    assert (cli_folder / "sessions.db").read_text() == "history"
    # At most once a day.
    late = aged(logs / "old-3.log", 9)
    assert sessions.prune_logs(store, now=now + day - 1) == 0
    assert late.exists()
    assert sessions.prune_logs(store, now=now + day) == 2
    assert not late.exists() and not (logs / "recent.log").exists()
    assert (logs / "running.log").exists()
    # Launch records keep their own daily marker.
    assert json.loads((store.root / "logs-pruned.json").read_text()) == now + day
    assert not (store.root / "runs-pruned.json").exists()


def cache_copy(store: Store, login: str, name: str, days: float, now: float) -> Path:
    """A file in a login's native cache folder, last written `days` ago."""
    copy = store.root / "accounts" / login / "cache/devin/cli" / name
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_text("cached")
    os.utime(copy, (now - days * 24 * 3600,) * 2)
    return copy


def test_prune_cache_removes_only_native_cache_copies_not_written_for_a_week(store, tmp_path):
    from devin_switch import sessions

    now = float(int(time.time()))  # Whole seconds, so a copy can be exactly a week old.
    day = 24 * 3600
    # No native has cached anything yet; that still counts as the day's run.
    assert sessions.prune_cache(store, now=now - 2 * day) == 0

    def aged(path, days, text="kept"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        os.utime(path, (now - days * day,) * 2)
        return path

    first = store.directory("ansuman-1")
    cache = first / "cache/devin/cli"
    old = [
        cache_copy(store, "ansuman-1", "model_configs_v7.0123456789abcdef.bin", 8, now),
        # A schema version the native no longer writes goes the same way.
        cache_copy(store, "ansuman-1", "model_configs_v6.fedcba9876543210.bin", 40, now),
        cache_copy(store, "ansuman-1", "user_status.0123456789abcdef.bin", 7.001, now),
        cache_copy(store, "ansuman-1", "devin_deployment.0123456789abcdef.bin", 7, now),
        cache_copy(store, "ansuman-2", "team_settings.00000000000000aa.bin", 9, now),
    ]
    kept = [
        # Its native may still be running.
        cache_copy(store, "ansuman-1", "model_configs_v7.1111111111111111.bin", 6.999, now),
        cache_copy(store, "ansuman-1", "user_status.2222222222222222.bin", 0, now),
        # Not named `<name>.<16 hex>.bin`.
        cache_copy(store, "ansuman-1", "model_configs_v4.bin", 60, now),
        cache_copy(store, "ansuman-1", "user_status.0123456789abcde.bin", 60, now),
        cache_copy(store, "ansuman-1", "user_status.0123456789abcdeg.bin", 60, now),
        cache_copy(store, "ansuman-1", "user_status.0123456789abcdef0.bin", 60, now),
        cache_copy(store, "ansuman-1", ".0123456789abcdef.bin", 60, now),
        cache_copy(store, "ansuman-1", "user_status.0123456789abcdef.bin.part", 60, now),
        cache_copy(store, "ansuman-1", "0123456789abcdef.bin", 60, now),
        # Not directly in a login's `cache/devin/cli`.
        cache_copy(store, "ansuman-1", "tools/fd.0123456789abcdef.bin", 60, now),
        aged(cache.parent / "model_configs_v7.0123456789abcdef.bin", 60),
        aged(cache.parent / "telemetry_state.json", 60),
        aged(first / "cache/uv/wheel.0123456789abcdef.bin", 60),
        aged(first / "data/devin/credentials.toml", 60),
        aged(store.root / "shared/cli/model_configs_v7.0123456789abcdef.bin", 60),
        # Not a saved login.
        cache_copy(store, "stray", "user_status.0123456789abcdef.bin", 60, now),
    ]
    folder = cache / "team_settings.3333333333333333.bin"
    aged(folder / "inside", 60)
    os.utime(folder, (now - 60 * day,) * 2)
    outside = aged(tmp_path / "outside.bin", 60, "not a cache copy")
    link = cache / "user_status.4444444444444444.bin"
    link.symlink_to(outside)
    os.utime(link, (now - 60 * day,) * 2, follow_symlinks=False)

    assert sessions.prune_cache(store, now=now) == 5

    assert not any(path.exists() for path in old)
    assert all(path.exists() for path in kept)
    assert (folder / "inside").exists()
    assert link.is_symlink() and outside.read_text() == "not a cache copy"
    # At most once a day.
    late = cache_copy(store, "ansuman-2", "managed_plugins.5555555555555555.bin", 9, now)
    assert sessions.prune_cache(store, now=now + day - 1) == 0
    assert late.exists()
    assert sessions.prune_cache(store, now=now + day) == 2
    assert not late.exists() and not (cache / "model_configs_v7.1111111111111111.bin").exists()
    assert (cache / "user_status.2222222222222222.bin").exists()
    # Logs and launch records keep their own daily markers.
    assert json.loads((store.root / "cache-pruned.json").read_text()) == now + day
    assert not (store.root / "logs-pruned.json").exists()


def test_prune_cache_leaves_logins_in_use_for_a_later_run(store):
    from devin_switch import sessions

    with store.lock():
        store.add("ansuman-3", None)
    now = time.time()
    day = 24 * 3600
    name = "model_configs_v7.0123456789abcdef.bin"
    held, pointed_into, idle = (
        cache_copy(store, login, name, 8, now) for login in ("ansuman-1", "ansuman-2", "ansuman-3")
    )
    # A server that outlived its launch: it holds no lock, only the login's environment.
    # Not /bin/sleep: macOS hides the environment of Apple's own binaries from ps.
    survivor = subprocess.Popen(
        (sys.executable, "-c", "import time; time.sleep(60)"),
        env={**os.environ, "XDG_CACHE_HOME": str(store.root / "accounts/ansuman-2/cache")},
    )
    try:
        # A launch holds its login for as long as it, or a tool it started, runs.
        with store.account_lock(store.account("ansuman-1"), shared=True):
            assert sessions.prune_cache(store, now=now) == 1
        assert held.exists() and pointed_into.exists() and not idle.exists()
    finally:
        survivor.kill()
        survivor.wait()

    assert sessions.prune_cache(store, now=now + day) == 2
    assert not held.exists() and not pointed_into.exists()


def test_prune_cache_removes_nothing_while_running_processes_are_unknown(
    store, tmp_path, monkeypatch
):
    from devin_switch import sessions, tool_folders

    asked = tmp_path / "asked"
    monkeypatch.setattr(
        tool_folders, "PROCESSES", ("/bin/sh", "-c", f'echo asked >> "{asked}"; exit 1')
    )
    now = time.time()
    day = 24 * 3600
    fresh = cache_copy(store, "ansuman-1", "user_status.1111111111111111.bin", 1, now)
    # Nothing is stale: the processes are not even listed.
    assert sessions.prune_cache(store, now=now) == 0
    assert not asked.exists()

    stale = cache_copy(store, "ansuman-2", "user_status.2222222222222222.bin", 8, now)
    assert sessions.prune_cache(store, now=now + day) == 0
    assert stale.exists() and asked.read_text() == "asked\n"

    monkeypatch.undo()
    assert sessions.prune_cache(store, now=now + 2 * day) == 1
    assert not stale.exists() and fresh.exists()


def test_prune_cache_skips_a_copy_that_vanished_after_the_listing(store, monkeypatch):
    from devin_switch import sessions, tool_folders

    now = time.time()
    name = "model_configs_v7.0123456789abcdef.bin"
    copies = [cache_copy(store, login, name, 8, now) for login in ("ansuman-1", "ansuman-2")]
    listing = tool_folders.entries

    def with_a_vanished_copy(folder: Path) -> list[Path]:
        # Listed first, and removed by its native or another window's upkeep before the check.
        return [folder / "model_configs_v7.0000000000000000.bin", *listing(folder)]

    monkeypatch.setattr(tool_folders, "entries", with_a_vanished_copy)

    assert sessions.prune_cache(store, now=now) == 2
    assert not any(copy.exists() for copy in copies)


@pytest.mark.parametrize("mode", [0o000, 0o500], ids=["cannot be listed", "cannot be written"])
def test_prune_cache_still_prunes_the_logins_after_one_it_cannot_prune(store, mode):
    from devin_switch import sessions

    now = time.time()
    name = "model_configs_v7.0123456789abcdef.bin"
    stuck, pruned = (cache_copy(store, login, name, 8, now) for login in ("ansuman-1", "ansuman-2"))
    stuck.parent.chmod(mode)
    try:
        assert sessions.prune_cache(store, now=now) == 1
    finally:
        stuck.parent.chmod(0o700)
    assert stuck.exists() and not pruned.exists()


@pytest.mark.parametrize("linked", ["cache", "cache/devin", "cache/devin/cli"])
def test_prune_cache_never_follows_a_linked_cache_folder(store, tmp_path, linked):
    from devin_switch import sessions

    now = time.time()
    base = store.directory("ansuman-1")
    elsewhere = tmp_path / "elsewhere"
    inside = elsewhere / Path("cache/devin/cli").relative_to(linked)
    inside.mkdir(parents=True)
    (base / "cache").rmdir()
    (base / linked).parent.mkdir(parents=True, exist_ok=True)
    (base / linked).symlink_to(elsewhere)
    copy = cache_copy(store, "ansuman-1", "model_configs_v7.0123456789abcdef.bin", 60, now)
    assert copy.resolve().parent == inside.resolve()

    assert sessions.prune_cache(store, now=now) == 0
    assert copy.exists()


def test_distinct_saved_chats_can_resume_in_same_repository(signed_in, tmp_path, monkeypatch):
    from devin_switch import sessions

    seed_history(signed_in.store, tmp_path)
    monkeypatch.chdir(tmp_path)
    with sessions.managed(signed_in, "ansuman-1", ("--resume", "first-chat")):
        with sessions.managed(signed_in, "ansuman-2", ("--resume", "second-chat")):
            assert len([run for run in sessions.runs(signed_in.store) if run["active"]]) == 2
        with pytest.raises(SwitchError, match="open"):
            with sessions.managed(signed_in, "ansuman-2", ("--resume", "first-chat")):
                pytest.fail("Duplicate launch must be rejected")


def test_terminal_login_check_runs_without_the_store_lock(signed_in, tmp_path, monkeypatch):
    """`devin auth status` can take seconds; Desktop chats waiting for the lock failed after 5 s."""
    from devin_switch import sessions
    from devin_switch.native import Native

    monkeypatch.chdir(tmp_path)
    authenticated = Native.authenticated
    held = []

    def check(self, account):
        held.append(self.store.locked("lock"))
        return authenticated(self, account)

    monkeypatch.setattr(Native, "authenticated", check)
    with sessions.managed(signed_in, "ansuman-1", ()) as (_, account, _):
        assert account.name == "ansuman-1"
    assert held == [False]
    signed_in.store.credentials(signed_in.store.account("ansuman-2")).unlink()
    with pytest.raises(SwitchError, match="No saved login for 'ansuman-2'"):
        with sessions.managed(signed_in, "ansuman-2", ()):
            pytest.fail("A launch without a login must be rejected")
    assert not any(run["active"] for run in sessions.runs(signed_in.store))


@pytest.mark.parametrize(
    "stamp,expected", [("original-start", True), ("reused-pid", False), (None, False)]
)
def test_native_identity_not_inherited_lock_determines_liveness(
    store, tmp_path, monkeypatch, stamp, expected
):
    from devin_switch import sessions
    from devin_switch.store import write_json

    run = sessions.Run("b" * 32, "ansuman-1", str(tmp_path), "chat", 1, ended_at=2)
    monkeypatch.setattr(sessions, "process_started", lambda _: "original-start")
    sessions.record_process(store, run.id, os.getpid(), role="native")
    monkeypatch.setattr(sessions, "process_started", lambda _: stamp)
    with store.lock(f"run-{run.id}.lock"):
        assert sessions.active(store, run) is expected
        write_json(
            store.root / "runtime" / f"{run.id}.json", {"pid": os.getpid(), "role": "wrapper"}
        )
        assert not sessions.active(store, run)


def test_process_identity_is_independent_of_timezone(monkeypatch):
    from devin_switch.sessions import process_started

    original = process_started(os.getpid())
    assert original
    monkeypatch.setenv("TZ", "Pacific/Honolulu")
    assert process_started(os.getpid()) == original


def test_process_probe_does_not_count_zombies(monkeypatch):
    from devin_switch import sessions

    monkeypatch.setattr(
        sessions.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args, 0, "Thu Sep 17 00:00:00 2026 Z+\n"
        ),
    )
    assert sessions.process_started(12345) is None
