# PreToolUse hook of Claude Code: refuse an edit that breaks the user's text rules.
import re
from pathlib import Path

from francis.claude.protocol import (
    EDITING_TOOLS,
    Edit,
    MultiEdit,
    NotebookEdit,
    Write,
    answer,
    edited_file,
    editing_inputs,
    read_event,
)
from francis.text_guard import (
    FileEdit,
    Replacement,
    Replacements,
    Unread,
    WholeText,
    disk_text,
    judge,
)
from francis.text_rules import notebook_not_read

_STRAIGHTENED = str.maketrans(
    {"\N{LEFT SINGLE QUOTATION MARK}": "'", "\N{RIGHT SINGLE QUOTATION MARK}": "'"}
    | {"\N{LEFT DOUBLE QUOTATION MARK}": '"', "\N{RIGHT DOUBLE QUOTATION MARK}": '"'}
)

_ESCAPE = re.compile(r"\\u([0-9a-fA-F]{4})")


# Whether Claude Code's Edit may apply to disk an edit of old, which disk does not
# hold as written, by finding old spelled otherwise there: with curly quotes for
# straight ones, with the characters that `\uXXXX` escapes in old stand for, or with
# such escapes for characters past ASCII. It then writes the new text spelled as
# disk is. The escapes are taken to match whenever disk holds one, which only adds
# doubts.
def _spelled_otherwise(old: str, disk: str) -> bool:
    decoded = _ESCAPE.sub(lambda escape: chr(int(escape[1], 16)), old)
    return old not in disk and (
        old.translate(_STRAIGHTENED) in disk.translate(_STRAIGHTENED)
        or decoded in disk
        or (not old.isascii() and "\\u" in disk)
    )


# The edits Claude Code may make of inputs to the file at path: an Edit that empties
# a line may also delete its newline, which a blank line kept or not changes the
# reading of, as of Markdown; francis judges both.
def _file_edits(
    inputs: Write | Edit | MultiEdit | NotebookEdit, path: Path
) -> list[FileEdit]:
    match inputs:
        case Write():
            return [WholeText(inputs.content)]
        case Edit() | MultiEdit():
            edits = inputs.edits if isinstance(inputs, MultiEdit) else [inputs]
            as_given = [
                Replacement(edit.old_string, edit.new_string, edit.replace_all)
                for edit in edits
            ]
            disk = disk_text(path)
            # Claude Code still writes the new text, which the rules judge first.
            if any(_spelled_otherwise(edit.old_string, disk) for edit in edits):
                reason = (
                    "francis does not read an edit that Claude Code applies to text "
                    "the file spells otherwise, with curly quotes or \\uXXXX escapes"
                )
                return [Replacements(as_given), Unread(reason)]
            with_newlines = [
                Replacement(each.old + "\n", each.new, each.all_occurrences)
                if not each.new and not each.old.endswith("\n")
                else each
                for each in as_given
            ]
            found: list[FileEdit] = [Replacements(as_given)]
            if with_newlines != as_given:
                found.append(Replacements(with_newlines))
            return found
        case NotebookEdit():  # pragma: no branch: exhaustive
            return [Unread(str(notebook_not_read(str(path))))]


# The edits _file_edits gives are readings of one edit, so the first that the rules
# or the key unsupported decide on decides.
def main(rules: str, policy: str) -> None:
    event = read_event()
    if event.tool_name not in EDITING_TOOLS:
        return
    inputs = editing_inputs(event)
    path = edited_file(event, inputs)
    judgments = (
        judge(Path(rules), Path(policy), path, edit)
        for edit in _file_edits(inputs, path)
    )
    judgment = next((each for each in judgments if each is not None), None)
    if judgment is not None:
        answer(*judgment)
