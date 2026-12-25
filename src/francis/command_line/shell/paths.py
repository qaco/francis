# The paths the words of a command line may name, with globs expanded.
import glob
import os
from pathlib import Path

from francis.command_line.programs import normalized_path
from francis.command_line.shell.command import Reading
from francis.command_line.unknown import UNKNOWN
from francis.run_caches import per_run

# Cached: a command line may ask about the same path many times.
is_directory = per_run(os.path.isdir)


@per_run
def expanded_paths(word: str, base: Path) -> list[Path]:
    base_pattern = "*".join(glob.escape(part) for part in str(base).split(UNKNOWN))
    word_pattern = word.replace(UNKNOWN, "*").replace("[^", "[!")
    # Patterns are strings, which a Path would normalize; Path.glob starts from
    # a fixed directory, while base itself may hold wildcards.
    pattern = os.path.join(base_pattern, word_pattern)  # noqa: PTH118
    unknown = UNKNOWN in word or UNKNOWN in str(base)
    names = (
        glob.glob(pattern, include_hidden=unknown)  # noqa: PTH207
        if glob.has_magic(pattern)
        else []
    )
    spelled = os.path.join(base, word_pattern)  # noqa: PTH118
    return [Path(normalized_path(name)) for name in names or [spelled]]


# Whether one of directories is known only as the command runs, which no program
# can be run from to look at it.
def any_unknown(directories: list[Path]) -> bool:
    return any(UNKNOWN in str(directory) for directory in directories)


def globbed_paths(words: list[str], bases: list[Path]) -> list[Path]:
    return [
        path
        for word in dict.fromkeys(words)
        for base in bases
        for path in expanded_paths(word, base)
    ]


# The paths the words and targets of reading's commands may name, including the
# value of a `name=value` word such as dd's `of=file` or `--output=file`. Only a
# path whose directory exists is kept: a command may create a file, not the
# directory it lies in.
def named_paths(reading: Reading) -> list[Path]:
    paths: list[Path] = []
    for command in reading.commands:
        located = [
            *zip(command.words, command.word_directories, strict=False),
            *((target, command.directories) for target in command.targets),
        ]
        # Keyed by id: words share one list of directories, and a list is not
        # hashable.
        seen: set[tuple[str, int]] = set()
        for word, bases in located:
            for name in dict.fromkeys([word, word.partition("=")[2]]):
                if not name or (name, id(bases)) in seen:
                    continue
                seen.add((name, id(bases)))
                paths += (
                    path
                    for base in bases
                    for path in expanded_paths(name, base)
                    if is_directory(path.parent)
                )
    return paths
