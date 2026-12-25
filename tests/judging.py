# Helpers the guard tests share: the configuration they judge by, the guards'
# decisions asked of their core, and the cases every adapter must decide alike.
import os
import subprocess
import tempfile
from pathlib import Path

from francis import command_guard, emacs_lock_guard, run_caches, text_guard
from francis.git import tree_of
from francis.text_guard import FileEdit

# The directory a guard judges from unless a test names one: outside any git
# working tree, so that the configuration of the checkout running the tests,
# such as its git aliases, plays no part.
OUTSIDE_ANY_TREE = Path(tempfile.gettempdir())
assert tree_of(OUTSIDE_ANY_TREE) is None, (
    f"the tests judge from {OUTSIDE_ANY_TREE}, which lies in a git working tree"
)

DATA = Path(__file__).parent / "data"

# A character the text rules in tests/data refuse in any file.
EM = "\N{EM DASH}"

# One case per decision of the command guard, which every adapter must give alike.
COMMAND_GUARD_DECISIONS = [
    ("[git.deny]\npush = {}", "git push", "deny", "`git push`"),
    ("[git.ask]\npush = {}", "git push", "ask", "`git push`"),
    ('[ls.allow]\n"*" = {}', "ls", "allow", "`ls`"),
    ("[git.deny]\npush = {}", "ls", "silent", ""),
    ('unsupported = "ask"', "ls <> f", "ask", "francis does not parse this text"),
]

# For each configuration a hook declares: the variable a test sets to name its own
# (only these helpers read it, francis does not), and the default in tests/data.
_CONFIGURATIONS = {
    "POLICY": ("COMMAND_GUARD_POLICY", DATA / "policy.toml"),
    "RULES": ("TEXT_RULES", DATA / "text-rules"),
}


def git(directory: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=directory, capture_output=True, text=True, check=True
    ).stdout


def configuration(name: str) -> str:
    variable, default = _CONFIGURATIONS[name]
    return os.environ.get(variable, str(default))


def command_judgment(command: str, cwd: Path = OUTSIDE_ANY_TREE) -> tuple[str, str]:
    run_caches.clear()
    found = command_guard.judge(Path(configuration("POLICY")), command, cwd)
    return ("silent", "") if found is None else found


def command_decision(command: str, cwd: Path = OUTSIDE_ANY_TREE) -> str:
    return command_judgment(command, cwd)[0]


def lock_judgment(command: str, cwd: Path = OUTSIDE_ANY_TREE) -> tuple[str, str]:
    run_caches.clear()
    found = emacs_lock_guard.judge(Path(configuration("POLICY")), command, cwd)
    return ("silent", "") if found is None else found


def lock_decision(command: str, cwd: Path = OUTSIDE_ANY_TREE) -> str:
    return lock_judgment(command, cwd)[0]


def lock_edit_decision(path: Path) -> str:
    found = emacs_lock_guard.judge_edit(path)
    return "silent" if found is None else found[0]


def text_judgment(
    path: str | Path, edit: FileEdit, cwd: Path = OUTSIDE_ANY_TREE
) -> tuple[str, str]:
    run_caches.clear()
    rules, policy = Path(configuration("RULES")), Path(configuration("POLICY"))
    found = text_guard.judge(rules, policy, cwd / path, edit)
    return ("silent", "") if found is None else found


def text_decision(
    path: str | Path, edit: FileEdit, cwd: Path = OUTSIDE_ANY_TREE
) -> str:
    return text_judgment(path, edit, cwd)[0]
