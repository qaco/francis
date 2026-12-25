# `francis check` and `francis claude check-settings` on configurations the tests write.
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from judging import command_decision
from runner import FRANCIS


def check(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(FRANCIS), *arguments], capture_output=True, text=True, check=False
    )


_POLICY_RULES = """
[git.deny]
push = {}

[git.ask]
branch = { with_args = ["-D"] }
"""


# The guard also loads a policy that holds examples.
def test_policy_whose_examples_hold(policy: Path) -> None:
    examples = '[git.examples]\ndeny = ["git push"]\nask = ["git branch -D b"]\n'
    examples += 'silent = ["git branch b", "ls"]\n'
    policy.write_text(_POLICY_RULES + examples)
    result = check("check", "policy", str(policy))
    assert result.returncode == 0, result.stderr
    decision = command_decision("git push")
    assert decision == "deny", decision


@pytest.mark.parametrize(
    ("example", "report"),
    [
        ('deny = ["git branch -D b"]', "`git branch -D b`: expected deny, got ask"),
        (
            'silent = ["git push"]',
            "`git push`: expected silent, got deny: The user's policy denies",
        ),
        ('allow = ["ls"]', "`ls`: expected allow, got silent"),
    ],
)
def test_policy_whose_example_fails(policy: Path, example: str, report: str) -> None:
    policy.write_text(f"{_POLICY_RULES}\n[git.examples]\n{example}\n")
    result = check("check", "policy", str(policy))
    assert result.returncode == 1, result
    assert report in result.stderr, result.stderr


