# Read a command line as bash does: its simple commands, with their words, directories
# and variables, those of the commands they nest included.
import itertools
import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Literal

import msgspec
from ast_grep_py import SgNode, SgRoot

from francis.command_line.programs import (
    PROGRAMS,
    Program,
    given_settings,
    innermost,
    nested_texts,
    operand_indices,
    replaced_strings,
    working_directories,
)
from francis.command_line.shell.command import (
    MOST_WORDS,
    Reading,
    SimpleCommand,
    Suffix,
    program_name,
)
from francis.command_line.shell.paths import expanded_paths, is_directory
from francis.command_line.shell.words import (
    VARIABLE_NAME,
    assignment,
    expanded_words,
    word_node,
)
from francis.command_line.unknown import UNKNOWN, shown, unsupported_message

# Past these, the line is unsupported: more than a line written by hand holds, and few
# enough to read in about a second.
_MOST_COMMANDS = 10_000
_MOST_READ = 1_000_000

# Past this many directories the commands after a cd may run from, the cd is
# unsupported: it enters each directory its operand may name, as `cd *` does, from
# each one the line may run from. A line written by hand enters few.
_MOST_DIRECTORIES = 100

_COMMANDS = ("command", "unset_command", "redirected_statement")

_REDIRECTS = frozenset({"file_redirect", "heredoc_redirect", "herestring_redirect"})

_LOOPS = frozenset({"for_statement", "c_style_for_statement", "while_statement"})


_ASSIGNED = re.compile(VARIABLE_NAME.pattern + "=")

_CONTINUATIONS = re.compile(r"(?:\\\n)+")


# What a command is given to read: text known only as the line runs, as from a pipe,
# or text the line holds, as a heredoc.
_Input = Literal["unseen", "text"]


# Where the commands of one text run: the directories they may run from, the variables
# they run with, the names of the variables the line itself has set, the input of
# the command that runs the text, which its commands read, whether a cd has entered a
# directory known only as the line runs, the source of the command that runs the
# text, as `eval "$x"`, which a doubt on the text shows (None for the line itself),
# and whether a command may have changed aliases, as `git config` may.
class _Context(msgspec.Struct):
    directories: list[Path]
    variables: dict[str, str]
    assigned: set[str] = msgspec.field(default_factory=set[str])
    given_input: _Input | None = None
    in_unknown_directory: bool = False
    runner: str | None = None
    after_alias_change: bool = False

    def assign(self, name: str, value: str) -> None:
        if name in self.assigned and self.variables.get(name) != value:
            value = UNKNOWN
        self.variables[name] = value
        self.assigned.add(name)

    def forget(self, names: list[str] | None) -> None:
        for name in list(self.variables) if names is None else names:
            self.assign(name, UNKNOWN)

    @staticmethod
    def of(
        command: SimpleCommand,
        directories: list[Path],
        assigned: set[str],
        given_input: _Input | None,
        runner: str,
    ) -> "_Context":
        return _Context(
            list(directories),
            dict(command.variables),
            set(assigned),
            given_input,
            command.in_unknown_directory,
            runner,
            command.after_alias_change,
        )


# The variables cd sets, to the directories it enters, which the reader follows.
SET_BY_CD = frozenset({"PWD", "OLDPWD"})


# Read command as bash would run it from cwd with variables, those of the environment
# by default. A construct francis does not handle is unsupported: the reading notes it
# and goes on. Past its bounds on commands and characters, the reading stops, keeping
# what it read before.
def read(
    command: str,
    cwd: Path,
    variables: dict[str, str] | None = None,
) -> Reading:
    reading = Reading([], [], [])
    # Bash sets PWD to the directory it starts in.
    environment = dict(os.environ if variables is None else variables) | {
        "PWD": str(cwd)
    }
    pending = [(command, _Context([cwd], dict(environment)))]
    read_length = 0
    while pending:
        text, context = pending.pop()
        read_length += len(text)
        if read_length <= _MOST_READ:
            if UNKNOWN in text:
                reading.unknown.append(context.runner or shown(text))
                text = text.replace(UNKNOWN, " ")
            walk = _Walk(context, reading, environment)
            pending += reversed(walk.read(text))
        # Checked after the walk: the walk of the last text can pass the bound on
        # commands.
        if len(reading.commands) > _MOST_COMMANDS or read_length > _MOST_READ:
            reason = (
                f"francis does not read a line that runs more than "
                f"{_MOST_COMMANDS} commands or reads more than {_MOST_READ} "
                "characters"
            )
            stopped = ", and stops reading there, judging nothing it had not read yet"
            reading.unsupported.append(unsupported_message(reason, command) + stopped)
            break
    return reading


