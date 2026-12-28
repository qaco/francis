# Resolve a subcommand of a tool that has aliases, reading only git's configuration:
# the command its alias expands to, or why it may run any command.
import shlex
from collections.abc import Iterator
from pathlib import Path
from typing import Literal, NamedTuple

from francis.command_line.programs import PROGRAMS, configuration
from francis.command_line.shell import Reading, SimpleCommand, any_unknown, read
from francis.command_line.unknown import UNKNOWN, unsupported_message
from francis.run_caches import per_run

_DEEPEST_ALIASES = 5


class Unfollowed(NamedTuple):
    message: str


# Why a subcommand may run any command: "alias", francis cannot tell what alias it
# may name; "another", git may take it for another subcommand; or an Unfollowed alias.
Unresolved = Literal["alias", "another"] | Unfollowed


# What the subcommand at command.words[index], in the run of the tool named at
# command.words[position], resolves to from each directory the command may run from:
# the command its alias expands to, or why it may run any command; nothing when the
# tool runs the subcommand itself.
def resolutions(
    name: str,
    command: SimpleCommand,
    position: int,
    index: int,
    depth: int,
) -> Iterator[Reading | Unresolved]:
    known, subcommand = PROGRAMS.get(name), command.words[index]
    if (
        known is None
        or known.aliases is None
        or subcommand.casefold() in known.builtin_subcommands
    ):
        return
    if UNKNOWN in subcommand:
        yield "alias"
        return
    if known.aliases == "unsupported":
        reason = f"francis does not read {name}'s aliases"
        yield Unfollowed(unsupported_message(reason, f"{name} {subcommand}"))
        return
    try:
        config_options = configuration(
            command.words, known, position + 1, command.variables
        )
    except NotImplementedError as error:
        yield Unfollowed(str(error))
        return
    # None: the configuration is known only as the command runs, as it is from a
    # directory known only then, which a cd into one makes every directory, or
    # after a command that may change aliases.
    bases = command.word_directories[position]
    if (
        config_options is None
        or any_unknown(bases)
        or command.in_unknown_directory
        or command.after_alias_change
    ):
        yield "alias"
        return
    for base in bases:
        yield from _resolutions_from(
            name,
            command,
            position,
            index,
            depth,
            base=base,
            config_options=config_options,
        )


# What resolutions yields for the directory base.
def _resolutions_from(  # noqa: PLR0913
    name: str,
    command: SimpleCommand,
    position: int,
    index: int,
    depth: int,
    *,
    base: Path,
    config_options: tuple[str, ...],
) -> Iterator[Reading | Unresolved]:
    subcommand = command.words[index]
    listed = _aliases(config_options, str(base))
    alias = None if listed is None else listed.get(subcommand.casefold())
    if listed is None:
        yield "alias"
    elif alias is not None and depth >= _DEEPEST_ALIASES:
        reason = (
            f"francis follows at most {_DEEPEST_ALIASES} aliases one through another"
        )
        yield Unfollowed(unsupported_message(reason, f"{name} {subcommand}"))
    elif alias is not None:
        rest = shlex.join(command.words[index + 1 :])
        if alias.startswith("!"):
            # Deferred: git imports subprocess, which most commands never need.
            from francis import git

            text = f"{alias[1:]} {rest}"
            runs_from = git.toplevel(base, config_options) or base
        else:
            options = command.words[position + 1 : index]
            text = f"{shlex.join([name, *options])} {alias} {rest}"
            runs_from = base
        yield read(text, runs_from, command.variables)
    elif _may_take_for_another(subcommand, config_options, str(base)):
        yield "another"


# git's aliases by lower-case name, or None when git cannot run; a git that fails lists
# none and runs none. git matches `alias.<name>.command` as written, the guards in any
# case. Cached: a line may run git many times.
@per_run
def _aliases(options: tuple[str, ...], cwd: str) -> dict[str, str] | None:
    listing = _git([*options, "config", "-z", "--get-regexp", r"^alias\."], cwd)
    if listing is None:
        return None
    found: dict[str, str] = {}
    for entry in listing.split("\0"):
        key, _, value = entry.partition("\n")
        name = key.removeprefix("alias.").removesuffix(".command")
        if key.startswith("alias.") and name:
            found[name.casefold()] = value
    return found


# git with help.autocorrect may run a command it knows for a subcommand it does not.
def _may_take_for_another(subcommand: str, options: tuple[str, ...], cwd: str) -> bool:
    known = _git_commands(options, cwd)
    return not known or subcommand.casefold() not in known


@per_run
def _git_commands(options: tuple[str, ...], cwd: str) -> frozenset[str]:
    listing = _git([*options, "--list-cmds=main,others,alias,nohelpers"], cwd)
    return frozenset(line.casefold() for line in (listing or "").splitlines())


# git's output is decoded as the words of a command line are, whatever the locale. No
# timeout: what runs the hook bounds the whole hook.
def _git(args: list[str], cwd: str) -> str | None:
    # Deferred: most commands look up no alias, and the imports cost.
    import subprocess

    from francis import git

    try:
        output = git.run(cwd, *args)
    except subprocess.CalledProcessError as error:
        output = error.stdout
    except OSError:
        return None
    return output.decode("utf-8", "surrogateescape")
