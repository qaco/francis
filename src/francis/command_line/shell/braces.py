# Brace expansion, as bash expands `{a,b}` in a word.
import itertools
import math
import re
from typing import NamedTuple

from francis.command_line.shell.command import MOST_WORDS
from francis.command_line.unknown import unsupported_message

# Bounds on brace expansion, so that a word such as {a,b}{a,b}{a,b}... costs the
# guards little. Past them the word is unsupported rather than UNKNOWN: bash
# expands braces before the command runs, so its words are known.
_MOST_PIECES = 1_000_000
_DEEPEST_BRACES = 64

# The inside of a brace sequence, such as `1..5`, `a..e` or `0..10..2`.
_SEQUENCE = re.compile(r"(-?\d+|[A-Za-z])\.\.(-?\d+|[A-Za-z])(\.\.-?\d+)?")

# A part of a word, and whether braces and a tilde in it are text, as they are
# in quoted text and in a variable's value.
Piece = tuple[str, bool]


# Raises NotImplementedError on a brace sequence (`{1..3}`), which the reader
# does not expand, and on braces past MOST_WORDS, _MOST_PIECES or
# _DEEPEST_BRACES.
def brace_words(pieces: list[Piece]) -> list[list[Piece]]:
    tokens = [
        (part, quoted)
        for text, quoted in pieces
        for part in ([text] if quoted else re.split(r"([{},])", text))
        if part or quoted
    ]
    closings: dict[int, int] = {}
    commas: dict[int, list[int]] = {}
    opened: list[int] = []
    for i, (text, quoted) in enumerate(tokens):
        if quoted:
            continue
        if text == "{":
            opened.append(i)
            commas[i] = []
        elif text == "," and opened:
            commas[opened[-1]].append(i)
        elif text == "}" and opened:
            closings[opened.pop()] = i
    return _expanded(_Braces(tokens, closings, commas), 0, len(tokens), 0)


# The tokens of a word and, for each pair of braces keyed by the index of its
# opening, the index of its closing and those of the commas at its own level.
class _Braces(NamedTuple):
    tokens: list[Piece]
    closings: dict[int, int]
    commas: dict[int, list[int]]


# The words tokens[start:end] of braces expand to, braces depth levels down.
def _expanded(braces: _Braces, start: int, end: int, depth: int) -> list[list[Piece]]:
    # For each part of the text, the words it expands to, each a list of pieces.
    parts: list[list[list[Piece]]] = []
    i = start
    while i < end:
        closing = braces.closings.get(i)
        choices = (
            _brace_choices(braces, i, closing, depth) if closing is not None else None
        )
        if closing is None or choices is None:
            parts.append([[braces.tokens[i]]])
            i += 1
        else:
            parts.append(choices)
            i = closing + 1
    count = math.prod(len(choices) for choices in parts)
    if count > MOST_WORDS or count * (end - start) > _MOST_PIECES:
        reason = (
            f"francis does not read braces that expand to more than {MOST_WORDS} "
            f"words or {_MOST_PIECES} pieces"
        )
        whole_word = "".join(text for text, _ in braces.tokens)
        raise NotImplementedError(unsupported_message(reason, whole_word))
    return [list(itertools.chain(*product)) for product in itertools.product(*parts)]


# None when bash reads the pair as text, since no comma sits at its level.
def _brace_choices(
    braces: _Braces, opening: int, closing: int, depth: int
) -> list[list[Piece]] | None:
    if depth >= _DEEPEST_BRACES:
        reason = (
            f"francis does not read braces that nest more than {_DEEPEST_BRACES} deep"
        )
        whole_word = "".join(text for text, _ in braces.tokens)
        raise NotImplementedError(unsupported_message(reason, whole_word))
    commas = braces.commas[opening]
    if commas:
        bounds = [opening, *commas, closing]
        return [
            word
            for low, high in itertools.pairwise(bounds)
            for word in _expanded(braces, low + 1, high, depth + 1)
        ]
    inside = "".join(text for text, _ in braces.tokens[opening + 1 : closing])
    if _SEQUENCE.fullmatch(inside):
        message = f"francis does not read brace sequences: {{{inside}}}"
        raise NotImplementedError(message)
    return None