# environment holds the variables the line started with, before any it sets.
class _Walk:
    def __init__(
        self,
        context: _Context,
        reading: Reading,
        environment: dict[str, str],
    ) -> None:
        self.context = context
        self.reading = reading
        self.environment = environment
        self.nested: list[tuple[str, _Context]] = []
        # Redirections that tree-sitter-bash puts on the list or pipeline a simple
        # command ends, keyed by that command's span: bash applies them to that
        # command alone, so `cd d && ls > f` writes f from d.
        self.moved: dict[tuple[int, int], list[SgNode]] = {}

    def read(self, text: str) -> list[tuple[str, _Context]]:
        nodes = [SgRoot(text, "bash").root()]
        while nodes and len(self.reading.commands) <= _MOST_COMMANDS:
            nodes += reversed(self.visit(nodes.pop()))
        return self.nested

    def _unsupported(self, reason: str, node: SgNode) -> None:
        self.reading.unsupported.append(unsupported_message(reason, node.text()))

    def visit(self, node: SgNode) -> list[SgNode]:
        kind = node.kind()
        children = node.children()
        end = _list_end(node.field("body")) if kind == "redirected_statement" else None
        if kind == "ERROR":
            self._unsupported("francis does not parse this text", node)
        elif end is not None and end.kind() in _COMMANDS:
            self.moved[_span(end)] = [
                child for child in children if child.kind() in _REDIRECTS
            ]
            children = [child for child in children if child.kind() not in _REDIRECTS]
        elif kind in _COMMANDS:
            children = self._read_command(node)
            # A list that ends with a block, as `cd d && { a; } > f`: the reader
            # resolves f before the cd, which bash runs first.
            if (body := node.field("body")) is not None and body.kind() == "list":
                reason = "francis does not read the redirection of a list"
                self._unsupported(reason, node)
        elif kind == "variable_assignment" and (
            (parent := node.parent()) is None or parent.kind() != "command"
        ):
            name, value = assignment(
                node, self.context.variables, self.reading.unsupported
            )
            # The reader splits words at blanks, as bash does with its default IFS.
            if name == "IFS":
                reason = "francis does not split words at an IFS the line sets"
                self._unsupported(reason, node)
            self.context.assign(name, value if _kept(node) else UNKNOWN)
        elif kind in _LOOPS:
            self.context.forget(_loop_variables(node))
        elif (reason := _unread_reason(node)) is not None:
            self._unsupported(reason, node)
        return children

    def _read_command(self, node: SgNode) -> list[SgNode]:
        context = self.context
        moved = self.moved.pop(_span(node), [])
        command, children = _simple_command(
            node, context, moved, self.reading.unsupported
        )
        if len(command.words) > MOST_WORDS:
            reason = f"francis does not read a command of more than {MOST_WORDS} words"
            self._unsupported(reason, node)
            context.forget(None)
            return children
        # An alias the line defines may make a later word run any command.
        words = command.words
        if any(words[i] == "alias" for i in lead_positions(words)) and any(
            "=" in word for word in words
        ):
            self._unsupported("francis does not read the aliases a line defines", node)
        for reason in _unsupported_options(command):
            self._unsupported(reason, node)
        self.reading.commands.append(command)
        match _enter_directories(command, context):
            case "unknown":
                self.reading.unknown.append(node.text())
            case "unsupported":
                reason = (
                    f"francis does not follow a cd into more than "
                    f"{_MOST_DIRECTORIES} directories"
                )
                self._unsupported(reason, node)
            case None:  # pragma: no branch: exhaustive
                pass
        context.forget(_variables_set(command.words))
        context.after_alias_change |= any(
            innermost(words, known, position + 1)[0].changes_aliases
            for position, name in command.words_as_programs()
            if (known := PROGRAMS.get(name)) is not None
        )
        texts, reads_input = _runs(command)
        # Spares looking for the input of a command that neither reads it nor
        # runs a text that may.
        given_input = (
            _given_input(node, moved, command) or context.given_input
            if reads_input or texts
            else None
        )
        self.nested += (
            (
                text,
                _Context.of(
                    command, directories, context.assigned, given_input, node.text()
                ),
            )
            for text, directories in texts
        )
        read_input = given_input if reads_input else None
        settings = _given_setting(command, self.environment)
        if read_input == "unseen" or "unknown" in settings:
            self.reading.unknown.append(node.text())
        if read_input == "text":
            reason = (
                "francis does not read what a shell reads from a heredoc or a "
                "herestring"
            )
            self._unsupported(reason, node)
        if "unsupported" in settings:
            reason = "francis does not read what a setting given to a program runs"
            self._unsupported(reason, node)
        return children


