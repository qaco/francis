# The result of reading a command line, and the questions the guards ask of its words.
import os
from collections.abc import Iterator
from pathlib import Path

import msgspec

from francis.command_line.programs import (
    Program,
    arguments,
    given_options,
    spelled_option,
)
from francis.command_line.unknown import UNKNOWN

# Past this many words a simple command is unsupported: one written by hand holds
# few, and the cost of the guards' questions on a word grows with the words after it.
MOST_WORDS = 500


# A simple command, its words as bash passes them. targets: the files its
# redirections name; outputs: those of them it writes. directories: where it may
# run from. variables include its own assignments. word_directories: by position,
# the directories each word may be relative to, plus an entry past the last word
# for a text the last program runs. `{ a; b; } > f` and `> f` have no words.
# in_unknown_directory: whether it runs after a cd into a directory known only as
# the line runs, as `cd "$d"`, of which directories hold only what a glob of the
# word names. after_alias_change: whether it runs after a command of the line that
# may change aliases, as `git config`.
class SimpleCommand(msgspec.Struct):
    words: list[str]
    targets: list[str]
    outputs: list[str]
    directories: list[Path]
    variables: dict[str, str]
    word_directories: list[list[Path]]
    in_unknown_directory: bool = False
    after_alias_change: bool = False

    # Every word, by position, with the program it names, whether or not bash runs it.
    def words_as_programs(self) -> Iterator[tuple[int, str]]:
        return (
            (position, program_name(word)) for position, word in enumerate(self.words)
        )

    def past(self, position: int, known: Program | None = None) -> "Suffix":
        return Suffix(self.words[position:], known)


# The words of a simple command from a given position on; known, when given, is
# the program that reads them.
class Suffix(msgspec.Struct):
    _words: list[str]
    _known: Program | None = None

    # The value of an option that known says takes one holds no word of wanted.
    def held(self, wanted: frozenset[str]) -> str | None:
        read = (
            self._words
            if self._known is None
            else [self._words[i] for i, _ in arguments(self._words, self._known)]
        )
        return next(
            (
                held
                for word in read
                if (held := _held_by(word, wanted, self._known)) is not None
            ),
            None,
        )

    def holds_any(self, wanted: frozenset[str]) -> bool:
        return any(word in wanted for word in self._words)

    def only_options(self) -> bool:
        return not any(_is_operand(word) for word in self._words)

    def only_options_or_unknown(self) -> bool:
        return not any(
            _is_operand(word) and UNKNOWN not in word for word in self._words
        )

    def holds_unknown(self) -> bool:
        return any(UNKNOWN in word for word in self._words)

    # Whether known, run with these words, may run a command of its own, as find's
    # -exec makes it; a word known only at run time may be such an option, or one
    # of command_options, whose text it would hide.
    def may_run_a_command(self, known: Program) -> bool:
        if not (known.runs_with or known.command_options):
            return False
        return self.holds_unknown() or self.held(known.runs_with) is not None


# A command line read, nested commands included. unknown: the texts whose commands
# or directories are known only as the line runs, as a pipe into bash or `cd -`;
# unsupported: the texts bash can read but francis does not. francis cannot tell
# what a text of either list runs.
class Reading(msgspec.Struct):
    commands: list[SimpleCommand]
    unknown: list[str]
    unsupported: list[str]


def program_name(word: str) -> str:
    # Not Path: it would normalize the word, at a cost every word of a line pays.
    return os.path.basename(word).casefold()  # noqa: PTH119


def _is_operand(word: str) -> bool:
    return word == "--" or not word.startswith("-")


# The option of wanted that arg holds: written exactly, the only way to find a
# single-dash long option such as find's `-delete`, or as git accepts it, grouped
# (`-vDf` holds `-D`, up to an option known says takes a value) or abbreviated
# (`--del` holds `--delete`).
def _held_by(arg: str, wanted: frozenset[str], known: Program | None) -> str | None:
    if arg in wanted:
        return arg
    elif _is_operand(arg):
        return None
    elif arg.startswith("--"):
        return spelled_option(arg.split("=", 1)[0], wanted)
    else:
        grouped = (
            [f"-{letter}" for letter in arg[1:]]
            if known is None
            else given_options(arg, known)
        )
        return next((option for option in grouped if option in wanted), None)