# With the alias, `git p` would be a denied push; unaliased, it is unknown and silent.
def test_policy_examples_ignore_the_machine_aliases(
    policy: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "gitconfig"
    config.write_text("[alias]\n\tp = push\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    policy.write_text(f'{_POLICY_RULES}\n[git.examples]\nsilent = ["git p"]\n')
    result = check("check", "policy", str(policy))
    assert result.returncode == 0, result.stderr


# The check keeps git from the machine's configuration without changing the variables
# the guard compares the line's own with.
def test_policy_example_setting_a_git_variable(
    policy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GIT_CONFIG_NOSYSTEM")
    examples = '[git.examples]\nask = ["GIT_CONFIG_NOSYSTEM=1 git x"]\n'
    policy.write_text(f'unsupported = "ask"\n{_POLICY_RULES}\n{examples}')
    result = check("check", "policy", str(policy))
    assert result.returncode == 0, result.stderr


# An allow rule on a program that runs another, as a wrapper, xargs, a shell or trap
# does, is not applied.
@pytest.mark.parametrize("program", ["timeout", "xargs", "bash", "trap"])
def test_policy_allowing_a_wrapper_fails(policy: Path, program: str) -> None:
    policy.write_text(f'[{program}.allow]\n"*" = {{}}\n')
    result = check("check", "policy", str(policy))
    assert result.returncode == 1, result
    assert f"allow rules on {program}" in result.stderr, result.stderr


# A command line gives a subcommand as one word: a rule on "git push" in [git.deny]
# applies to no `git push`.
def test_policy_naming_a_subcommand_with_a_blank_fails(policy: Path) -> None:
    policy.write_text('[git.deny]\n"git push" = {}\n')
    result = check("check", "policy", str(policy))
    assert result.returncode == 1, result
    assert "[git.deny] `git push`" in result.stderr, result.stderr


def test_policy_with_unknown_decision_fails(policy: Path) -> None:
    policy.write_text('[git.examples]\nrefuse = ["git push"]\n')
    result = check("check", "policy", str(policy))
    assert result.returncode == 1, result
    assert f"while reading {policy}" in result.stderr, result.stderr


def _rules_directory(directory: Path, rules: dict[str, str]) -> Path:
    (directory / "rules").mkdir(parents=True)
    (directory / "languages.toml").write_text('python = [".py"]\nprose = [".md"]\n')
    (directory / "comments.yml").write_text("python:\n  kind: comment\n")
    for name, rule in rules.items():
        (directory / "rules" / name).write_text(rule)
    return directory


_ASSERT_RULE = """language: python
message: 'an assert'
rule: {kind: assert_statement}
"""
_TODO_RULE = """language: comment
message: 'a TODO'
regex: 'TODO'
"""


# Each rule judges its examples alone, so a valid example of one may break another.
def test_rules_whose_examples_hold(tmp_path: Path) -> None:
    assert_examples = 'invalid: ["assert x"]\nvalid: ["x = 1  # TODO"]\n'
    todo_examples = "invalid: [{file: a.py, text: '# TODO'}]\n"
    todo_examples += (
        "valid: [{file: a.md, text: '# TODO'}, {file: a.py, text: 'assert x'}]\n"
    )
    directory = _rules_directory(
        tmp_path,
        {
            "assert.yml": _ASSERT_RULE + assert_examples,
            "todo.yml": _TODO_RULE + todo_examples,
        },
    )
    result = check("check", "rules", str(directory))
    assert result.returncode == 0, result.stderr


# A text alone is judged as a file of the rule's language; the language of a
# comment rule matches no file.
@pytest.mark.parametrize(
    ("rule", "report"),
    [
        (
            _ASSERT_RULE + 'valid: ["assert x"]\n',
            "valid example 'assert x' in example.py is reported",
        ),
        (
            _ASSERT_RULE + 'invalid: ["x = 1"]\n',
            "invalid example 'x = 1' in example.py is not reported",
        ),
        (
            _TODO_RULE + 'invalid: ["# TODO"]\n',
            "invalid example '# TODO' is not a mapping of a file and a text",
        ),
        (
            _ASSERT_RULE + "invalid: [{file: a.py}]\n",
            "invalid example {'file': 'a.py'} is not a text, nor a mapping",
        ),
    ],
    ids=["valid-reported", "invalid-not-reported", "comment-text-alone", "no-text"],
)
def test_rules_whose_example_fails(tmp_path: Path, rule: str, report: str) -> None:
    directory = _rules_directory(tmp_path, {"rule.yml": rule})
    result = check("check", "rules", str(directory))
    assert result.returncode == 1, result
    assert f"rule.yml: {report}" in result.stderr, result.stderr


_EDITING = "Edit|Write|MultiEdit|NotebookEdit"


def settings(registrations: list[tuple[str, str, str]]) -> dict[str, Any]:
    hooks: dict[str, list[dict[str, Any]]] = {}
    for event, matcher, command in registrations:
        handler = {"type": "command", "command": command, "timeout": 5}
        if command.endswith("|| exit 2"):
            handler["onFailure"] = "block"
        hooks.setdefault(event, []).append({"matcher": matcher, "hooks": [handler]})
    return {"hooks": hooks}


def _observer(hook: str) -> str:
    return f"~/.venv/bin/francis claude {hook} ~/config"


# Claude Code blocks a call on exit status 2, so this blocks it if francis cannot start.
def guard(hook: str) -> str:
    return f"{_observer(hook)} || exit 2"


_COMPLETE = [
    ("PreToolUse", "Bash|Monitor", guard("command-guard")),
    ("PreToolUse", "Bash|Monitor", guard("emacs-lock-guard")),
    ("PreToolUse", "Bash", _observer("bash-write-check")),
    ("PreToolUse", _EDITING, guard("emacs-lock-guard")),
    ("PreToolUse", _EDITING, guard("text-guard")),
    ("PostToolUse", "Bash", _observer("bash-write-check")),
    (
        "PostToolUseFailure",
        "Bash",
        _observer("bash-write-check"),
    ),
]


def _check_settings(
    tmp_path: Path,
    registrations: list[tuple[str, str, str]],
    extra: dict[str, Any] | None = None,
) -> subprocess.CompletedProcess[str]:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(settings(registrations) | (extra or {})))
    return check("claude", "check-settings", str(path))


def test_complete_settings_pass(tmp_path: Path) -> None:
    result = _check_settings(tmp_path, _COMPLETE)
    assert result.returncode == 0, result.stderr


# A word francis does not read, as an escape of $'...', runs none of its hooks.
def test_hook_holding_a_word_francis_does_not_read(tmp_path: Path) -> None:
    bell = ("Notification", "", "printf $'\\a'")
    result = _check_settings(tmp_path, [*_COMPLETE, bell])
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("changed", "report"),
    [
        (
            ("PreToolUse", "Edit|Write", guard("text-guard")),
            "text-guard does not run on PreToolUse of MultiEdit",
        ),
        (
            ("PreToolUse", "Bash", guard("command-guard")),
            "command-guard does not run on PreToolUse of Monitor",
        ),
        (
            ("PreToolUse", "Bash", "~/.venv/bin/francis claude command-guard ~/p"),
            "Make it exit with 2 when francis cannot start",
        ),
        (
            (
                "PreToolUse",
                "Bash",
                '"$FRANCIS_DIRECTORY"/francis claude command-guard ~/p',
            ),
            "command-guard lets the call through when francis cannot start",
        ),
        (
            ("PostToolUse", "Bash", guard("bash-write-check")),
            "Make it exit with another status than 2",
        ),
        (
            ("PreToolUse", "Bash", guard("comand-guard")),
            "francis has no hook comand-guard",
        ),
    ],
    ids=[
        "tool-missed",
        "shell-tool-missed",
        "guard-lets-through",
        "guard-through-a-variable-lets-through",
        "observer-blocks",
        "unknown-hook",
    ],
)
def test_settings_failing_a_hook(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    changed: tuple[str, str, str],
    report: str,
) -> None:
    # A real francis behind the variable: the check must replace it, not run it.
    monkeypatch.setenv("FRANCIS_DIRECTORY", str(FRANCIS.parent))
    # Replace the registration of the changed hook on the same event.
    hook = changed[2].split()[2]
    registrations = [
        registration
        for registration in _COMPLETE
        if not (registration[0] == changed[0] and f" {hook} " in f"{registration[2]} ")
    ]
    result = _check_settings(tmp_path, [*registrations, changed])
    assert result.returncode == 1, result
    assert report in result.stderr, result.stderr


@pytest.mark.parametrize(
    ("hook", "key", "value", "report"),
    [
        ("command-guard", "timeout", None, "command-guard on PreToolUse has no"),
        ("command-guard", "onFailure", None, "command-guard on PreToolUse lets"),
        ("bash-write-check", "onFailure", "block", "bash-write-check on PreToolUse"),
        ("command-guard", "async", True, "command-guard on PreToolUse runs in the"),
        ("command-guard", "asyncRewake", True, "command-guard on PreToolUse runs in"),
        ("text-guard", "if", "Edit(*.md)", "text-guard on PreToolUse runs only on"),
    ],
    ids=[
        "no-timeout",
        "guard-continues",
        "observer-blocks",
        "async",
        "async-rewake",
        "condition",
    ],
)
def test_handler_failing_a_hook(
    tmp_path: Path, hook: str, key: str, value: object, report: str
) -> None:
    written = settings(_COMPLETE)
    for group in written["hooks"]["PreToolUse"]:
        handler = group["hooks"][0]
        if f" {hook} " in handler["command"]:
            group["hooks"] = [
                {k: v for k, v in (handler | {key: value}).items() if v is not None}
            ]
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(written))
    result = check("claude", "check-settings", str(path))
    assert result.returncode == 1 and report in result.stderr, result.stderr


