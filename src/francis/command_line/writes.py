# What a shell command line writes, as the table of programs describes the
# programs it runs.
import glob
import os
from pathlib import Path
from typing import Self

import msgspec

from francis.command_line import aliases
from francis.command_line.programs import (
    PROGRAMS,
    Program,
    arguments,
    configuration,
    innermost,
    only_runs_given_text,
    operand_indices,
    option,
    working_directories,
)
from francis.command_line.shell import (
    Reading,
    SimpleCommand,
    any_unknown,
    expanded_paths,
    globbed_paths,
    is_directory,
    named_paths,
    program_name,
    run_positions,
)
from francis.command_line.unknown import UNKNOWN, shown, unsupported_message


# What commands write: files, and directories under which they may write any file.
class Written(msgspec.Struct):
    files: list[Path] = []
    directories: list[Path] = []
    # Directories from which a program whose writes the table does not describe,
    # as make, runs.
    undescribed: list[Path] = []
    # Texts that may write any file: those known only as the command runs, and
    # commands whose working tree is known only then, as `git -C "$dir" reset --hard`.
    unknown: list[str] = []
    unsupported: list[str] = []

    def __iadd__(self, other: "Written") -> Self:
        self.files += other.files
        self.directories += other.directories
        self.undescribed += other.undescribed
        self.unknown += other.unknown
        self.unsupported += other.unsupported
        return self


# Whether command writes no file but those its redirections name; one with no
# words, as `{ a; b; } > f` or `> f`, runs no program of its own.
def writes_nothing(command: SimpleCommand) -> bool:
    if not command.words:
        return True
    described, start = _run_described(command)
    arguments = command.past(start, described)
    writes = described.writes
    # The reader reads the text the program runs among the line's commands.
    return (
        only_runs_given_text(command.words, described, start)
        or arguments.held(writes.untouched_with) is not None
        or (writes.only_with is not None and arguments.held(writes.only_with) is None)
    )


# The table's entry for the program that writes in command's run, past xargs, the
# wrappers that write nothing themselves, as time, and subcommands, with the
# position of the first word it reads.
def _run_described(command: SimpleCommand) -> tuple[Program, int]:
    words = command.words
    position, known = 0, Program()
    for position in sorted(run_positions(words)):
        known = PROGRAMS.get(program_name(words[position]), Program())
        if not known.adds_input_words and known.writes.only_with != frozenset():
            break
    assert not known.adds_input_words, "the reader gave xargs no word for what it runs"
    return innermost(words, known, position + 1)


# Whether command runs a program whose writes the table does not describe, as
# make, or gives one an option that runs a command, as `rg --pre`. A tool with
# subcommands, as git, is described: _run_writes handles those the table lacks.
def _undescribed(command: SimpleCommand) -> bool:
    known = PROGRAMS.get(program_name(command.words[0]), Program())
    described, start = _run_described(command)
    return (
        not known.subcommands and described.writes == Program().writes
    ) or command.past(start, described).may_run_a_command(described)


# What the commands of reading write; depth counts the alias expansions that
# reading comes from.
def written(reading: Reading, depth: int = 0) -> Written:
    nothing = [writes_nothing(each) for each in reading.commands]
    writers = [
        each for each, idle in zip(reading.commands, nothing, strict=True) if not idle
    ]
    writing = msgspec.structs.replace(reading, commands=writers)
    found = _written_besides_names(writing, depth)
    found.files += named_paths(writing)
    found.files += (
        path
        for each, idle in zip(reading.commands, nothing, strict=True)
        if idle
        for path in globbed_paths(each.outputs, each.directories)
    )
    # The directories the last program runs from, past those a wrapper such as
    # `env -C` or the program itself, as `make -C`, names.
    found.undescribed += (
        directory
        for each in writers
        if _undescribed(each)
        for directory in each.word_directories[-1]
    )
    found.unknown += reading.unknown
    # A glob of a word known only as the command runs looks one directory deep, a
    # path it stands for may lie anywhere: so may a directory a cd or an option
    # such as `env -C` enters.
    found.unknown += (
        shown(" ".join(each.words))
        for each in writers
        if each.in_unknown_directory or any_unknown(each.word_directories[-1])
    )
    found.unknown += (
        f"> {shown(output)}"
        for each in reading.commands
        for output in each.outputs
        if UNKNOWN in output or each.in_unknown_directory
    )
    found.unsupported += reading.unsupported
    return found


# What the commands of reading write besides the files named_paths gives.
def _written_besides_names(reading: Reading, depth: int = 0) -> Written:
    found = Written()
    for command in reading.commands:
        bases = command.word_directories
        # Skip a later run of a program read before from the same directories: its
        # words are among that run's arguments, so it writes no more, and the skip
        # keeps a line that repeats rm linear. Each run of a tool with subcommands,
        # as git, is read, since its subcommand decides what it writes.
        read_runs: set[tuple[str, int]] = set()
        for position, name in command.words_as_programs():
            run = (name, id(bases[position]))
            known = PROGRAMS.get(name)
            if known is None or run in read_runs:
                continue
            if not known.subcommands:
                read_runs.add(run)
            found += _run_writes(command, position, known, bases[position], depth)
    return found


