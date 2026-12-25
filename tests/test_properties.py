# Properties the command guard and the shell reader hold for any command line;
# random lines come from a fixed seed so that a failure repeats.
import json
import random
from pathlib import Path

import pytest

from francis.command_guard import judge
from francis.command_line.shell import read
from judging import DATA, command_decision

POLICY = DATA / "policy.toml"

_WRAPPERS = [
    "bash -c '{}'",
    "eval '{}'",
    "echo $({})",
    "env {}",
    "sudo {}",
    "nohup {}",
    "time {}",
    "timeout 5 {}",
    "command {}",
    "exec {}",
    "true && {}",
    "false || {}",
    "X=1 {}",
    "{} &",
    "({})",
    "{{ {}; }}",
    "if true; then {}; fi",
    "for i in 1; do {}; done",
    "cd /tmp && {}",
    "nice -n 5 {}",
]

_UNQUOTED = ["sudo {}", "echo $({})", "true && {}", "X=1 {}"]

# Wrappers that only group a command: as outer wrappers they would add no case.
_GROUPING = {"{} &", "({})", "{{ {}; }}"}


@pytest.mark.parametrize(
    "line",
    [
        *(wrapper.format("git push") for wrapper in _WRAPPERS),
        *(
            outer.format(inner.format("git push"))
            for outer in _WRAPPERS
            if outer not in _GROUPING
            for inner in _UNQUOTED
        ),
        '"git" push',
        "'git' push",
        "\\git push",
        "g''it push",
        "/usr/bin/git push",
    ],
)
def test_denied_command_stays_denied(line: str) -> None:
    judgment = judge(POLICY, line, Path("/"))
    assert judgment is not None and judgment[0] == "deny", (line, judgment)


# Allows the commands of _COVERED and the programs of _WRAPPERS that run no other
# command.
_ALLOWED_WHOLE = ["ls", "cat", "echo", "true", "false", "cd"]
ALLOW_POLICY = (
    "".join(f'[{name}.allow]\n"*" = {{}}\n' for name in _ALLOWED_WHOLE)
    + """
[git.deny]
push = {}

[git.allow]
status = {}
"""
)

# _UNCOVERED includes near misses: another program named ls and an ls that writes a
# file.
_COVERED = ["git status", "ls -la", "cat x"]
_UNCOVERED = ["rm -rf x", "curl x", "./ls", "PATH=. ls", "ls > f", "git log"]


