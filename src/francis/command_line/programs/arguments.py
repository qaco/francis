# How a run of a program reads its arguments, as its Program describes them.
import os
import re
from collections.abc import Iterator
from itertools import islice
from pathlib import Path

from francis.command_line.programs.model import Program
from francis.command_line.unknown import UNKNOWN, unsupported_message


# Yield, for each word of args from start on, its index and whether known reads it
# as an operand; an option's value in the next word, and `--`, are not yielded.
# Lazy and indexed from start rather than sliced: most readers stop at the first
# operand, and a line running a program many times would copy args for each run.
def arguments(
    args: list[str], known: Program, start: int = 0
) -> Iterator[tuple[int, bool]]:
    options_ended = False
    i = start
    while i < len(args):
        arg = args[i]
        if options_ended:
            yield i, True
        elif arg == "--":
            options_ended = True
        elif (found := _option_taking_value(arg, known)) and found[1] == len(arg):
            yield i, False
            i += 1
        elif len(arg) > 1 and (arg[0] == "-" or (known.plus_options and arg[0] == "+")):
            yield i, False
        else:
            yield i, True
        i += 1


# The options that take the next word under options_take_next_word: a short one
# alone, or a long one without `=`.
_TAKING_NEXT_WORD = re.compile(r"-[^-]|--[^=]+")


# The option in word that takes a value and the index in word where its options end:
# word itself, or the first of grouped short options that takes one, as -o in
# `-euo`. Its value is the rest of word, as in stdbuf's `-oL`, or else the next
# word; with grouped_value_follows, the options run to the end of word, as `-oc`
# gives -o and -c.
def _option_taking_value(word: str, known: Program) -> tuple[str, int] | None:
    if known.takes_value(word) or (
        known.options_take_next_word and _TAKING_NEXT_WORD.fullmatch(word)
    ):
        return word, len(word)
    elif word.startswith("--") or word[:1] not in ("-", "+"):
        return None
    for end in range(2, len(word) + 1):
        letter = word[0] + word[end - 1]
        if known.takes_value(letter):
            return letter, len(word) if known.grouped_value_follows else end
    return None


# The short options that word, an option of a run of known, gives together:
# each letter up to where _option_taking_value ends them, as -i and -X in -iXGET;
# none for a long option.
def given_options(word: str, known: Program) -> list[str]:
    if word.startswith("--") or word[:1] != "-":
        return []
    _, end = _option_taking_value(word, known) or ("", len(word))
    return [f"-{letter}" for letter in word[1:end]]


def operand_indices(args: list[str], known: Program, start: int = 0) -> Iterator[int]:
    return (i for i, is_operand in arguments(args, known, start) if is_operand)


# The innermost subcommand of known that args from start on name, as list in `git
# stash list`, and the index where its arguments start; known itself when they name
# none.
def innermost(args: list[str], known: Program, start: int) -> tuple[Program, int]:
    while (first := next(operand_indices(args, known, start), None)) is not None and (
        subcommand := known.subcommand(args[first].casefold())
    ):
        known, start = subcommand, first + 1
    return known, start


# The name and value of the option at args[i]. The value is what follows `=` in a
# long option, what follows its letter in a short one that takes a value (`-Csub`),
# a `=` there dropped with short_value_after_equals, else the next word, even when
# the option takes none.
def option(args: list[str], i: int, known: Program) -> tuple[str, str | None]:
    name, equals, value = args[i].partition("=")
    if equals and name.startswith("--"):
        return name, value
    name, end = _option_taking_value(args[i], known) or (args[i], len(args[i]))
    if end < len(args[i]):
        value = args[i][end:]
        if known.short_value_after_equals:
            value = value.removeprefix("=")
        return name, value
    return name, args[i + 1] if i + 1 < len(args) else None


def option_value(args: list[str], i: int, known: Program) -> tuple[str, str] | None:
    name, value = option(args, i, known)
    if not known.takes_value(name) or value is None:
        return None
    return name, value


# The options of wanted before the first operand, with their index and value.
def _leading_options(
    args: list[str], known: Program, start: int, wanted: frozenset[str]
) -> Iterator[tuple[int, str, str]]:
    for i, is_operand in arguments(args, known, start):
        if is_operand:
            return
        name, value = option(args, i, known)
        if name in wanted and value is not None:
            yield i, name, value


def working_directories(
    args: list[str], known: Program, bases: list[Path], start: int = 0
) -> list[Path]:
    directories = bases
    for _, _, value in _leading_options(args, known, start, known.directory_options):
        directories = [Path(normalized_path(str(base / value))) for base in directories]
    return directories


# The system resolves a `..` from where a link before it leads, which realpath
# follows and normpath does not; realpath costs a call to the system per directory,
# so only a path holding `..` pays it, and one known only as the command runs
# cannot.
def normalized_path(name: str) -> str:
    if os.sep + os.pardir in name and UNKNOWN not in name:
        return os.path.realpath(name)
    return os.path.normpath(name)


