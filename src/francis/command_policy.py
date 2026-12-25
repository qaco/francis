# A command policy: its schema, its loading and how its rules match a command.
# msgspec, not pydantic, checks it: pydantic costs tens of milliseconds per command.
from pathlib import Path
from typing import Annotated, NamedTuple, TypeVar

import msgspec

from francis.command_line.programs import PROGRAMS, Program
from francis.command_line.shell import Suffix
from francis.command_line.unknown import UNKNOWN, shown
from francis.decision import Doubt, OnUnjudged
from francis.errors import noted, noting
from francis.run_caches import per_run


class _Strict(msgspec.Struct, forbid_unknown_fields=True, frozen=True):
    pass


class Arguments(NamedTuple):
    # The words that may decide an `only` rule, in the order they come.
    past_options: list[str]
    # None when the word after the subcommand is an option, or there is none.
    word_right_after: str | None
    # The subcommand's own options as spelled, none past `--` or in a command find runs.
    options: frozenset[str]
    # The values of its options that the table says take one, by option.
    values: dict[str, list[str]]
    # Every word after the subcommand, past `--` and in commands find runs included.
    rest: Suffix


# Whether values give one of the values wanted lists or, given every, only such
# values.
def _gives_listed(
    values: dict[str, list[str]],
    wanted: dict[str, frozenset[str]],
    *,
    unknown_listed: bool,
    every: bool,
) -> bool:
    listed = [
        value in values_listed or (unknown_listed and UNKNOWN in value)
        for option, values_listed in wanted.items()
        for value in values.get(option, [])
    ]
    return bool(listed) and all(listed) if every else any(listed)


# Whether a condition holds, or None when the guard cannot tell.
_Truth = bool | None


# The truth of a condition read both ways: holds with every doubt read against it,
# may_hold with every doubt read for it.
def _truth(*, holds: bool, may_hold: bool) -> _Truth:
    assert may_hold or not holds, "a condition that holds but may not hold"
    return True if holds else (None if may_hold else False)


def _all(truths: list[_Truth]) -> _Truth:
    if False in truths:
        return False
    return True if all(truths) else None


class Match(NamedTuple):
    # The command, named with the word or the argument that decided.
    named: str
    # False when the rule only may apply.
    certain: bool


_Listed = Annotated[frozenset[str], msgspec.Meta(min_length=1)]
_ListedValues = Annotated[dict[str, _Listed], msgspec.Meta(min_length=1)]


