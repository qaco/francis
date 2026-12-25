# Whether a shell command or an edit may write a file with an unsaved Emacs buffer,
# which Emacs marks by a symlink ".#<name>" next to the file.
import os
from pathlib import Path

from francis.decision import Decision, Doubt, most_severe, policy_on_doubt

# The most entries walked outside working trees or listed by git, past which no other
# tree is looked through: walking a home directory, or listing many large working
# trees, takes seconds.
_MOST_LOOKED_AT = 200_000


# Deny a command run from cwd that may write a file with an unsaved buffer. The key
# unknown of the policy at policy_path decides on what the guard cannot tell, and the
# key unsupported decides on what francis does not handle.
def judge(policy_path: Path, command: str, cwd: Path) -> tuple[Decision, str] | None:
    from francis.command_line.shell import read
    from francis.command_line.writes import written
    from francis.command_policy import load_policy

    found_written = written(read(command, cwd))
    directories = _outermost(found_written.directories)
    listed, unlooked = _lock_candidates(directories) if directories else ([], None)
    if found := _first_unsaved([*found_written.files, *listed]):
        return "deny", _unsaved_reason(*found)
    doubts: dict[Doubt, str] = {}
    undescribed = _outermost(found_written.undescribed)
    if found_written.unknown:
        texts = "; ".join(
            f"`{text.strip()}`" for text in dict.fromkeys(found_written.unknown)
        )
        doubts["unknown"] = f"The guard cannot tell what {texts} writes."
    elif unlooked is not None:
        doubts["unknown"] = _unlooked_reason(directories, unlooked)
    # A program the table does not describe may write any file under the directories
    # it runs from. Most commands run one, so these are looked through last, and only
    # when the policy's key unknown is not silent: reading the policy costs less than
    # listing a large tree.
    elif undescribed and load_policy(policy_path).on("unknown") != "silent":
        under, unlooked_under = _lock_candidates(undescribed)
        if unsaved := _first_unsaved(under):
            doubts["unknown"] = (
                "The command runs a program that may write any file under the "
                f"directory it runs from, and {_unsaved_reason(*unsaved)}"
            )
        elif unlooked_under is not None:
            doubts["unknown"] = _unlooked_reason(undescribed, unlooked_under)
    if found_written.unsupported:
        messages = "; ".join(dict.fromkeys(found_written.unsupported))
        doubts["unsupported"] = (
            f"francis does not handle part of the command: {messages}."
        )
    if not doubts:
        return None
    policy = load_policy(policy_path)
    decided = most_severe([(policy.on(key), reason) for key, reason in doubts.items()])
    if decided is None:
        return None
    decision, reasons = decided
    ending = policy_on_doubt(
        decision, "such a command", "rewrite it so that it names the files it writes"
    )
    return decision, (
        f"{' '.join(reasons)} As the command may write a file that has an unsaved "
        f"Emacs buffer, {ending}"
    )


def _outermost(directories: list[Path]) -> list[Path]:
    given = set(directories)
    return [
        directory
        for directory in dict.fromkeys(directories)
        if not any(parent in given for parent in directory.parents)
    ]


# For each ".#<name>" entry under directories, which may be a lock, the file <name>
# next to it, and why the guard cannot look through them all, if it cannot.
def _lock_candidates(directories: list[Path]) -> tuple[list[Path], str | None]:
    # Deferred: an edit and most commands need neither subprocess nor git.
    import subprocess

    from francis import git

    locks: list[Path] = []
    unlooked: str | None = None
    looked_at = 0
    too_many = f"it would look at more than {_MOST_LOOKED_AT} entries"
    # Grouped by working tree, for one git listing per tree.
    trees: dict[Path, list[Path]] = {}
    # Git's own directory holds no file a buffer visits.
    for current in (directory for directory in directories if directory.name != ".git"):
        try:
            tree = git.tree_of(current)
        except subprocess.CalledProcessError as error:
            unlooked = f"git cannot find its working tree ({_git_says(error.stderr)})"
            continue
        if tree is not None:
            trees.setdefault(tree, []).append(current)
        else:
            for root, subdirectories, names in os.walk(current):
                looked_at += len(subdirectories) + len(names)
                if looked_at > _MOST_LOOKED_AT:
                    unlooked = too_many
                    break
                subdirectories[:] = [name for name in subdirectories if name != ".git"]
                locks += (Path(root) / name for name in names if name.startswith(".#"))
    for toplevel, tree_directories in trees.items():
        # Checked before listing: the locks of a tree listed whole are all known.
        if looked_at > _MOST_LOOKED_AT:
            unlooked = too_many
            break
        tree_locks, unlisted, listed = _listed_locks(toplevel, tree_directories)
        looked_at += listed
        locks += tree_locks
        unlooked = unlisted or unlooked
    return [lock.parent / lock.name.removeprefix(".#") for lock in locks], unlooked