# Why francis does not read an option a program of command is given.
def _unsupported_options(command: SimpleCommand) -> Iterator[str]:
    words = command.words
    for position, name in command.words_as_programs():
        known = PROGRAMS.get(name)
        if known is None:
            continue
        first = words[position + 1] if position + 1 < len(words) else ""
        if (
            known.options_without_dash
            and first[:1] != "-"
            and not known.command_options.isdisjoint(f"-{letter}" for letter in first)
        ):
            yield f"francis does not read {name}'s options {first}"
        inner, start = innermost(words, known, position + 1)
        hidden_runs = frozenset[str]() if inner.run_ends else inner.runs_with
        if not (inner.unsupported_options or hidden_runs):
            continue
        # The words from the first operand on are those of the program it runs,
        # unless it reads options past its operands.
        end = (
            len(words)
            if inner.options_past_operands
            else next(operand_indices(words, inner, start), len(words))
        )
        own = Suffix(words[start:end], inner)
        if held := own.held(inner.unsupported_options):
            yield f"francis does not read {name}'s {held}"
        if held := own.held(hidden_runs):
            yield f"francis does not read what {name}'s {held} runs"


def _given_input(
    node: SgNode, moved: list[SgNode], command: SimpleCommand
) -> _Input | None:
    if any(
        child.kind() in {"heredoc_redirect", "herestring_redirect"}
        for child in [*node.children(), *moved]
    ):
        return "text"
    elif any(
        UNKNOWN in target for target in command.targets if target not in command.outputs
    ):
        return "unseen"
    # A pipe feeds the node when its `|` precedes the node or a block that holds
    # it, as `(b)` or `if ...; then b; fi` in `a | (b)`.
    current: SgNode | None = node
    while current is not None:
        previous = current.prev()
        if previous is not None and previous.kind() in {"|", "|&"}:
            return "unseen"
        current = current.parent()
    return None


# The nodes through which the line's own shell runs an assignment for certain: a
# list, of `&&` or `||`, only its first command.
_SAME_SHELL = frozenset(
    {
        "program",
        "compound_statement",
        "redirected_statement",
        "variable_assignments",
        "declaration_command",
        "list",
    }
)


# Whether bash keeps assignment for the rest of the line: not when a subshell, a
# function or a pipeline runs it, nor when it follows `&&` or `||`, or sits in a
# branch, which may not run.
def _kept(assignment: SgNode) -> bool:
    child, parent = assignment, assignment.parent()
    while parent is not None:
        if parent.kind() not in _SAME_SHELL or (
            parent.kind() == "list" and child.prev() is not None
        ):
            return False
        child, parent = parent, parent.parent()
    return True


# The node that body, a list or a pipeline, ends with; None when body is neither.
def _list_end(body: SgNode | None) -> SgNode | None:
    last = body
    while last is not None and last.kind() in ("list", "pipeline"):
        last = [child for child in last.children() if child.is_named()][-1]
    return None if last is body else last


