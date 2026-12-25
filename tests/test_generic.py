# The commands of the generic adapter, run on sample JSON requests.
import json
from pathlib import Path

import pytest

from francis.generic import protocol
from judging import COMMAND_GUARD_DECISIONS, DATA, EM, configuration, git
from runner import FRANCIS, run_command


# The decision and reason the command answers, or its exit status when it fails.
def _generic(command: str, paths: list[str], request: object) -> tuple[str, str] | int:
    arguments = [str(FRANCIS), "generic", command, *paths]
    result = run_command(arguments, json.dumps(request))
    if result.returncode != 0:
        return result.returncode
    found = json.loads(result.stdout)
    return found["decision"], found["reason"]


@pytest.mark.parametrize(
    ("policy_text", "command", "expected", "named"), COMMAND_GUARD_DECISIONS
)
def test_command_guard_answers_each_decision(
    policy: Path, policy_text: str, command: str, expected: str, named: str
) -> None:
    policy.write_text(policy_text)
    found = _generic("command-guard", [str(policy)], {"command": command})
    assert isinstance(found, tuple), found
    assert found[0] == expected and named in found[1], found


def test_command_runs_from_the_cwd(policy: Path, tmp_path: Path) -> None:
    policy.write_text("[git.deny]\npush = {}")
    git(Path(), "init", "-q", str(tmp_path))
    git(tmp_path, "config", "alias.send", "push")
    request = {"command": "git send", "cwd": str(tmp_path)}
    found = _generic("command-guard", [str(policy)], request)
    assert isinstance(found, tuple) and found[0] == "deny", found


@pytest.mark.parametrize(
    ("edit", "expected"),
    [
        ({"kind": "text", "text": f"a {EM} b"}, "deny"),
        ({"kind": "text", "text": "a - b"}, "silent"),
        (
            {
                "kind": "replacements",
                "replacements": [
                    {"old": "a", "new": f"a {EM} b", "all_occurrences": True}
                ],
            },
            "deny",
        ),
    ],
)
def test_text_guard_judges_each_edit(
    tmp_path: Path, edit: dict[str, object], expected: str
) -> None:
    (tmp_path / "a.md").write_text("a\n")
    request = {"path": "a.md", "cwd": str(tmp_path), "edit": edit}
    paths = [configuration("RULES"), configuration("POLICY")]
    found = _generic("text-guard", paths, request)
    assert isinstance(found, tuple) and found[0] == expected, found


# Python decodes a byte of a file name that is not UTF-8 as a lone surrogate.
def test_reason_naming_a_file_that_is_not_utf8(
    capsys: pytest.CaptureFixture[str],
) -> None:
    protocol.answer(("deny", "ca\udcff.txt is locked"))
    answered = capsys.readouterr().out
    assert json.loads(answered)["reason"] == "ca\\xff.txt is locked", answered


@pytest.mark.parametrize(
    ("command", "paths", "request_"),
    [
        ("command-guard", ["policy.toml"], {"script": "ls"}),
        (
            "text-guard",
            ["text-rules", "policy.toml"],
            {"path": "a.md", "edit": {"kind": "other"}},
        ),
        ("unknown", ["policy.toml"], {"command": "ls"}),
    ],
)
def test_failure_blocks(command: str, paths: list[str], request_: object) -> None:
    found = _generic(command, [str(DATA / path) for path in paths], request_)
    assert found == 1, found
