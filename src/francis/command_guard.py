# Judge a shell command line by a policy: deny, ask or allow the commands the
# policy names, however the line reaches them; a script or code of another
# language is not read.
from __future__ import annotations

import itertools
import os
from typing import TYPE_CHECKING

import msgspec

from francis.command_line import aliases
from francis.command_line.programs import (
    PROGRAMS,
    Program,
    arguments,
    given_options,
    innermost,
    only_runs_given_text,
    option,
    option_value,
)
from francis.command_line.shell import (
    SET_BY_CD,
    Reading,
    SimpleCommand,
    lead_positions,
    read,
    run_positions,
)
from francis.command_line.unknown import UNKNOWN, shown
from francis.command_policy import (
    Arguments,
    Examples,
    Policy,
    Rule,
    Tool,
    load_policy,
    program_of,
    unsupported_allow,
)
from francis.decision import (
    DECISIONS,
    Decision,
    Doubt,
    Verdict,
    most_severe,
    policy_on_doubt,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path

# What a rule decides on a command, or why the guard cannot judge it, with the command.
_Finding = tuple[Decision | Doubt, str]

_UNDESCRIBED = Program()

_NO_RULES = Tool({}, {}, {}, Examples())

_ALIASED = frozenset(name for name, known in PROGRAMS.items() if known.aliases)


# The positions of the words that may be the subcommand of the tool name at position.
def _subcommand_candidates(
    name: str, command: SimpleCommand, position: int
) -> list[int]:
    known = PROGRAMS.get(name)
    return _deciding_operands(
        command.words,
        arguments(command.words, known or _UNDESCRIBED, position + 1),
        is_described=known is not None,
    )


# The subcommand is compared ignoring case, as a case-insensitive file system finds
# the program `git-PUSH` as git-push; the policy holds subcommands in lower case.
def _rules_of(tool: Tool, word: str) -> dict[Decision, tuple[Rule, ...]]:
    return {
        decision: listed
        for decision in DECISIONS
        if (listed := getattr(tool, decision).get(word.casefold()))
    }


def _rules_findings(
    rules: dict[Decision, tuple[Rule, ...]], command: str, given: Arguments
) -> Iterator[_Finding]:
    for decision, listed in rules.items():
        matches = [match for rule in listed if (match := rule.match(command, given))]
        if certain := next((match for match in matches if match.certain), None):
            yield decision, certain.named
        elif matches:
            why = (
                "which a rule may apply to or not, as a word known only as the "
                "line runs, or an option the guard does not know, decides"
            )
            yield "unknown", f"{matches[0].named} ({why})"


def _subcommands_findings(
    policy: Policy, name: str, command: SimpleCommand, positions: list[int]
) -> Iterator[_Finding]:
    for index in positions:
        subcommand = command.words[index]
        described = program_of(name, subcommand.casefold())
        given = _arguments(command, index, described)
        rules = _rules_of(policy.tools[name], subcommand)
        for decision, named in _rules_findings(rules, f"{name} {subcommand}", given):
            if len(positions) == 1 or decision == "unknown":
                yield decision, named
            else:
                why = (
                    f"which may not be the subcommand, as the guard does not "
                    f"know the options of {name}: put the subcommand right "
                    f"after {name}"
                )
                yield "unknown", f"{named} ({why})"


def _tool_findings(
    policy: Policy,
    name: str,
    command: SimpleCommand,
    position: int,
    depth: int,
) -> Iterator[_Finding]:
    tool = policy.tools.get(name, _NO_RULES)
    if any_run := _rules_of(tool, "*"):
        given = _arguments(command, position, program_of(name, "*"))
        yield from _rules_findings(any_run, name, given)
    words = command.words
    candidates = _subcommand_candidates(name, command, position)
    if not candidates:
        return
    index = candidates[0]
    subcommand = words[index]
    if unknown := next((words[i] for i in candidates if UNKNOWN in words[i]), None):
        yield "unknown", f"{name} {shown(unknown)}"
    else:
        # Spares reading the arguments of a subcommand no rule names.
        if any(_rules_of(tool, words[i]) for i in candidates):
            yield from _subcommands_findings(policy, name, command, candidates)
        for line in aliases.resolutions(name, command, position, index, depth):
            if line == "alias":
                why = (
                    "which may be an alias in a configuration chosen only as "
                    "the line runs: write the subcommand in full"
                )
                yield "unknown", f"{name} {subcommand} ({why})"
            elif line == "another":
                why = f"which {name} does not know and may correct to another"
                yield "unknown", f"{name} {subcommand} ({why})"
            elif isinstance(line, aliases.Unfollowed):
                yield "unsupported", f"{line.reason}: {name} {subcommand}"
            else:
                yield from _findings(policy, line, depth + 1)


def _arguments(
    command: SimpleCommand, index: int, described: Program | None
) -> Arguments:
    words = command.words
    known = described or _UNDESCRIBED
    # A command that an earlier program runs from its words, as find's -exec, ends at
    # a word the table names for that program.
    ends = {
        end
        for _, name in itertools.islice(command.words_as_programs(), index)
        if (runner := PROGRAMS.get(name)) is not None
        for end in runner.run_ends
    }
    own = list(
        itertools.takewhile(
            lambda argument: not _ends_run(words, argument[0], ends),
            arguments(words, known, index + 1),
        )
    )
    values: dict[str, list[str]] = {}
    for i, is_operand in own:
        if not is_operand and (given := option_value(words, i, known)):
            name, value = given
            values.setdefault(name, []).append(value)
    following = words[index + 1] if index + 1 < len(words) else None
    deciding = _deciding_operands(words, own, is_described=described is not None)
    return Arguments(
        past_options=[words[i] for i in deciding],
        word_right_after=(
            following if following and not following.startswith("-") else None
        ),
        options=frozenset(
            option
            for i, is_operand in own
            if not is_operand
            for option in [words[i], *given_options(words[i], known)]
        ),
        values=values,
        # The words of a subcommand are its own, which a tool's table does not
        # describe: they are read as no program's.
        rest=command.past(index + 1, None if known.subcommands else known),
    )


# The positions of the operands that may be the subcommand or the word an `only`
# rule reads: the first one and, unless the table describes the tool or subcommand,
# each next one while the one before it follows an option not written
# `--name=value`, as that option may take the one before as its value.
def _deciding_operands(
    words: list[str], own: Iterable[tuple[int, bool]], *, is_described: bool
) -> list[int]:
    option_indices: set[int] = set()
    found: list[int] = []
    for i, is_operand in own:
        if not is_operand:
            option_indices.add(i)
        else:
            found.append(i)
            if (
                is_described
                or i - 1 not in option_indices
                or option(words, i - 1, _UNDESCRIBED)[0] != words[i - 1]
            ):
                break
    return found


def _ends_run(words: list[str], index: int, ends: set[tuple[str, ...]]) -> bool:
    return any(tuple(words[index - len(end) + 1 : index + 1]) == end for end in ends)


def _findings(policy: Policy, reading: Reading, depth: int = 0) -> Iterator[_Finding]:
    for text in reading.unknown:
        yield "unknown", f"{text.strip()} (whose effect is known only as the line runs)"
    for message in reading.unsupported:
        yield "unsupported", message
    for command in reading.commands:
        for position in sorted(run_positions(command.words)):
            if UNKNOWN in command.words[position]:
                program = shown(command.words[position])
                yield "unknown", f"{program} (a program the guard cannot name)"
        leads = lead_positions(command.words)
        # Any word naming a program a rule names counts as a run of it: a program
        # francis does not describe may run its arguments, as `mytool git push` may
        # run git.
        for position, name in command.words_as_programs():
            if position in leads and name in policy.unsupported_allows:
                yield "unsupported", unsupported_allow(name)
            # A tool with aliases may run, through one, a program a deny or an ask
            # rule names, which only a policy with such a rule has.
            if name in policy.tools or (policy.tools and name in _ALIASED):
                yield from _tool_findings(policy, name, command, position, depth)


_HARMLESS_OUTPUTS = frozenset({"/dev/null", "/dev/stdout", "/dev/stderr"})


# The commands of readings the allow rules cover, or None when one is not covered.
def _covered(
    policy: Policy,
    readings: list[Reading | aliases.Unresolved],
    depth: int,
) -> list[str] | None:
    covered: list[str] = []
    for reading in readings:
        if not isinstance(reading, Reading) or reading.unknown or reading.unsupported:
            return None
        for command in reading.commands:
            found = _command_covered(policy, command, depth)
            if found is None:
                return None
            covered += found
    return covered


def _command_covered(
    policy: Policy, command: SimpleCommand, depth: int
) -> list[str] | None:
    if not set(command.outputs) <= _HARMLESS_OUTPUTS or _runs_with_set_variable(
        command
    ):
        return None
    elif not command.words:
        return []
    name = command.words[0]
    known = PROGRAMS.get(name, _UNDESCRIBED)
    if _runs_a_command(command, known):
        return None
    # The reader puts the text that a shell given -c or eval runs among the commands of
    # the same reading, which _covered judges; the program itself adds nothing to
    # cover.
    elif known.command_letter is not None or known.only_runs_operands:
        return [] if only_runs_given_text(command.words, known, 1) else None
    elif (
        name not in policy.tools
        or known.adds_input_words
        or known.wrapped_operand is not None
    ):
        return None
    return _tool_covered(policy, name, command, depth)


def _runs_a_command(command: SimpleCommand, known: Program) -> bool:
    inner, start = innermost(command.words, known, 1)
    return command.past(start, inner).may_run_a_command(inner)


# A variable the line sets reaches the program when it is in the environment or,
# named in upper case like LD_PRELOAD, when a builtin such as export may have added
# it. One that source leaves unknown counts too, as it may hold any value, though
# the reader takes it to keep its value when it looks for settings. PWD and OLDPWD,
# which cd sets, name directories the guard follows.
def _runs_with_set_variable(command: SimpleCommand) -> bool:
    return any(
        value != os.environ.get(name) and (name in os.environ or name.isupper())
        for name, value in command.variables.items()
        if name not in SET_BY_CD
    )


def _tool_covered(
    policy: Policy, name: str, command: SimpleCommand, depth: int
) -> list[str] | None:
    allow = policy.tools[name].allow
    words = command.words
    candidates = _subcommand_candidates(name, command, 0)
    index = candidates[0] if len(candidates) == 1 else None
    if index is not None and (
        lines := list(aliases.resolutions(name, command, 0, index, depth))
    ):
        return _covered(policy, lines, depth + 1)
    if (rules := allow.get("*")) is not None:
        start, described, covered = 0, program_of(name, "*"), name
    elif index is not None and (
        rules := allow.get(subcommand := words[index].casefold())
    ):
        start, described = index, program_of(name, subcommand)
        covered = f"{name} {words[index]}"
    else:
        return None
    given = _arguments(command, start, described)
    return [covered] if any(rule.covers(given) for rule in rules) else None


# The policy's verdict on command, run from cwd, with its reason; None leaves the
# command to the agent's harness.
def judge(policy_path: Path, command: str, cwd: Path) -> tuple[Verdict, str] | None:
    policy = load_policy(policy_path)
    reading = read(command, cwd)
    # Judge only tools with a deny or an ask rule: a doubt about a tool the policy
    # only allows leaves its run to the agent's harness, not to the policy's
    # `unknown` or `unsupported` setting.
    judged = msgspec.structs.replace(
        policy,
        tools={
            name: tool for name, tool in policy.tools.items() if tool.deny or tool.ask
        },
    )
    findings = list(_findings(judged, reading))
    # Each finding, with the decision the policy takes on it and whether it is a doubt.
    decided = most_severe(
        [
            (kind, (False, named))
            if kind in ("deny", "ask")
            else (policy.on(kind), (True, named))
            for kind, named in findings
        ]
    )
    if decided is not None:
        decision, deciding_commands = decided
        return decision, _reason(decision, deciding_commands)
    if not findings and (allowed := _covered(policy, [reading], 0)):
        return "allow", f"The user's policy allows {_listed(allowed)}."
    return None


_RULE_REASONS: dict[Decision, str] = {
    "deny": "The user's policy denies {}: leave it to the user, without working "
    "around this denial.",
    "ask": "{} needs the user's approval.",
}
_DOUBT_REASONS: dict[Decision, str] = {
    decision: "The guard cannot judge part of this line ({}), and "
    + policy_on_doubt(decision, "such a line", "rewrite it with plain commands")
    for decision in DECISIONS
}


def _reason(decision: Decision, deciding_commands: list[tuple[bool, str]]) -> str:
    ruled = [command for doubt, command in deciding_commands if not doubt]
    doubted = list(
        dict.fromkeys(command for doubt, command in deciding_commands if doubt)
    )
    parts = [
        (_RULE_REASONS, _listed(ruled)),
        (_DOUBT_REASONS, "; ".join(doubted)),
    ]
    return " ".join(
        reasons[decision].format(listed) for reasons, listed in parts if listed
    )


def _listed(commands: list[str]) -> str:
    return ", ".join(f"`{command}`" for command in dict.fromkeys(commands))