# What git said of a failure on stderr, on one line, to quote in a reason.
def _git_says(stderr: bytes) -> str:
    return " ".join(os.fsdecode(stderr).split())


# The locks git lists under directories of the working tree toplevel, why the guard
# cannot list them all, if it cannot, and how many entries git listed. A lock under
# an ignored directory, such as build, is missed: listing ignored files too costs
# about 20 ms per 7,000 of them, on each command that rewrites a directory.
def _listed_locks(
    toplevel: Path, directories: list[Path]
) -> tuple[list[Path], str | None, int]:
    # Deferred, as the import of git in _lock_candidates.
    import subprocess

    from francis import git

    # Spares listing a tree with submodules, whose locks git does not list in full.
    if (toplevel / ".gitmodules").exists():
        return [], f"{toplevel} holds submodules", 0
    unlisted: str | None = None
    try:
        listing = git.untracked(toplevel, directories, "--exclude=!.#*")
        # Tracked files too, as `git add -A` may have staged a lock. Each entry is
        # its mode, object and stage, then a tab and its path.
        tracked = git.run(
            toplevel,
            "--literal-pathspecs",
            "ls-files",
            "-z",
            "--stage",
            "--",
            *map(str, directories),
        ).split(b"\0")[:-1]
    except subprocess.CalledProcessError as error:
        return [], f"git cannot list their files ({_git_says(error.stderr)})", 0
    # git records a tracked nested repository as a gitlink, of mode 160000.
    if gitlink := next((each for each in tracked if each.startswith(b"160000 ")), None):
        nested = toplevel / os.fsdecode(gitlink.partition(b"\t")[2])
        unlisted = f"{nested} is a repository of its own"
    listed = len(listing) + len(tracked)
    # Testing for ".#" first spares splitting most entries of a large tree.
    listing += (each.partition(b"\t")[2] for each in tracked if b".#" in each)
    locks: list[Path] = []
    for entry in listing:
        # git lists an untracked nested repository as its directory.
        if entry.endswith(b"/"):
            unlisted = f"{toplevel / os.fsdecode(entry)} is a repository of its own"
        # Only a lock becomes a Path, as a tree may hold many files.
        elif os.path.basename(entry).startswith(b".#"):  # noqa: PTH119
            locks.append(toplevel / os.fsdecode(entry))
    return locks, unlisted, listed


def judge_edit(path: Path) -> tuple[Decision, str] | None:
    found = _first_unsaved([path])
    return None if found is None else ("deny", _unsaved_reason(*found))


# Emacs puts the lock of a link next to the file the link leads to.
def _first_unsaved(files: list[Path]) -> tuple[Path, Path] | None:
    for file in dict.fromkeys(files):
        for path in dict.fromkeys([file, Path(os.path.realpath(file))]):
            # Not with_name, which rejects "/", nor Path.is_symlink, which raises on
            # a name too long for the file system.
            lock = path.parent / (".#" + path.name)
            if os.path.islink(lock):  # noqa: PTH114
                return file, lock
    return None


def _unlooked_reason(directories: list[Path], cause: str) -> str:
    listed = ", ".join(str(directory) for directory in directories)
    return f"The guard cannot look through {listed} for unsaved Emacs buffers: {cause}."


def _unsaved_reason(file: Path, lock: Path) -> str:
    return (
        f"{file} has an unsaved Emacs buffer (lock {lock}). "
        "Ask the user to save it in Emacs (C-x C-s), then retry."
    )
