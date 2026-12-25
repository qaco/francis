# Allow rules and the policy file; in doubt, an allow rule does not cover a command.
from pathlib import Path

import pytest

from francis.command_line.programs import Program
from francis.command_line.programs import arguments as read_arguments
from francis.command_line.shell import read
from francis.command_policy import Arguments, Rule, load_policy


# Read the arguments after the second word of line, as if no option took a value;
# past_options, word_right_after and values are given, not read from line.
def arguments(
    line: str,
    *,
    past_options: list[str] | None = None,
    word_right_after: str | None = None,
    values: dict[str, list[str]] | None = None,
) -> Arguments:
    command = read(line, Path("/"), {}).commands[0]
    words = command.words
    return Arguments(
        past_options=past_options or [],
        word_right_after=word_right_after,
        options=frozenset(
            words[i]
            for i, is_operand in read_arguments(words, Program(), 2)
            if not is_operand
        ),
        values=values or {},
        rest=command.past(2),
    )


# without_args counts its options however spelled: grouped, abbreviated, past `--`.
@pytest.mark.parametrize(
    ("expected", "line"),
    [
        (True, "git push origin main"),
        (False, "git push --force"),
        (False, "git push -uf origin"),
        (False, "git push --forc"),
        (False, "git push --force=true"),
        (False, "git push origin -- --force"),
    ],
)
def test_without_args(expected: bool, line: str) -> None:
    rule = Rule(without_args=frozenset({"--force", "-f"}))
    given = arguments(line)
    assert rule.covers(given) == expected, line


# with_args counts an option as the rule spells it, given alone or with others: -lv
# gives -l and -v, not --list, and the abbreviation --lis is not --list either.
@pytest.mark.parametrize(
    ("expected", "line"),
    [
        (True, "git branch --list"),
        (False, "git branch -lv"),
        (False, "git branch --lis"),
        (False, "git branch feature"),
    ],
)
def test_with_args(expected: bool, line: str) -> None:
    rule = Rule(with_args=frozenset({"--list"}))
    given = arguments(line)
    assert rule.covers(given) == expected, line


# only lets a command through only if a single word may decide, and it is listed.
@pytest.mark.parametrize(
    ("expected", "past_options"),
    [
        (True, ["view"]),
        (False, ["merge"]),
        (False, ["o/r", "view"]),
        (False, ["view", "o/r"]),
        (False, []),
    ],
)
def test_only(expected: bool, past_options: list[str]) -> None:
    rule = Rule(only=frozenset({"view", "list"}))
    given = arguments("gh pr x", past_options=past_options)
    assert rule.covers(given) == expected, past_options


# all_but lets a command through only if a word that is not an option comes right after
# the subcommand and is not listed.
@pytest.mark.parametrize(
    ("expected", "line", "word_right_after"),
    [
        (True, "git stash list", "list"),
        (False, "git stash drop", "drop"),
        (False, "git stash -q drop", None),
        (False, "git stash", None),
    ],
)
def test_all_but(expected: bool, line: str, word_right_after: str | None) -> None:
    rule = Rule(all_but=frozenset({"drop", "clear"}))
    given = arguments(line, word_right_after=word_right_after)
    assert rule.covers(given) == expected, line


@pytest.mark.parametrize(
    ("expected", "line"),
    [(True, "docker tag a b"), (True, "docker tag -- -a"), (False, "docker tag -q")],
)
def test_with_operands(expected: bool, line: str) -> None:
    rule = Rule(with_operands=True)
    given = arguments(line)
    assert rule.covers(given) == expected, line


# `$x` may be any argument: only a rule that reads none still covers the command.
@pytest.mark.parametrize(
    ("expected", "rule"),
    [
        (True, Rule()),
        (False, Rule(without_args=frozenset({"--force"}))),
        (False, Rule(with_operands=True)),
    ],
)
def test_unknown_argument(expected: bool, rule: Rule) -> None:
    given = arguments("git push $x")
    assert rule.covers(given) == expected, rule


def test_allow_table(tmp_path: Path) -> None:
    path = tmp_path / "policy.toml"
    path.write_text('[ls.allow]\n"*" = {}\n[git.allow]\nStatus = {}\n')
    tools = load_policy(path).tools
    assert set(tools["ls"].allow) == {"*"}, tools
    assert set(tools["git"].allow) == {"status"}, tools


@pytest.mark.parametrize(
    ("key", "given", "expected"),
    [
        ("unknown", "", "silent"),
        ("unsupported", "", "silent"),
        ("unknown", 'unknown = "ask"', "ask"),
        ("unsupported", 'unsupported = "ask"', "ask"),
    ],
)
def test_fallback_keys(tmp_path: Path, key: str, given: str, expected: str) -> None:
    path = tmp_path / "policy.toml"
    path.write_text(f"{given}\n[git.deny]\npush = {{}}\n")
    assert getattr(load_policy(path), key) == expected, given


def test_described_subcommand_inherits_options() -> None:
    pr = Program(
        options_with_values=frozenset({"-B"}), subcommands={"merge": Program()}
    )
    program = Program(
        options_with_values=frozenset({"-R"}),
        subcommands={"pr": pr},
        passes_options_down=True,
    )
    described_pr = program.subcommand("pr")
    assert described_pr is not None, "pr is described"
    described_merge = described_pr.subcommand("merge")
    assert described_merge is not None, "pr merge is described"
    assert described_pr.takes_value("-R"), described_pr
    assert described_pr.takes_value("-B"), described_pr
    assert described_merge.takes_value("-R"), described_merge