# Why the reader does not read node; None if it reads it.
def _unread_reason(node: SgNode) -> str | None:
    if _unparsed_substitution(node):
        return (
            "francis does not read a command substitution that tree-sitter-bash "
            "does not parse"
        )
    elif _unescaped_in_backquotes(node):
        return "francis does not read text that bash unescapes inside backquotes"
    # Given -n, declare, local and typeset make a name reference, an assignment to
    # which sets the variable it names, as after `declare -n r=PATH`.
    elif (
        node.kind() == "declaration_command"
        and (words := [child.text() for child in node.children()])[0]
        in {"declare", "local", "typeset"}
        and Suffix(words[1:]).held(frozenset({"-n"})) is not None
    ):
        return "francis does not read a name reference"
    return None


# Whether node is text that bash expands and tree-sitter-bash leaves unparsed, holding
# what may be a command substitution: the backquotes of a heredoc, the body of a `<<-`
# heredoc indented by tabs, a pattern as in `${x#$(cmd)}`, or the word of an expansion
# as in `${x:-`cmd`}`. An escaped `\$(` there is taken for one too.
def _unparsed_substitution(node: SgNode) -> bool:
    # The kind first: it costs no copy of the text, which the walk asks of every node.
    kind = node.kind()
    if kind not in {"regex", "word", "heredoc_body", "heredoc_content"}:
        return False
    text = node.text()
    if node.children() or ("`" not in text and "$(" not in text):
        return False
    parent = node.parent()
    assert parent is not None, f"a node with text but no parent: {node}"
    if kind == "regex":
        return True
    elif kind == "word":
        return parent.kind() == "expansion"
    elif kind == "heredoc_body":
        return not _quoted_heredoc(node)
    else:
        return not _quoted_heredoc(parent)


# Whether node is text inside backquotes that holds a backslash before a backquote, a
# `$` or a backslash, which bash removes before it reads the text: `echo \`cmd\`` there
# runs cmd, and `\$HOME` expands HOME.
def _unescaped_in_backquotes(node: SgNode) -> bool:
    # The kind first: it costs no copy of the text, which the walk asks of every node.
    if node.kind() not in {"word", "string_content"}:
        return False
    return re.search(r"\\[`$\\]", node.text()) is not None and any(
        ancestor.kind() == "command_substitution" and ancestor.text()[0] == "`"
        for ancestor in node.ancestors()
    )


# A delimiter quoted in any way, even by a backslash, stops bash expanding the body.
def _quoted_heredoc(body: SgNode) -> bool:
    redirect = body.parent()
    assert redirect is not None, f"a heredoc body outside a redirection: {body}"
    return any(
        child.kind() == "heredoc_start" and any(c in child.text() for c in "'\"\\")
        for child in redirect.children()
    )


_NO_PROGRAM = Program()


# The variables the command sets in ways the reader does not follow, through the
# programs it runs in turn, as eval in `builtin eval`; None for any.
def _variables_set(words: list[str]) -> list[str] | None:
    found: list[str] = []
    for position in sorted(lead_positions(words)):
        known = PROGRAMS.get(program_name(words[position]), _NO_PROGRAM)
        if known.sets_any_variable:
            return None
        elif known.sets_variables is None:
            continue
        own = words[position + 1 :]
        # Spares reading the arguments of a program that no option makes set one.
        option = (
            Suffix(own, known).held(known.sets_variables_with)
            if known.sets_variables_with
            else None
        )
        # A name given in the option's word, as `-vx`, is not among the words.
        if option is not None and option not in own:
            return None
        elif not known.sets_variables_with or option is not None:
            named = (word for word in own if VARIABLE_NAME.fullmatch(word))
            found += [*known.sets_variables, *named]
    return found


# The variables the loop's body sets, its own included; None for any. A name known only
# once a word is expanded, as in `read $name`, is missed.
def _loop_variables(loop: SgNode) -> list[str] | None:
    names: list[str] = []
    variable = loop.field("variable")
    if variable is not None:
        names.append(variable.text())
    for assignment_node in loop.find_all(kind="variable_assignment"):
        name = assignment_node.field("name")
        assert name is not None, "tree-sitter-bash gave an assignment no name"
        names.append(name.text())
    for command in loop.find_all(kind="command"):
        set_here = _variables_set(
            [
                child.text()
                for child in command.children()
                if child.is_named()
                and child.kind() != "variable_assignment"
                and child.kind() not in _REDIRECTS
            ]
        )
        if set_here is None:
            return None
        names += set_here
    return names


