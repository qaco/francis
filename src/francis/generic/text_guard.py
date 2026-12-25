# `francis generic text-guard RULES POLICY`: judge an edit by the user's text rules.
from pathlib import Path

import msgspec

from francis.generic.protocol import answer
from francis.harness import named_file, read_call
from francis.text_guard import (
    FileEdit,
    Replacement,
    Replacements,
    WholeText,
    judge,
)


class _Text(msgspec.Struct, frozen=True, tag_field="kind", tag="text"):
    text: str


class _Replacement(msgspec.Struct, frozen=True):
    old: str
    new: str
    all_occurrences: bool = False


class _Replacements(msgspec.Struct, frozen=True, tag_field="kind", tag="replacements"):
    replacements: list[_Replacement]


class _Request(msgspec.Struct, frozen=True):
    path: str
    edit: _Text | _Replacements
    cwd: str | None = None


def _file_edit(given: _Text | _Replacements) -> FileEdit:
    match given:
        case _Text(text):
            return WholeText(text)
        case _Replacements(replacements):  # pragma: no branch: exhaustive
            return Replacements(
                [
                    Replacement(each.old, each.new, each.all_occurrences)
                    for each in replacements
                ]
            )


def main(rules: str, policy: str) -> None:
    request = read_call(_Request)
    path = named_file(request.cwd, request.path)
    answer(judge(Path(rules), Path(policy), path, _file_edit(request.edit)))
