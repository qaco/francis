# Expand the words of a command as bash does: quotes, escapes, variables, braces and
# a leading tilde.
import re
from pathlib import Path

from ast_grep_py import SgNode

from francis.command_line.shell.braces import Piece, brace_words
from francis.command_line.unknown import UNKNOWN, unsupported_message

# Marks where bash splits a word: the blanks of a value outside quotes. A command that
# writes this control character is split there too, which only adds words.
_FIELD_BREAK = "\x1f"

VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ASSIGNMENT_TILDE = re.compile(VARIABLE_NAME.pattern + r"=([^:]*:)*~")

# The parameter a `$` expands: a variable's name, or the sign or digit of a special
# or positional parameter.
_PARAMETER = re.compile(VARIABLE_NAME.pattern + r"|[0-9?@#*!$-]")


# The node of a word: tree-sitter-bash wraps the first word of a command in a
# command_name node.
def word_node(node: SgNode) -> SgNode:
    return node.children()[0] if node.kind() == "command_name" else node


# The words that nodes, the parts of one word of a command, expand to; text known only
# as the command runs is UNKNOWN, and so is a word francis does not expand, whose
# reason goes to unread.
def expanded_words(
    nodes: list[SgNode], variables: dict[str, str], unread: list[str]
) -> list[str]:
    found: list[str] = []
    try:
        written = _word_pieces(nodes, variables, split=True)
        for pieces in brace_words(written):
            fields = _text(pieces).split(_FIELD_BREAK)
            found += (
                field
                for field, quoted in zip(fields, _quoted_fields(pieces), strict=True)
                if field or quoted
            )
    except NotImplementedError as error:
        unread.append(str(error))
        return [UNKNOWN]
    return found


# The pieces nodes, the parts of one word, spell. A part that ends with a `$` alone
# is followed by the parameter that `$` expands, which tree-sitter-bash parses as a
# word apart, as `f.txt` in `$d/$f.txt`.
def _word_pieces(
    nodes: list[SgNode], variables: dict[str, str], *, split: bool
) -> list[Piece]:
    written: list[Piece] = []
    for node in nodes:
        text = node.text()
        if (
            written[-1:] == [("$", False)]
            and node.kind() == "word"
            and (parameter := _PARAMETER.match(text))
        ):
            written.pop()
            value = variables.get(parameter[0], UNKNOWN)
            written += _value_pieces(value, split=split)
            written += _unquoted_pieces(text[parameter.end() :])
        else:
            written += _pieces(node, variables, split=split)
    return written


# Whether each field of pieces, split at _FIELD_BREAK, holds an empty piece, which only
# quotes make.
def _quoted_fields(pieces: list[Piece]) -> list[bool]:
    quoted = [False]
    for piece, _ in pieces:
        quoted[-1] = quoted[-1] or not piece
        quoted += [False] * piece.count(_FIELD_BREAK)
    return quoted


# The text of pieces; a `~` alone or a leading `~/` outside quotes becomes $HOME.
def _text(pieces: list[Piece]) -> str:
    text = "".join(piece for piece, _ in pieces)
    first, quoted = pieces[0] if pieces else ("", True)
    # Bash expands a tilde after the `=` of a word shaped as an assignment, or after
    # a `:` in its value, as in `dd of=~/x`.
    if not quoted and _ASSIGNMENT_TILDE.match(first):
        reason = "francis does not read a tilde after `=` or `:`"
        raise NotImplementedError(unsupported_message(reason, text))
    if quoted or not first.startswith("~"):
        return text
    elif first.startswith("~/") or (first == "~" and len(pieces) == 1):
        return str(Path.home()) + text[1:]
    else:
        reason = "francis does not read this tilde prefix"
        raise NotImplementedError(unsupported_message(reason, text))