# The simple command node spells, given the redirections moved to it from the list or
# pipeline it ends, and the nodes left to visit for the commands its words nest; why
# francis did not expand some of its words goes to unread.
def _simple_command(
    node: SgNode,
    context: _Context,
    moved: list[SgNode],
    unread: list[str],
) -> tuple[SimpleCommand, list[SgNode]]:
    directories = list(context.directories)
    if node.kind() == "redirected_statement":
        body = node.field("body")
        redirects = [
            *(child for child in node.children() if child.kind() in _REDIRECTS),
            *moved,
        ]
        if body is None or body.kind() != "command":
            # A compound statement, or redirections alone as `> f`: keep their targets.
            targets, outputs, _ = _redirect_targets(
                redirects, context.variables, unread
            )
            command = SimpleCommand(
                [],
                targets,
                outputs,
                directories,
                dict(context.variables),
                word_directories=[directories],
                in_unknown_directory=context.in_unknown_directory,
                after_alias_change=context.after_alias_change,
            )
            return command, [*node.children(), *moved]
        visited = [*body.children(), *redirects]
    else:
        body, redirects, visited = node, list(moved), [*node.children(), *moved]
    parts, assigned, own_redirects = _body_parts(body, context.variables, unread)
    redirects += own_redirects
    words = [
        word
        for part in parts
        for word in expanded_words(part, context.variables, unread)
    ]
    targets, outputs, arguments = _redirect_targets(
        redirects, context.variables, unread
    )
    words += arguments
    words = _with_input_words(words)
    # Without a word, as in `x=$d/$f`, which tree-sitter-bash parses as a command
    # named `f`, the assignments are the shell's own.
    if not words:
        for name, value in assigned.items():
            context.assign(name, value)
    variables = context.variables | assigned | _leads(words)[1]
    command = SimpleCommand(
        words,
        targets,
        outputs,
        directories,
        variables,
        word_directories=_word_directories(words, directories, unread),
        in_unknown_directory=context.in_unknown_directory,
        after_alias_change=context.after_alias_change,
    )
    return command, visited


# The nodes of each word of the command body, the values its assignments give, and
# its redirections.
def _body_parts(
    body: SgNode, variables: dict[str, str], unread: list[str]
) -> tuple[list[list[SgNode]], dict[str, str], list[SgNode]]:
    parts: list[list[SgNode]] = []
    assigned: dict[str, str] = {}
    redirects: list[SgNode] = []
    # tree-sitter-bash ends a word at a backslash before a newline, where bash joins it
    # to the next line. _span costs time in proportion to the node's place in the text,
    # so here it is called only for a command that holds such a backslash.
    source = body.text()
    continued = "\\\n" in source
    offset = last_end = _span(body)[0] if continued else 0
    for group in _grouped(body.children()):
        child = group[0]
        kind = child.kind()
        following = [word_node(node) for node in group[1:]]
        if kind == "variable_assignment":
            # Set for the command alone, after its words are expanded.
            name, value = assignment(child, variables, unread, following)
            assigned[name] = value
        elif kind in _REDIRECTS:
            redirects.append(child)
        elif kind in {"command_name", "unset"} or child.is_named():
            part = [word_node(child), *following]
            joined = False
            if continued:
                start, end = _span(child)[0], _span(group[-1])[1]
                gap = source[last_end - offset : start - offset]
                joined = bool(_CONTINUATIONS.fullmatch(gap))
                last_end = end
            if joined:
                parts[-1] += part
            else:
                parts.append(part)
    return parts, assigned, redirects


# nodes, siblings in the text, grouped by the word they spell: a node right after one
# that ends with a `$` alone goes on with its word, as tree-sitter-bash parses
# `$d/$f` as `$d/$` and `f`, also in an assignment's value and a redirection's target.
def _grouped(nodes: list[SgNode]) -> list[list[SgNode]]:
    groups: list[list[SgNode]] = []
    for node in nodes:
        if (
            groups
            and _ends_with_lone_sign(groups[-1][-1])
            and _span(groups[-1][-1])[1] == _span(node)[0]
        ):
            groups[-1].append(node)
        else:
            groups.append([node])
    return groups