def given_settings(args: list[str], known: Program, start: int) -> list[str]:
    found = _leading_options(args, known, start, known.setting_options)
    return [value for _, _, value in found]


# The strings a run of known given args from start on replaces with the words it
# reads from its input, as its replace_options name them, which come before the
# command it runs.
def replaced_strings(args: list[str], known: Program, start: int) -> list[str]:
    found = _leading_options(args, known, start, known.replace_options)
    return [value for _, _, value in found]


# The texts a run of known given args from start on runs as commands, and whether
# it runs commands read from its input.
def nested_texts(args: list[str], known: Program, start: int) -> tuple[list[str], bool]:
    texts: list[str] = []
    short_option_letters = ""

    def given(letter: str | None) -> bool:
        return letter is not None and letter in short_option_letters

    operands_past = 0
    for i, is_operand in arguments(args, known, start):
        if not is_operand:
            name, value = option(args, i, known)
            if _is_command_option(name, known) and value is not None:
                texts.append(value)
            else:
                short_option_letters += "".join(
                    each[1] for each in given_options(args[i], known)
                )
        elif known.options_past_operands and operands_past != known.wrapped_operand:
            operands_past += 1
        else:
            subcommand = known.subcommand(args[i].casefold())
            if subcommand is not None:
                inner_texts, reads_input = nested_texts(args, subcommand, i + 1)
                return texts + inner_texts, reads_input
            elif given(known.command_letter) or known.runs_first_operand:
                texts.append(args[i])
            else:
                texts += _operand_texts(args, known, i)
            # One that runs its operands, as ssh, given none to run reads its input.
            runs_none = (
                known.input_without_operand
                and known.runs_operands_from is not None
                and not texts
            )
            return texts, (
                args[i] in known.input_operands
                or given(known.input_letter)
                or runs_none
            )
    # One without a command letter, as su, runs the text an option gives in place
    # of its input.
    runs_text = given(known.command_letter) or (
        known.command_letter is None and bool(texts)
    )
    return texts, known.input_without_operand and not runs_text


# Whether a run of known given args from start on only runs the text it is given,
# as `sh -c 'cmd'` and eval do. ssh and watch, which also run their operands, have
# effects of their own, as ssh's tunnels.
def only_runs_given_text(args: list[str], known: Program, start: int) -> bool:
    if known.command_letter is None and not known.only_runs_operands:
        return False
    texts, reads_input = nested_texts(args, known, start)
    return bool(texts) and not reads_input


def _is_command_option(name: str, known: Program) -> bool:
    return name in known.command_options or (
        name.startswith("--")
        and spelled_option(name, known.command_options) is not None
    )


# The option of wanted that name, a long option, spells in full or by a prefix, as
# getopt_long and git accept. A prefix of several is taken for the first, where the
# program refuses it as ambiguous, which adds effects, never removes one.
def spelled_option(name: str, wanted: frozenset[str]) -> str | None:
    return next((option for option in sorted(wanted) if option.startswith(name)), None)


# The texts the operands from i on run as commands: the operands from the one
# runs_operands_from names on, joined into one text; none when known runs none or
# is given too few operands. A shell (a program with input_operands) reads its
# script from its operand, so one known only at run time, as `<(...)` names, is
# kept whole: the commands it holds are unknown too.
def _operand_texts(args: list[str], known: Program, i: int) -> list[str]:
    if known.input_operands and UNKNOWN in args[i]:
        return [args[i]]
    elif known.runs_operands_from is None:
        return []
    operands = operand_indices(args, known, i)
    run = next(islice(operands, known.runs_operands_from, None), None)
    return [] if run is None else [" ".join(args[run:])]


# The options before the first operand that select the configuration known reads,
# with their values; None when they, or a variable of config_variables the line
# sets, hold text unknown until run time. Raise when the line sets such a variable
# to a value other than the one in the guards' environment: the guards run the tool
# in their environment, so they would read another configuration than the run.
def configuration(
    args: list[str], known: Program, start: int, variables: dict[str, str]
) -> tuple[str, ...] | None:
    options: list[str] = []
    for i, name, value in _leading_options(args, known, start, known.config_options):
        options += [args[i]] if args[i] != name else [name, value]
    set_here = {
        name: variables[name]
        for name in sorted(known.config_variables)
        if name in variables and variables[name] != os.environ.get(name)
    }
    if any(UNKNOWN in text for text in [*options, *set_here.values()]):
        return None
    if set_here:
        reason = (
            f"francis does not read the configuration {', '.join(set_here)} selects"
        )
        raise NotImplementedError(unsupported_message(reason, " ".join(args)))
    return tuple(options)
