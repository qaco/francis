# What the guards know of a program: how it reads its arguments, what it runs and
# what it writes.
import functools
from typing import Literal

import msgspec


# What a program writes besides the files its arguments name, which the guards
# take it may write unless only_with says otherwise.
class Writes(msgspec.Struct, frozen=True):
    # The options that make it write a file or run a program, as sort's -o or
    # find's -exec; without one, it writes no file but those its redirections
    # name. None for one that may write the files its words name, whatever it is
    # given.
    only_with: frozenset[str] | None = None
    # A directory among its operands is written at any depth when recursive, or
    # when given one of recursive_with, as `rm -r`.
    operands: bool = False
    recursive: bool = False
    recursive_with: frozenset[str] = frozenset()
    # Whether it writes its other operands into the directory its last operand
    # names, as mv does, or into the value of one of target_options, as `cp -t`.
    into_last_operand: bool = False
    target_options: frozenset[str] = frozenset()
    # Whether it may rewrite any file of its git working tree: always (tree), given
    # one of tree_with (`reset --hard`), given an operand and no `--`, as such an
    # operand may name a commit to check out (tree_with_operand), or given no
    # operand (tree_without_operand, `git clean`). Given one of untouched_with, it
    # writes nothing (`apply --cached`).
    tree: bool = False
    tree_with: frozenset[str] = frozenset()
    tree_with_operand: bool = False
    tree_without_operand: bool = False
    untouched_with: frozenset[str] = frozenset()
    # Whether its operands are git pathspecs.
    pathspec_operands: bool = False
    # Whether it runs the hooks of its repository, as git commit runs
    # pre-commit.
    runs_hooks: bool = False