def _ends_with_lone_sign(node: SgNode) -> bool:
    last = (
        node.field("value") if node.kind() == "variable_assignment" else word_node(node)
    )
    return (
        last is not None
        and last.kind() == "concatenation"
        and last.children()[-1].kind() == "$"
    )


# The directories each word may be relative to, plus an entry past the last word for a
# text the last program runs. Words share one list object until a program names new
# directories, as `-C dir` does, so that a caller may key on the list and expand those
# words once.
def _word_directories(
    words: list[str], directories: list[Path], unread: list[str]
) -> list[list[Path]]:
    found: list[list[Path]] = []
    named_by: str | None = None
    # The position where the operands of the program that names directories start,
    # and their directories.
    moved: tuple[int, list[Path]] | None = None
    for position, word in enumerate(words):
        if moved is not None and position == moved[0]:
            directories, moved = moved[1], None
        found.append(directories)
        known = PROGRAMS.get(program_name(word))
        if moved is None and known and known.directory_options:
            named = working_directories(words, known, directories, position + 1)
            either = list(dict.fromkeys(directories + named))
            if either != directories:
                # The words after a second one are relative to a directory known
                # only as the line runs.
                if named_by is not None:
                    reason = (
                        "francis does not read two programs that change "
                        "directory in one command"
                    )
                    unread.append(unsupported_message(reason, f"{named_by} and {word}"))
                    return found + [[Path(UNKNOWN)]] * (len(words) - position)
                named_by = word
                start = next(operand_indices(words, known, position + 1), len(words))
                moved = start, either if known.keeps_start_directory else named
                directories = either
    found.append(directories if moved is None else moved[1])
    return found


# words, with UNKNOWN for the words a program such as xargs reads from its input
# and adds to the command it runs: after that command or, given replace_options,
# in place of the string they name, as `{}` in `xargs -I{} git {}`. BSD's -J
# replaces only a word that is the string alone: replacing it inside a word too
# adds effects, never removes one.
def _with_input_words(words: list[str]) -> list[str]:
    for position, program in enumerate(words):
        known = PROGRAMS.get(program_name(program))
        if known is not None and known.adds_input_words:
            start = next(operand_indices(words, known, position + 1), len(words))
            replaced = replaced_strings(words, known, position + 1)
            # xargs given no command runs echo.
            command = words[start:] or ["echo"]
            for string in replaced:
                command = [word.replace(string, UNKNOWN) for word in command]
            return [*words[:start], *command, *([] if replaced else [UNKNOWN])]
    return words


def _redirect_targets(
    redirects: list[SgNode], variables: dict[str, str], unread: list[str]
) -> tuple[list[str], list[str], list[str]]:
    targets: list[str] = []
    outputs: list[str] = []
    arguments: list[str] = []
    for redirect in (node for each in redirects for node in [each, *each.children()]):
        if redirect.kind() != "file_redirect":
            continue
        operator = next((c.text() for c in redirect.children() if not c.is_named()), "")
        parts = _grouped(
            [
                child
                for child in redirect.children()
                if child.is_named() and child.kind() != "file_descriptor"
            ]
        )
        if not parts:
            continue
        first, *rest = parts
        names_descriptor = operator in (">&", "<&") and (
            first[0].kind() == "number" or first[0].text() == "-"
        )
        if not names_descriptor:
            named = expanded_words(first, variables, unread)
            targets += named
            # `<` alone opens its file only for reading; `<>` opens it for writing too.
            if not operator.startswith("<") or operator == "<>":
                outputs += named
        arguments += (
            word for part in rest for word in expanded_words(part, variables, unread)
        )
    return targets, outputs, arguments


def _span(node: SgNode) -> tuple[int, int]:
    span = node.range()
    return span.start.index, span.end.index