# In exec form, the francis command and its arguments are apart.
def test_hook_in_exec_form_is_read(tmp_path: Path) -> None:
    written = settings(_COMPLETE)
    for group in written["hooks"]["PreToolUse"]:
        if " text-guard " in group["hooks"][0]["command"]:
            group["matcher"] = "Write"
            group["hooks"][0] |= {
                "command": "~/.venv/bin/francis",
                "args": ["claude", "text-guard", "~/config"],
            }
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(written))
    result = check("claude", "check-settings", str(path))
    report = "text-guard does not run on PreToolUse of Edit"
    assert result.returncode == 1 and report in result.stderr, result.stderr


def test_settings_disabling_all_hooks(tmp_path: Path) -> None:
    result = _check_settings(tmp_path, _COMPLETE, {"disableAllHooks": True})
    assert result.returncode == 1, result
    assert "disableAllHooks" in result.stderr, result.stderr


# Read as Claude Code reads a matcher; see `_selects` in claude/check_settings.py.
@pytest.mark.parametrize(
    ("matcher", "passes"),
    [
        ("*", True),
        ("Edit, Write, MultiEdit, NotebookEdit", True),
        ("Edit.*|Write", True),
        ("Edit|Write", False),
        ("(?i)edit|write|multiedit|notebookedit", False),
        ("Edit[|Write", False),
    ],
)
def test_matcher_of_the_editing_tools(
    tmp_path: Path, matcher: str, passes: bool
) -> None:
    registrations = [
        (event, matcher if registered == _EDITING else registered, command)
        for event, registered, command in _COMPLETE
    ]
    result = _check_settings(tmp_path, registrations)
    assert (result.returncode == 0) == passes, result.stderr
