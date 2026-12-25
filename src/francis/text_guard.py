# Judge a file edit by the text rules: only the breaches it adds count.
from pathlib import Path
from typing import NamedTuple

from francis.decision import Decision, policy_on_doubt
from francis.text_rules import RuleSet


class Replacement(NamedTuple):
    old: str
    new: str
    all_occurrences: bool = False


class WholeText(NamedTuple):
    text: str


class Replacements(NamedTuple):
    replacements: list[Replacement]


# An edit whose text the adapter cannot tell, as of a notebook's cells, which the
# key unsupported decides.
class Unread(NamedTuple):
    reason: str


FileEdit = WholeText | Replacements | Unread


def judge(
    rules_directory: Path, policy_path: Path, path: Path, edit: FileEdit
) -> tuple[Decision, str] | None:
    if isinstance(edit, Unread):
        unread = edit.reason
    else:
        try:
            found = _breaches(rules_directory, path, edit)
        except NotImplementedError as error:
            unread = str(error)
        else:
            if not found:
                return None
            return "deny", f"This text breaks the user's rules: {'; '.join(found)}."
    # Deferred: importing command_policy loads the table of programs, which only
    # an edit francis does not handle needs.
    from francis.command_policy import load_policy

    decision = load_policy(policy_path).unsupported
    if decision == "silent":
        return None
    return decision, f"{unread}; {policy_on_doubt(decision, 'such an edit', None)}"


def _breaches(
    rules_directory: Path, path: Path, edit: WholeText | Replacements
) -> list[str]:
    match edit:
        case WholeText(text):
            pieces = [(text, disk_text(path))]
        case Replacements(replacements):  # pragma: no branch: exhaustive
            disk = disk_text(path)
            whole = _replaced(disk, replacements)
            if whole is not None:
                pieces = [(whole, disk)]
            else:
                pieces = [(each.new, each.old) for each in replacements]
    return RuleSet(rules_directory).breaches(str(path), pieces)


def disk_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


# None when a replacement does not apply: its old text is missing, or occurs
# more than once without all_occurrences.
def _replaced(text: str, replacements: list[Replacement]) -> str | None:
    for replacement in replacements:
        count = text.count(replacement.old)
        if count == 0 or (count > 1 and not replacement.all_occurrences):
            return None
        text = text.replace(replacement.old, replacement.new)
    return text