class Rule(_Strict, frozen=True):
    only: _Listed | None = None
    all_but: _Listed = frozenset()
    with_args: _Listed = frozenset()
    without_args: _Listed = frozenset()
    with_operands: bool = False
    with_values: _ListedValues = {}
    without_values: _ListedValues = {}

    def __post_init__(self) -> None:
        if self.only is not None and self.all_but:
            raise ValueError("a rule takes `only` or `all_but`, not both")

    def value_options(self) -> frozenset[str]:
        return frozenset(self.with_values.keys() | self.without_values.keys())

    # What a deny or an ask rule says of command, or None when it does not apply;
    # when the guard cannot tell whether it does, the Match is not certain.
    def match(self, command: str, arguments: Arguments) -> Match | None:
        exempt = self._exempt(arguments)
        rest = arguments.rest
        named = command
        truths: list[_Truth] = [None if exempt is None else not exempt]
        if self.with_args:
            argument = rest.held(self.with_args)
            truths.append(
                _truth(
                    holds=argument is not None,
                    may_hold=argument is not None or rest.holds_unknown(),
                )
            )
            named += f" {shown(UNKNOWN) if argument is None else argument}"
        if self.only is not None:
            certain_word = self._only_word(arguments.past_options, for_certain=True)
            possible_word = self._only_word(arguments.past_options, for_certain=False)
            truths.append(
                _truth(
                    holds=certain_word is not None, may_hold=possible_word is not None
                )
            )
            if possible_word is not None:
                named += f" {shown(possible_word)}"
        elif self.all_but:
            word_right_after = arguments.word_right_after
            allowed = word_right_after in self.all_but
            truths.append(
                _truth(
                    holds=not allowed
                    and not (word_right_after and UNKNOWN in word_right_after),
                    may_hold=not allowed,
                )
            )
            if word_right_after:
                named += f" {shown(word_right_after)}"
        applies = _all(truths)
        return None if applies is False else Match(named, certain=applies is True)

    # Whether arguments exempt the command from a deny or an ask rule, None in doubt.
    # For `with_operands`, a value given apart from its option counts as an operand.
    def _exempt(self, arguments: Arguments) -> _Truth:
        rest = arguments.rest
        given = bool(self.without_args & arguments.options)
        return _truth(
            holds=given
            or self._values_exempt(arguments, for_certain=True, allow=False)
            or (self.with_operands and rest.only_options()),
            may_hold=given
            or (bool(self.without_args) and rest.holds_unknown())
            or self._values_exempt(arguments, for_certain=False, allow=False)
            or (self.with_operands and rest.only_options_or_unknown()),
        )

    # The word that applies an `only` rule, for certain or possibly, or None.
    def _only_word(self, past_options: list[str], *, for_certain: bool) -> str | None:
        assert self.only is not None, "an `only` word of a rule without `only`"
        if not for_certain:
            return next(
                (word for word in past_options if word in self.only or UNKNOWN in word),
                None,
            )
        elif len(past_options) == 1 and past_options[0] in self.only:
            return past_options[0]
        else:
            return None

    # Whether the values given set the rule aside; a value known only as the command
    # runs does so only when not for_certain, as does any value when a word known
    # only as the command runs may give an option a value again. A program may keep
    # any of the values given to an option, as gh keeps the last: a deny or an ask
    # rule applies when one of them is a value with_values lists, and an allow rule
    # covers only when each is.
    def _values_exempt(
        self, arguments: Arguments, *, for_certain: bool, allow: bool
    ) -> bool:
        if for_certain and arguments.rest.holds_unknown():
            return False
        values = arguments.values
        with_listed = _gives_listed(
            values, self.with_values, unknown_listed=for_certain, every=allow
        )
        without_listed = _gives_listed(
            values, self.without_values, unknown_listed=not for_certain, every=not allow
        )
        return (bool(self.with_values) and not with_listed) or without_listed

    # Whether an allow rule covers a command given arguments; in doubt, it does not.
    def covers(self, arguments: Arguments) -> bool:
        rest = arguments.rest
        if (
            (rest.holds_unknown() and self != Rule())
            or rest.held(self.without_args) is not None
            or (self.with_args and not self.with_args & arguments.options)
            # As in match, a value given apart from its option counts as an operand.
            or (self.with_operands and rest.only_options())
            or self._values_exempt(arguments, for_certain=False, allow=True)
        ):
            return False
        elif self.only is not None:
            return self._only_word(arguments.past_options, for_certain=True) is not None
        else:
            word_right_after = arguments.word_right_after
            return not self.all_but or (
                word_right_after is not None and word_right_after not in self.all_but
            )


# Command lines the policy must deny, ask, allow, or leave to the agent's harness
# (silent), which `francis check policy` verifies and the guard does not read.
class Examples(_Strict, frozen=True):
    deny: list[str] = []
    ask: list[str] = []
    allow: list[str] = []
    silent: list[str] = []


_GivenRules = Rule | Annotated[list[Rule], msgspec.Meta(min_length=1)]


# _rules reads the rules one at a time, so that an error names the rule.
class _ToolFile(_Strict, frozen=True):
    deny: dict[str, object] = {}
    ask: dict[str, object] = {}
    allow: dict[str, object] = {}
    examples: Examples = Examples()


# A tool's rules by subcommand in lower case, "*" for any run of the tool; any one
# rule of a subcommand decides.
class Tool(msgspec.Struct, frozen=True):
    deny: dict[str, tuple[Rule, ...]]
    ask: dict[str, tuple[Rule, ...]]
    allow: dict[str, tuple[Rule, ...]]
    examples: Examples