def _enter_directories(
    command: SimpleCommand, context: _Context
) -> Literal["unknown", "unsupported"] | None:
    for position, name in command.words_as_programs():
        known = PROGRAMS.get(name)
        if known is None or not known.enters_operand:
            continue
        operands = operand_indices(command.words, known, position + 1)
        first = next(operands, None)
        target = (
            command.words[first] if first is not None else command.variables.get("HOME")
        )
        if target in ("-", None):
            return "unknown"
        entered = [
            path
            for base in context.directories
            for path in expanded_paths(target, base)
            # Not Path.exists, which raises where it may not look; os.path.exists
            # then answers False, and the cd may enter it.
            if is_directory(path) or not os.path.exists(path)  # noqa: PTH110
        ]
        directories = list(dict.fromkeys(context.directories + entered))
        if len(directories) > _MOST_DIRECTORIES:
            return "unsupported"
        context.directories = directories
        context.in_unknown_directory |= UNKNOWN in target
        # PWD names the directory entered or, if the cd fails, the one before.
        context.forget(list(SET_BY_CD))
    return None


# The texts command runs in turn, as a shell given -c or eval runs them, each with its
# directories, and whether one of its programs runs commands read from its input.
def _runs(command: SimpleCommand) -> tuple[list[tuple[str, list[Path]]], bool]:
    texts: list[tuple[str, list[Path]]] = []
    reads_input = False
    operands_run = False
    directories = command.word_directories
    leads = lead_positions(command.words)
    for position, name in command.words_as_programs():
        known = PROGRAMS.get(name)
        if known is None or (known.runs_operands_from is not None and operands_run):
            continue
        operands_run = operands_run or known.runs_operands_from is not None
        found, reads = nested_texts(command.words, known, position + 1)
        texts += ((text, directories[position + 1]) for text in found)
        reads_input = reads_input or (reads and position in leads)
    return texts, reads_input


# The positions of the programs a command runs in turn: its first word and the operand
# each wrapper runs, as sudo does. Only these read the command's input.
def lead_positions(words: list[str]) -> set[int]:
    return _leads(words)[0]


# The positions of every program a command runs in turn, the program xargs runs
# with the words it reads included, which reads no input of the command.
def run_positions(words: list[str]) -> set[int]:
    return _leads(words, through_input_words=True)[0]


# The lead positions of words, and the variables the wrappers among them set for
# the program they run, by the `NAME=value` operands env reads before it; with
# through_input_words, past the first operand of a program such as xargs too.
def _leads(
    words: list[str], *, through_input_words: bool = False
) -> tuple[set[int], dict[str, str]]:
    leads: set[int] = set()
    assigned: dict[str, str] = {}
    position = 0
    while position < len(words) and position not in leads:
        leads.add(position)
        known = PROGRAMS.get(program_name(words[position]))
        if known is not None and through_input_words and known.adds_input_words:
            position = next(operand_indices(words, known, position + 1), len(words))
        elif known is None or known.wrapped_operand is None:
            break
        else:
            operands = list(operand_indices(words, known, position + 1))
            if known.sets_variables_before_run:
                settings = list(
                    itertools.takewhile(lambda i: _ASSIGNED.match(words[i]), operands)
                )
                assigned |= {
                    name: value
                    for name, _, value in (words[i].partition("=") for i in settings)
                }
                operands = operands[len(settings) :]
            position = next(
                itertools.islice(operands, known.wrapped_operand, None), len(words)
            )
    return leads, assigned


# A setting variable keeping the value the environment gave is the user's own, as an
# editor the user chose, not one the line gives; one that a builtin such as source
# leaves unknown is taken to keep it rather than make every later git command unknown.
def _given_setting(
    command: SimpleCommand,
    environment: dict[str, str],
) -> set[Literal["unknown", "unsupported"]]:
    given: set[Literal["unknown", "unsupported"]] = set()
    for position, name in command.words_as_programs():
        known = PROGRAMS.get(name)
        if known is None:
            continue
        values = given_settings(command.words, known, position + 1)
        values += (
            value
            for variable in known.setting_variables & command.variables.keys()
            if (value := command.variables[variable]) != environment.get(variable)
            and not (value == UNKNOWN and variable in environment)
        )
        given.update(
            "unknown" if UNKNOWN in value else "unsupported" for value in values
        )
    return given
