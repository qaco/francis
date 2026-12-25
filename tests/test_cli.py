# The francis command line, and the Claude Code adapter that reads the events and
# answers them; the guards' decisions are tested on their cores elsewhere.
import subprocess
from pathlib import Path
from typing import Any

import pytest

from francis.claude.protocol import BLOCK
from francis.commands import FAILED
from judging import COMMAND_GUARD_DECISIONS, EM
from runner import FRANCIS, answer, decision, judgment, run, run_process


@pytest.mark.parametrize(
    ("arguments", "wrong"),
    [
        ([], "francis: no such command"),
        (["claude"], "francis claude: no such command"),
        (["unknown", "command-guard"], "francis unknown command-guard: no such"),
        (["claude", "unknown"], "francis claude unknown: no such command"),
        (["claude", "command-guard"], "francis claude command-guard: expects POLICY"),
    ],
    ids=["nothing", "no-hook", "unknown-agent", "unknown-hook", "missing-path"],
)
def test_wrong_arguments_print_the_usage(arguments: list[str], wrong: str) -> None:
    result = subprocess.run(
        [str(FRANCIS), *arguments], capture_output=True, text=True, check=False
    )
    assert result.returncode == 2, f"francis ran: {result}"
    first, _, rest = result.stderr.partition("\n")
    assert wrong in first, result.stderr
    assert "francis claude command-guard POLICY" in rest, result.stderr


@pytest.mark.parametrize(
    ("hook", "expected"),
    [
        ("command-guard", BLOCK),
        ("emacs-lock-guard", BLOCK),
        ("text-guard", BLOCK),
        ("bash-write-check", FAILED),
    ],
)
def test_failure_blocks_a_guard_but_not_an_observer(hook: str, expected: int) -> None:
    result = run_process(hook, "not a tool input")
    assert result.returncode == expected, result


def test_observer_given_a_stray_path_lets_the_call_through() -> None:
    result = subprocess.run(
        [str(FRANCIS), "claude", "bash-write-check", "rules", "stray"],
        input="{}",
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == FAILED, f"francis ran: {result}"


@pytest.mark.parametrize("hook", ["command-guard", "bash-write-check"])
def test_bash_guard_lets_another_tool_through(hook: str) -> None:
    event = {
        "tool_use_id": "t1",
        "hook_event_name": "PreToolUse",
        "tool_name": "Write",
        "tool_input": {"file_path": "a.txt", "content": "git push"},
    }
    result = run_process(hook, event)
    assert (result.returncode, result.stdout) == (0, ""), result


@pytest.mark.parametrize(
    ("policy_text", "command", "expected", "named"), COMMAND_GUARD_DECISIONS
)
def test_command_guard_answers_each_decision(
    policy: Path, policy_text: str, command: str, expected: str, named: str
) -> None:
    policy.write_text(policy_text)
    found, reason = judgment("command-guard", "Bash", {"command": command})
    assert found == expected and named in reason, (found, reason)


# a.txt is relative, so the guard finds its lock only from the event's cwd.
def test_emacs_lock_guard_judges_a_command(tmp_path: Path) -> None:
    _refused_input("emacs-lock-guard", tmp_path)
    tool_input = {"command": "rm a.txt"}
    found = decision("emacs-lock-guard", "Bash", tool_input, cwd=tmp_path)
    assert found == "deny", tool_input


# Monitor runs its command in the same shell as Bash.
@pytest.mark.parametrize(
    ("hook", "command"),
    [("command-guard", "git commit -m x"), ("emacs-lock-guard", "rm a.txt")],
)
def test_guard_judges_the_command_monitor_runs(
    hook: str, command: str, tmp_path: Path
) -> None:
    _refused_input(hook, tmp_path)
    tool_input = {"command": command, "description": "d"}
    assert decision(hook, "Monitor", tool_input, cwd=tmp_path) == "deny", tool_input


# A Monitor given a WebSocket instead of a command runs nothing.
def test_monitor_of_a_websocket_passes() -> None:
    tool_input = {"ws": {"url": "wss://example.com"}, "description": "d"}
    assert decision("command-guard", "Monitor", tool_input) == "silent", tool_input


def test_malformed_command_blocks() -> None:
    tool_input = {"script": "ls"}
    assert decision("command-guard", "Bash", tool_input) == "block", tool_input


@pytest.mark.parametrize(
    "policy_text", ["[git.deny", None], ids=["malformed", "missing"]
)
def test_unreadable_policy_blocks(policy: Path, policy_text: str | None) -> None:
    if policy_text is not None:
        policy.write_text(policy_text)
    found, error = judgment("command-guard", "Bash", {"command": "git status"})
    assert found == "block" and str(policy) in error, (found, error)
    assert error.startswith("francis claude command-guard failed:"), error


@pytest.mark.parametrize("cwd", [{}, {"cwd": None}], ids=["missing", "null"])
def test_event_without_cwd_is_judged(cwd: dict[str, None]) -> None:
    event = {"tool_name": "Bash", "tool_input": {"command": "git push"}} | cwd
    result = run("command-guard", event)
    assert answer("command-guard", result)[0] == "deny", result


# A tool input that hook refuses; for the Emacs lock guard, it also creates
# directory/a.txt and an Emacs lock on it.
def _refused_input(hook: str, directory: Path) -> dict[str, Any]:
    if hook == "command-guard":
        return {"command": "git commit -m x"}
    elif hook == "text-guard":
        return {"file_path": str(directory / "a.md"), "content": f"a {EM} b"}
    else:
        (directory / "a.txt").write_text("")
        (directory / ".#a.txt").symlink_to("user@host.1")
        return {"file_path": str(directory / "a.txt"), "content": ""}


# Latin-1 cannot encode the em dash that the text guard's reason quotes.
def test_answer_is_written_in_utf8(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHONIOENCODING", "latin-1")
    event = {
        "cwd": str(tmp_path),
        "hook_event_name": "PreToolUse",
        "tool_name": "Write",
        "tool_input": _refused_input("text-guard", tmp_path),
    }
    found, reason = answer("text-guard", run_process("text-guard", event))
    assert found == "deny" and EM in reason, reason


# The event also holds fields Claude Code sends that the guards must ignore.
@pytest.mark.parametrize("hook", ["command-guard", "text-guard", "emacs-lock-guard"])
def test_guard_refuses_in_a_process_of_its_own(hook: str, tmp_path: Path) -> None:
    tool_name = "Bash" if hook == "command-guard" else "Write"
    event = {
        "session_id": "test",
        "transcript_path": "/dev/null",
        "permission_mode": "default",
        "cwd": str(tmp_path),
        "hook_event_name": "PreToolUse",
        "tool_name": tool_name,
        "tool_input": _refused_input(hook, tmp_path),
    }
    result = run_process(hook, event)
    assert answer(hook, result)[0] == "deny", result