def _rules(
    name: str, decision: str, table: dict[str, object]
) -> dict[str, tuple[Rule, ...]]:
    rules: dict[str, tuple[Rule, ...]] = {}
    for key, entry in table.items():
        with noted(f"in [{name}.{decision}] {key}"):
            given = msgspec.convert(entry, _GivenRules)
        rules[key] = (given,) if isinstance(given, Rule) else tuple(given)
    return _folded(rules)


_Value = TypeVar("_Value")


def _folded(table: dict[str, _Value]) -> dict[str, _Value]:
    folded: dict[str, _Value] = {}
    spelled: dict[str, str] = {}
    for key, value in table.items():
        lower = key.casefold()
        if lower in spelled:
            message = f"`{spelled[lower]}` and `{key}` differ only in case"
            raise ValueError(message)
        spelled[lower] = key
        folded[lower] = value
    return folded


class Policy(msgspec.Struct, frozen=True):
    tools: dict[str, Tool]
    # The decision on a command holding text known only as it runs.
    unknown: OnUnjudged
    # The decision on a command holding what francis does not handle, such as `ls <> f`.
    unsupported: OnUnjudged
    # Programs that run another, as timeout does, whose allow rules francis does not
    # apply.
    unsupported_allows: frozenset[str]

    def on(self, doubt: Doubt) -> OnUnjudged:
        return self.unknown if doubt == "unknown" else self.unsupported


def unsupported_allow(name: str) -> str:
    return f"francis does not apply allow rules on {name}, which runs another program"


# Cached: `francis check policy` judges each example of the policy in turn.
@per_run
def load_policy(path: Path) -> Policy:
    with noting(path):
        entries = msgspec.toml.decode(path.read_bytes(), type=dict[str, object])
        with noted("in unknown"):
            unknown = msgspec.convert(entries.pop("unknown", "silent"), OnUnjudged)
        with noted("in unsupported"):
            unsupported = msgspec.convert(
                entries.pop("unsupported", "silent"), OnUnjudged
            )
        spelled: dict[str, Tool] = {}
        for name, entry in entries.items():
            with noted(f"in [{name}]"):
                tool = msgspec.convert(entry, _ToolFile)
                spelled[name] = Tool(
                    _rules(name, "deny", tool.deny),
                    _rules(name, "ask", tool.ask),
                    _rules(name, "allow", tool.allow),
                    tool.examples,
                )
        tools = _folded(spelled)
        _check_value_options(tools)
    wrappers = frozenset(
        name
        for name, tool in tools.items()
        if tool.allow and _runs_another(PROGRAMS.get(name, Program()))
    )
    return Policy(tools, unknown, unsupported, wrappers)


# Whether known runs another program, as timeout, xargs, a shell given -c or trap
# does, which the guard judges in its place.
def _runs_another(known: Program) -> bool:
    return (
        known.wrapped_operand is not None
        or known.adds_input_words
        or known.command_letter is not None
        or known.runs_operands_from is not None
        or known.runs_first_operand
    )


# What the table of programs describes for key, a key of a rule table of tool name.
def program_of(name: str, key: str) -> Program | None:
    program = PROGRAMS.get(name)
    if key == "*" or program is None:
        return program
    described = program.subcommand(key)
    if described is None and program.passes_options_down:
        return program.passed_down(Program())
    return described


def _check_value_options(tools: dict[str, Tool]) -> None:
    for name, tool in tools.items():
        for table in (tool.deny, tool.ask, tool.allow):
            for key, rules in table.items():
                described = program_of(name, key) or Program()
                unread = sorted(
                    {
                        option
                        for rule in rules
                        for option in rule.value_options()
                        if not described.takes_value(option)
                    }
                )
                if unread:
                    raise ValueError(
                        f"{name} {key}: the table of programs knows no value of "
                        f"{', '.join(unread)}"
                    )