# The pieces node spells, before braces are expanded; with split, each run of blanks
# in a value becomes a _FIELD_BREAK.
def _pieces(node: SgNode, variables: dict[str, str], *, split: bool) -> list[Piece]:
    kind = node.kind()
    text = node.text()
    if kind == "raw_string":
        return [(text[1:-1], True)]
    elif kind == "ansi_c_string":
        if "\\" in text:
            reason = "francis does not read the escapes of $'...'"
            raise NotImplementedError(unsupported_message(reason, text))
        return [(text[2:-1], True)]
    elif kind == "string":
        return _string_pieces(node, variables)
    # Bash reads $"..." as "..." in a locale without translations.
    elif kind == "translated_string":
        string = next(child for child in node.children() if child.kind() == "string")
        return _string_pieces(string, variables)
    # tree-sitter-bash parses `$ git` as an expansion.
    elif kind == "simple_expansion" and re.search(r"\$\s", text):
        reason = "francis does not read a `$` before a blank"
        raise NotImplementedError(unsupported_message(reason, text))
    elif kind in ("simple_expansion", "expansion"):
        return _value_pieces(_variable(node, variables), split=split)
    elif kind in (
        "command_substitution",
        "process_substitution",
        "arithmetic_expansion",
    ):
        return [(UNKNOWN, True)]
    elif kind == "concatenation":
        return [
            piece
            for child in node.children()
            for piece in _pieces(child, variables, split=split)
        ]
    else:
        return _unquoted_pieces(text)


# Quoted, as bash expands braces before variables.
def _value_pieces(value: str, *, split: bool) -> list[Piece]:
    if split:
        value = re.sub(r"[ \t\n]+", _FIELD_BREAK, value)
    return [(value, True)] if value else []


# tree-sitter-bash puts the spaces before an expansion in a string inside its node.
def _string_pieces(node: SgNode, variables: dict[str, str]) -> list[Piece]:
    pieces: list[Piece] = [("", True)]
    for child in node.children():
        text = child.text()
        if not child.is_named():
            if text != '"':
                pieces.append((text, True))
        elif child.kind() == "string_content":
            pieces.append((_double_quoted(text), True))
        else:
            spaces = text[: len(text) - len(text.lstrip())]
            pieces.append((spaces, True))
            parts = _pieces(child, variables, split=False)
            pieces += ((part, True) for part, _ in parts)
    return pieces


# A backslash quotes the next character, except a newline, which bash removes with it.
def _unquoted_pieces(text: str) -> list[Piece]:
    pieces: list[Piece] = []
    for match in re.finditer(r"\\(.)|[^\\]+|\\", text, flags=re.DOTALL):
        if match[1] is None:
            pieces.append((match[0], False))
        elif match[1] != "\n":
            pieces.append((match[1], True))
    return pieces


# In double quotes, bash keeps a backslash before any character but these five.
def _double_quoted(text: str) -> str:
    return re.sub(r'\\([$`"\\\n])', lambda m: "" if m[1] == "\n" else m[1], text)


# The value of a variable `$x` or `${x}` expands to; UNKNOWN for any other
# expansion, as `${!x}` or `${#x}`, which the reader does not compute.
def _variable(node: SgNode, variables: dict[str, str]) -> str:
    named = [child for child in node.children() if child.is_named()]
    # In a string, the first sign holds the blanks before the expansion.
    signs = [child.text().lstrip() for child in node.children() if not child.is_named()]
    if (
        len(named) == 1
        and named[0].kind() == "variable_name"
        and signs in (["$"], ["${", "}"])
    ):
        return variables.get(named[0].text(), UNKNOWN)
    return UNKNOWN


# Bash neither splits an assignment's value nor expands its braces. following: the
# nodes after node that its value goes on with. A value francis does not expand is
# UNKNOWN, and its reason goes to unread.
def assignment(
    node: SgNode,
    variables: dict[str, str],
    unread: list[str],
    following: list[SgNode] | None = None,
) -> tuple[str, str]:
    name = node.field("name")
    value = node.field("value")
    try:
        if value is None:
            pieces = []
        elif value.kind() == "array":
            pieces = [(UNKNOWN, True)]
        else:
            pieces = _word_pieces([value, *(following or [])], variables, split=False)
        text = _text(pieces)
    except NotImplementedError as error:
        unread.append(str(error))
        text = UNKNOWN
    return (name.text() if name is not None else ""), text