# What the run of known that starts at command.words[position] writes from bases,
# through its subcommand or an alias for a tool such as git.
def _run_writes(
    command: SimpleCommand, position: int, known: Program, bases: list[Path], depth: int
) -> Written:
    words, start = command.words, position + 1
    name = program_name(words[position])
    tool_bases = working_directories(words, known, bases, start)
    inner, inner_start = innermost(words, known, start)
    rewrites_tree, found = _writes(command, inner_start, inner, tool_bases)
    first = next(operand_indices(words, known, start), None)
    if first is not None and words[first].casefold() not in known.subcommands:
        lines = list(aliases.resolutions(name, command, position, first, depth))
        followed = bool(lines) and all(isinstance(line, Reading) for line in lines)
        rewrites_tree |= known.unknown_subcommand_rewrites_tree and not followed
        found += _alias_writes(lines, command, f"{name} {words[first]}", depth)
    if rewrites_tree or inner.writes.runs_hooks:
        text = shown(" ".join(command.words))
        # _working_trees raises NotImplementedError when the line selects a
        # configuration francis does not read.
        try:
            trees = _working_trees(command, known, position, bases)
        except NotImplementedError as error:
            found.unsupported.append(unsupported_message(str(error), text))
        else:
            # A directory the line creates, as `mkdir new && git -C new ...` does,
            # lies in no tree git can find yet.
            if trees is None or not all(map(is_directory, tool_bases)):
                found.unknown.append(text)
            elif rewrites_tree:
                found.directories += trees
            # The repository's hooks run from the top of its working tree, and
            # may write any file under it.
            else:
                found.undescribed += trees
    return found


# What the resolutions of the subcommand of command, named by run, write beyond the
# working tree an unresolved one may rewrite.
def _alias_writes(
    lines: list[Reading | aliases.Unresolved],
    command: SimpleCommand,
    run: str,
    depth: int,
) -> Written:
    found = Written()
    for line in lines:
        if isinstance(line, Reading):
            found += written(line, depth + 1)
        elif isinstance(line, aliases.Unfollowed):
            found.unsupported.append(f"{line.reason}: {run}")
        # An alias the guards cannot read may run any command.
        elif line == "alias":
            found.unknown.append(shown(" ".join(command.words)))
    return found


# Whether the run of known from start rewrites its working tree, and what else
# it writes.
def _writes(
    command: SimpleCommand,
    start: int,
    known: Program,
    bases: list[Path],
) -> tuple[bool, Written]:
    writes, arguments_from_start = known.writes, command.past(start, known)

    def holds(wanted: frozenset[str]) -> bool:
        return arguments_from_start.held(wanted) is not None

    if holds(writes.untouched_with):
        return False, Written()
    operands = list(operand_indices(command.words, known, start))
    separated = arguments_from_start.holds_any(frozenset({"--"}))
    rewrites_tree = (
        writes.tree
        or holds(writes.tree_with)
        or (writes.tree_with_operand and bool(operands) and not separated)
        or (writes.tree_without_operand and not operands)
        # A pathspec with a wildcard or a magic, as `:/`, may name a file of any
        # directory of the tree: the guards take it to rewrite the tree rather
        # than model the match.
        or (
            writes.pathspec_operands
            and any(
                command.words[i].startswith(":") or glob.has_magic(command.words[i])
                for i in operands
            )
        )
    )
    recursive = writes.recursive or holds(writes.recursive_with)
    targets, received = _received(command, start, known, operands, bases)
    found = Written(files=received)
    written_words = [*targets, *(command.words[i] for i in operands if writes.operands)]
    if any(UNKNOWN in word for word in written_words):
        found.unknown.append(shown(" ".join(command.words)))
    if recursive:
        named = (
            globbed_paths([command.words[i] for i in operands], bases)
            if writes.operands
            else []
        )
        found.directories += (
            path for path in [*named, *found.files] if is_directory(path)
        )
    return rewrites_tree, found


# The words naming the target directories of a run of known, and the paths it
# writes into them, as into_last_operand and target_options describe. A path
# received under a name known only as the command runs lies right in its target,
# where a glob of the name looks.
def _received(
    command: SimpleCommand,
    start: int,
    known: Program,
    operands: list[int],
    bases: list[Path],
) -> tuple[list[str], list[Path]]:
    writes = known.writes
    words = command.words
    targets = [
        value
        for i, is_operand in arguments(words, known, start)
        if not is_operand
        for name, value in [option(words, i, known)]
        if name in writes.target_options and value is not None
    ]
    sources = [words[i] for i in operands]
    if not targets and writes.into_last_operand and len(sources) > 1:
        targets, sources = [sources[-1]], sources[:-1]
    return targets, [
        received
        for target in globbed_paths(targets, bases)
        if is_directory(target)
        for source in sources
        for received in (
            [target]
            if source.endswith("/")
            # The name as written, which a Path would normalize.
            else expanded_paths(os.path.basename(source), target)  # noqa: PTH119
        )
    ]


# The working trees the run of known, as git, starting at words[position] works in
# from bases; None when its configuration or one of bases is known only as the
# command runs.
def _working_trees(
    command: SimpleCommand, known: Program, position: int, bases: list[Path]
) -> list[Path] | None:
    # Deferred: importing git loads subprocess, which most commands never need.
    from francis import git

    options = configuration(command.words, known, position + 1, command.variables)
    if options is None or any_unknown(bases):
        return None
    trees = (git.toplevel(base, options) for base in bases)
    return [tree for tree in trees if tree is not None]