class Program(msgspec.Struct, frozen=True, dict=True):
    options_with_values: frozenset[str] = frozenset()
    # Whether any other option takes the next word as its value when it is a long
    # one without `=` or a short one alone, as a gh group reads an option it does
    # not define. A subcommand does not inherit it, and a rule cannot name such an
    # option's values.
    options_take_next_word: bool = False
    # Whether a short option that takes a value, given with others in one word,
    # takes the next word, the letters after it being options too, as bash's -o in
    # `-oc`; otherwise its value is the rest of the word.
    grouped_value_follows: bool = False
    # Whether a word that starts with "+" is an option too, as a shell's `+o`.
    plus_options: bool = False
    # Options naming its working directory, as git's -C, each relative to the last.
    directory_options: frozenset[str] = frozenset()
    # Whether its operands may stay relative to its start directory despite its
    # directory options, as tar's -f archive, which may come after -C.
    keeps_start_directory: bool = False
    # Whether its first operand is the directory the commands after it run
    # from, as for cd.
    enters_operand: bool = False
    # The letter after which it runs its first operand, as sh's -c, also in `-ec`.
    command_letter: str | None = None
    # Options whose value is shell text it runs, as su's -c, which the guards read
    # and judge; unlike runs_with, whose command no rule judges.
    command_options: frozenset[str] = frozenset()
    # Whether options may follow its operands, as su's do, up to the one
    # wrapped_operand names.
    options_past_operands: bool = False
    # The operand, counted from 0, from which its operands, joined, are shell text
    # it runs, as eval does; wrapped_operand instead names a program.
    runs_operands_from: int | None = None
    # Whether it runs its first operand alone as a command, as trap does.
    runs_first_operand: bool = False
    # Whether running the text of its operands is all it does, as eval.
    only_runs_operands: bool = False
    # The variables it always sets, as read's REPLY, besides each one its words
    # name (`read x`); with sets_variables_with, only given one of those options,
    # as printf's -v. None for one whose words name no variable it sets.
    sets_variables: tuple[str, ...] | None = None
    sets_variables_with: frozenset[str] = frozenset()
    sets_any_variable: bool = False
    # It runs commands read from its input given one of input_operands (`bash -`),
    # given input_letter (`sh -s`), or, if input_without_operand, given neither an
    # operand it runs (`ssh host`, `sudo -s`) nor a command (`su -c`).
    input_operands: frozenset[str] = frozenset()
    input_without_operand: bool = False
    input_letter: str | None = None
    adds_input_words: bool = False
    # Options francis does not read, as GNU xargs's -i, whose value is optional,
    # which options_with_values cannot describe.
    unsupported_options: frozenset[str] = frozenset()
    # Whether its first word may give short options without a dash, their values
    # following in turn, as tar's `cIf prog`, which francis does not read.
    options_without_dash: bool = False
    # The options whose value names a string it replaces with such words, in
    # the words of the command it runs, as xargs's -I.
    replace_options: frozenset[str] = frozenset()
    # The operand, counted from 0, naming the program it runs, as sudo's; the words
    # after it are that program's arguments.
    wrapped_operand: int | None = None
    # Options with which it runs a command no rule judges, as find's -exec.
    runs_with: frozenset[str] = frozenset()
    # The runs of words that end the command a runs_with option runs, when that
    # command is the words after the option, as `;` and `{} +` end find's
    # `-exec cmd ;`: the guards read such a command with the line's other commands.
    run_ends: frozenset[tuple[str, ...]] = frozenset()
    # Whether NAME=value operands before the program it runs set its variables (env).
    sets_variables_before_run: bool = False
    subcommands: dict[str, "Program"] = {}
    # Whether its subcommands also read its options that take a value, as gh's do.
    passes_options_down: bool = False
    # Whether the value of a short option written after `=` is what follows it, as
    # gh's pflag reads `-X=DELETE`; its subcommands read so too.
    short_value_after_equals: bool = False
    # Subcommands of its own, which no alias of the same name replaces.
    builtin_subcommands: frozenset[str] = frozenset()
    # Where the user defines aliases of its subcommands: git's configuration, which
    # the guards read, or elsewhere ("unsupported", as gh's); None if it has none.
    aliases: Literal["git", "unsupported"] | None = None
    # Whether it may change the aliases that the later runs of its tool in the line
    # read, as `git config` may: the guards read aliases as they are before the line.
    changes_aliases: bool = False
    writes: Writes = Writes()
    # Options before a subcommand, and variables, that change the configuration
    # it reads (git's -C, GIT_DIR).
    config_options: frozenset[str] = frozenset()
    config_variables: frozenset[str] = frozenset()
    # Options and variables giving it a setting, as git's -c and GIT_PAGER: a
    # setting may run any command, and the guards do not read settings.
    setting_options: frozenset[str] = frozenset()
    setting_variables: frozenset[str] = frozenset()
    # Whether a subcommand subcommands does not describe, save an alias the guards
    # follow, may rewrite its working tree: the tool may run another in its place
    # (git's help.autocorrect), or run a builtin or an external one, as git-lfs,
    # that the table leaves out. Only the first operand may be an alias, so only it
    # is read so: a nested subcommand subcommands does not describe writes as the
    # Program that lists it, as `git submodule update` does.
    unknown_subcommand_rewrites_tree: bool = False

    def __post_init__(self) -> None:
        assert self.setting_options <= self.config_options, (
            "an option that sets a setting changes the configuration a run reads"
        )
        assert not self.builtin_subcommands or self.aliases is not None, (
            "builtin subcommands tell apart the aliases of a program that has some"
        )
        assert all(name == name.casefold() for name in self.subcommands), (
            "subcommands are keyed in lower case: callers look them up casefolded"
        )
        assert all(
            option.startswith("--") or len(option[1:]) == 1
            for option in self._options_with_values
        ), (
            "an option of one dash that takes a value is one letter: a word of one "
            "dash is read as short options given together, as -euo"
        )

    def takes_value(self, option: str) -> bool:
        return option in self._options_with_values

    # The subcommand named name, given in lower case, with what it inherits from
    # this program.
    def subcommand(self, name: str) -> "Program | None":
        described = self.subcommands.get(name)
        return None if described is None else self.passed_down(described)

    # subcommand, one of this program's, given this program's options that take
    # a value when its subcommands inherit them, which it passes down in turn, and
    # its reading of a short option's value.
    def passed_down(self, subcommand: "Program") -> "Program":
        if not self.passes_options_down:
            return subcommand
        inherited = subcommand.options_with_values | self.options_with_values
        return msgspec.structs.replace(
            subcommand,
            options_with_values=inherited,
            passes_options_down=True,
            short_value_after_equals=self.short_value_after_equals,
        )

    # Cached: a guard asks for it at each word it reads.
    @functools.cached_property
    def _options_with_values(self) -> frozenset[str]:
        return (
            self.options_with_values
            | self.command_options
            | self.directory_options
            | self.config_options
            | self.writes.target_options
        )
