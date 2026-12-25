# Runs a Claude Code hook through the francis command and reads its answer.
import contextlib
import io
import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

from francis import cli, run_caches
from francis.claude.hooks import HOOKS
from francis.claude.protocol import BLOCK
from judging import OUTSIDE_ANY_TREE, configuration

FRANCIS = Path(sys.executable).parent / "francis"


def _arguments(hook: str) -> list[str]:
    paths = [configuration(name) for name in HOOKS[hook].command.paths]
    return [str(FRANCIS), "claude", hook, *paths]


def run_process(hook: str, event: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        _arguments(hook),
        input=json.dumps(event),
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


def run(hook: str, event: object) -> subprocess.CompletedProcess[str]:
    return run_command(_arguments(hook), json.dumps(event))


# The francis command line arguments run on text in the test's own process, which
# spares starting one per case. The caches of francis start empty, as in a new
# process, since a test may change the disk or a configuration between two runs.
def run_command(arguments: list[str], text: str) -> subprocess.CompletedProcess[str]:
    run_caches.clear()
    stdin = io.TextIOWrapper(io.BytesIO(text.encode()), encoding="utf-8")
    output = io.BytesIO()
    stdout, stderr = io.TextIOWrapper(output, encoding="utf-8"), io.StringIO()
    with (
        mock.patch.object(sys, "argv", arguments),
        mock.patch.object(sys, "stdin", stdin),
        contextlib.redirect_stdout(stdout),
        contextlib.redirect_stderr(stderr),
    ):
        try:
            cli.main()
        except SystemExit as exit_:
            status = exit_.code
        else:
            raise AssertionError(f"francis ran {arguments} without exiting")
    assert isinstance(status, int | None), f"{arguments} exited with {status!r}"
    stdout.flush()
    return subprocess.CompletedProcess(
        arguments, status or 0, output.getvalue().decode(), stderr.getvalue()
    )


def decision(
    hook: str, tool_name: str, tool_input: object, cwd: Path = OUTSIDE_ANY_TREE
) -> str:
    return judgment(hook, tool_name, tool_input, cwd)[0]


def judgment(
    hook: str, tool_name: str, tool_input: object, cwd: Path = OUTSIDE_ANY_TREE
) -> tuple[str, str]:
    event = {"tool_name": tool_name, "tool_input": tool_input, "cwd": str(cwd)}
    return answer(hook, run(hook, event))


def answer(hook: str, result: subprocess.CompletedProcess[str]) -> tuple[str, str]:
    if result.returncode == BLOCK:
        return "block", result.stderr
    output = _hook_output(hook, result)
    if output is None:
        return "silent", ""
    return output["permissionDecision"], output["permissionDecisionReason"]


def added_context(
    hook: str, event_name: str, result: subprocess.CompletedProcess[str]
) -> str | None:
    output = _hook_output(hook, result)
    if output is None:
        return None
    assert output["hookEventName"] == event_name, output
    return output["additionalContext"]


def _hook_output(
    hook: str, result: subprocess.CompletedProcess[str]
) -> dict[str, str] | None:
    assert result.returncode == 0, (
        f"{hook} failed with status {result.returncode}: {result.stderr}"
    )
    if not result.stdout.strip():
        return None
    output: dict[str, str] = json.loads(result.stdout)["hookSpecificOutput"]
    return output