@pytest.fixture(scope="module")
def allow_policy(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("policy") / "policy.toml"
    path.write_text(ALLOW_POLICY)
    return path


# Never allowed: an upper-case variable set on the line may change the program run,
# and a policy cannot allow a program that runs another.
_NEVER_ALLOWED = {
    "X=1 {}", "env {}", "sudo {}", "nohup {}", "time {}", "timeout 5 {}",
    "command {}", "exec {}", "nice -n 5 {}",
}  # fmt: skip


# Control: the guard allows each wrapper but those of _NEVER_ALLOWED around a covered
# command, so that the uncovered command is what keeps each line from being allowed.
@pytest.mark.parametrize("wrapper", _WRAPPERS)
def test_uncovered_command_is_never_allowed(allow_policy: Path, wrapper: str) -> None:
    for covered in _COVERED:
        judgment = judge(allow_policy, wrapper.format(covered), Path("/"))
        allowed = judgment is not None and judgment[0] == "allow"
        assert allowed != (wrapper in _NEVER_ALLOWED), (wrapper, judgment)
    generator = random.Random(wrapper)
    for uncovered in _UNCOVERED:
        wrapped = wrapper.format(uncovered)
        before, after = generator.sample(_COVERED, 2)
        lines = [wrapped, f"{before}; {wrapped}", f"{before} && {wrapped} | {after}"]
        for line in lines:
            judgment = judge(allow_policy, line, Path("/"))
            assert judgment is None or judgment[0] != "allow", (line, judgment)


# A denied command among covered ones keeps the line denied, however it is
# wrapped.
@pytest.mark.parametrize("wrapper", _WRAPPERS)
def test_denial_among_covered_commands_wins(allow_policy: Path, wrapper: str) -> None:
    for line in [
        f"git status; {wrapper.format('git push')}",
        wrapper.format("ls && git push"),
        f"{wrapper.format('ls')} | {wrapper.format('git push')}",
    ]:
        judgment = judge(allow_policy, line, Path("/"))
        assert judgment is not None and judgment[0] == "deny", (line, judgment)


# A rule of each kind, as (tool, table, subcommand, rule).
_RULE_KINDS = [
    ("git", "deny", "push", "{}"),
    ("git", "deny", "branch", '{ with_args = ["-D"] }'),
    ("git", "deny", "stash", '{ all_but = ["list", "show"] }'),
    ("git", "deny", "merge", '{ without_args = ["--abort"] }'),
    ("git", "deny", "tag", "{ with_operands = true }"),
    ("git", "deny", "notes", '{ only = ["remove"] }'),
    (
        "gh",
        "deny",
        "api",
        '{ with_args = ["-X"], without_values = { "-X" = ["GET"] } }',
    ),
]


def _policy_text(rules: list[tuple[str, str, str, str]]) -> str:
    tables: dict[tuple[str, str], dict[str, list[str]]] = {}
    for tool, table, subcommand, rule in rules:
        tables.setdefault((tool, table), {}).setdefault(subcommand, []).append(rule)
    return 'unknown = "ask"\n' + "".join(
        f"[{tool}.{table}]\n"
        + "".join(f'"{key}" = [{", ".join(given)}]\n' for key, given in keys.items())
        for (tool, table), keys in tables.items()
    )


_RULE_KINDS_POLICY = _policy_text(_RULE_KINDS)
_DENIED_BY_EACH_KIND = [
    "git push origin main",
    "git branch -D feature",
    "git stash drop",
    "git merge topic",
    "git tag v1",
    "git notes remove",
    "gh api -X POST repos/o/r",
]

# Values a word known only at run time may take: each word the policy names, one it
# does not, no word, and two words.
_STAND_INS = [
    "git", "gh", "push", "branch", "-D", "stash", "list", "show", "merge",
    "--abort", "tag", "notes", "remove", "api", "-X", "GET", "zz", "", "zz yy",
]  # fmt: skip


# Where the stand-ins disagree, the policy's unknown = "ask" decides.
@pytest.mark.parametrize("line", _DENIED_BY_EACH_KIND)
def test_unknown_word_is_judged_as_what_it_may_be(policy: Path, line: str) -> None:
    policy.write_text(_RULE_KINDS_POLICY)
    assert command_decision(line, Path("/")) == "deny", line
    words = line.split()
    shapes = [
        *([*words[:index], "{}", *words[index + 1 :]] for index in range(len(words))),
        *([*words[:index], "{}", *words[index:]] for index in range(len(words) + 1)),
    ]
    for shape in shapes:
        pattern = " ".join(shape)
        stood_in = {
            command_decision(pattern.format(stand_in), Path("/"))
            for stand_in in _STAND_INS
        }
        expected = (
            "deny"
            if stood_in == {"deny"}
            else "silent"
            if stood_in == {"silent"}
            else "ask"
        )
        unknown = pattern.format("$unset_variable")
        found = command_decision(unknown, Path("/"))
        assert found == expected, (unknown, stood_in)


# Rules to add in each table: on subcommands _RULE_KINDS names, on one it does not
# (zz), on any (*), and on shove, an alias of push in test_added_rule_never_loosens.
_ADDED_RULES = [
    (tool, table, subcommand, rule)
    for tool, subcommand in [
        *(("git", name) for name in ["push", "branch", "zz", "*", "shove"]),
        ("gh", "api"),
    ]
    for table in ["deny", "ask", "allow"]
    for rule in ["{}", '{ with_args = ["--force"] }', '{ only = ["list"] }']
]


def test_added_rule_never_loosens(policy: Path) -> None:
    lines = [*_DENIED_BY_EACH_KIND, "git -c alias.shove=push shove"]
    for added in _ADDED_RULES:
        policy.write_text(_policy_text([*_RULE_KINDS, added]))
        for line in lines:
            assert command_decision(line, Path("/")) == "deny", (added, line)


# The blank appears three times to weight it: it separates the other tokens.
_TOKENS = [
    "git", "push", "echo", "x", "'", '"', "$", "`", "(", ")", "{", "}", ";",
    "&&", "|", "<", ">", "<<", "EOF", "\\", "\n", " ", " ", " ", "$'\\x70'",
    "${x}", "$x", "*", "~", "#", "=", "x=1", "eval", "bash", "-c", "$(", "\\\n",
    "{a,b}", "{1..3}", "<(", "<<<", "for", "do", "done", "while", "read",
]  # fmt: skip


# x holds a value with a blank, so that a line reading $x splits it into words.
def test_reading_never_fails() -> None:
    generator = random.Random(0)
    for _ in range(3000):
        line = "".join(generator.choices(_TOKENS, k=generator.randint(1, 30)))
        try:
            read(line, Path("/"), {"x": "a b"})
        except Exception as error:  # noqa: BLE001
            pytest.fail(f"reading {line!r} raised {error!r}")


def test_words_are_read_as_bash_reads_them() -> None:
    recorded = json.loads((DATA / "bash-words.json").read_text())
    for case in recorded["cases"]:
        line, expected = case["line"], case["words"]
        commands = [found.words for found in read(line, Path("/"), {}).commands]
        assert commands[-1][3:] == expected, (line, commands[-1][3:], expected)
