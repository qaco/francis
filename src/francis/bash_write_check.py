# Report the text a shell command added that breaks the text rules, in the git
# working trees it may write in: the command has already run, so nothing can be
# refused. Only the files that differ from HEAD before or after it are copied or
# read.
import contextlib
import os
import re
import shutil
import stat
import time
from collections.abc import Iterable, Iterator
from pathlib import Path

import msgspec

from francis import git
from francis.errors import noting


# The states hold copies of the user's files: only the user may read them, and a
# directory of states that is a link or another user's is refused.
def call_state(call: str) -> Path:
    root = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    directory = Path(root) / "francis" / "bash-write-trees"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    status = os.lstat(directory)
    if not stat.S_ISDIR(status.st_mode) or status.st_uid != os.getuid():
        raise PermissionError(f"{directory} is not a directory of the user's own")
    if stat.S_IMODE(status.st_mode) & 0o077:
        directory.chmod(0o700)
    return directory / f"call-{call}"


# Fields before the path in each `git status --porcelain=v2` entry kind: untracked
# (?), changed (1), unmerged (u); --no-renames rules out the kind naming two paths.
_FIELDS_BEFORE_PATH = {b"?": 1, b"1": 8, b"u": 10}


# HEAD's commit ("" before the first one) and the paths differing from it in the
# index or on disk. --no-optional-locks keeps git from rewriting the user's index.
def _head_and_differing(toplevel: str) -> tuple[str, set[str]]:
    options = [
        "--porcelain=v2",
        "--branch",
        # Counting commits ahead of or behind the upstream would walk the history.
        "--no-ahead-behind",
        "-z",
        "--no-renames",
        "--untracked-files=normal",
    ]
    status = git.run(toplevel, "--no-optional-locks", "status", *options)
    head = ""
    paths: list[str] = []
    for entry in status.split(b"\0")[:-1]:
        if entry.startswith(b"# branch.oid "):
            commit = entry.removeprefix(b"# branch.oid ").decode()
            head = "" if commit == "(initial)" else commit
        elif not entry.startswith(b"#"):
            fields = _FIELDS_BEFORE_PATH.get(entry[:1])
            assert fields is not None, f"git status lists an unknown entry {entry!r}"
            paths.append(os.fsdecode(entry.split(b" ", fields)[-1]))
    # git status lists an untracked directory whole, and its files are listed
    # apart: --untracked-files=all would bypass the untracked cache, costing a
    # large tree hundreds of milliseconds.
    directories = [path for path in paths if path.endswith("/")]
    if directories:
        paths += map(os.fsdecode, git.untracked(toplevel, directories))
    return head, {path.removesuffix("/") for path in paths if path not in directories}


# An entry of `git ls-files -z -v` whose tag marks it assume-unchanged (lower case)
# or skip-worktree (S), with the NUL that ends the entry before it.
_MARKED_ENTRY = re.compile(rb"\0[a-zS] ")


_MOST_MARKED_NAMED = 3


# Names the files the index marks assume-unchanged or skip-worktree, whose changes
# git status misses; None if none.
def _unchecked_marks(toplevel: str) -> str | None:
    listing = git.run(toplevel, "ls-files", "-z", "-v")
    # Searching takes a third of the time of splitting a large index's listing,
    # which is done only to name the files.
    if not _MARKED_ENTRY.search(b"\0" + listing):
        return None
    marked = [
        os.fsdecode(entry[2:])
        for entry in listing.split(b"\0")[:-1]
        if entry[:1].islower() or entry[:1] == b"S"
    ]
    named = ", ".join(marked[:_MOST_MARKED_NAMED])
    if len(marked) > _MOST_MARKED_NAMED:
        named += f" and {len(marked) - _MOST_MARKED_NAMED} more"
    return (
        f"francis does not judge the files the index of {toplevel} marks "
        f"assume-unchanged or skip-worktree: {named}"
    )


# A working tree as recorded before the command; the copy of files[i] is named i.
# large: the size and the modification time of each file that differs from HEAD
# but is too large to copy.
class _Record(msgspec.Struct, frozen=True):
    toplevel: str
    head: str
    files: list[str]
    large: dict[str, tuple[int, int]]


# What record_trees leaves for judge_trees: the working trees as they were before the
# command, and the texts of the command whose writes the reading cannot locate.
class _State(msgspec.Struct, frozen=True):
    trees: list[_Record]
    unlocated: list[str]


# Past this many bytes a file is neither copied nor judged: a text written by hand
# is smaller, and a dataset or a dump would cost its size to copy and to read.
_MOST_JUDGED = 1 << 20


# The size and the modification time of each of paths under toplevel too large to
# judge.
def _large(toplevel: str, paths: Iterable[str]) -> dict[str, tuple[int, int]]:
    found: dict[str, tuple[int, int]] = {}
    for path in paths:
        try:
            status = (Path(toplevel) / path).lstat()
        except OSError:
            continue
        if status.st_size > _MOST_JUDGED:
            found[path] = (status.st_size, status.st_mtime_ns)
    return found


# The bytes at path, or for a link the path it leads to, as git stores a link;
# None for a missing file, a directory (such as a nested repository) or an
# unreadable one.
def _content(path: Path) -> bytes | None:
    try:
        if path.is_symlink():
            return os.fsencode(path.readlink())
        return path.read_bytes() if path.is_file() else None
    except OSError:
        return None


def _committed(toplevel: str, commit: str, paths: list[str]) -> Iterator[bytes | None]:
    if not paths or not commit:
        yield from (None for _ in paths)
        return
    # NUL-separated, a path may hold a newline.
    names = b"".join(
        f"{commit}:".encode() + os.fsencode(path) + b"\0" for path in paths
    )
    output = git.run(toplevel, "cat-file", "--batch", "-Z", stdin=names)
    start = 0
    for _ in paths:
        # An answer with content is "<id> <type> <size>", NUL, the bytes, NUL;
        # any other is a header alone, NUL, as "<name> missing" or, from git
        # 2.54 on a gitlink, which names another repository's commit,
        # "<id> submodule".
        end = output.index(b"\0", start)
        match output[start:end].split():
            case [_, kind, size_field] if size_field.isdigit():
                size = int(size_field)
                start = end + 1 + size + 1
                yield output[end + 1 : end + 1 + size] if kind == b"blob" else None
            case _:
                start = end + 1
                yield None


# Before the command: copy into state each file that differs from HEAD in each
# working tree the command may write in when run from cwd.
def record_trees(state: Path, command: str, cwd: Path) -> None:
    # Deferred: judge_trees reads no command line, and these imports are slow.
    from francis.command_line.shell import is_directory, read
    from francis.command_line.writes import writes_nothing, written

    _remove_stale_states(state.parent)
    line = read(command, cwd)
    found = written(line)
    directories = {path if is_directory(path) else path.parent for path in found.files}
    directories.update(found.directories)
    # Wider than Written.undescribed, as this check only reports: any program not
    # known to write nothing may write under the directories it runs from.
    directories.update(
        directory
        for each in line.commands
        if not writes_nothing(each)
        for directory in each.directories
    )
    unlocated = [*found.unknown, *found.unsupported]
    if unlocated:
        directories.add(cwd)
    trees = (git.tree_of(directory) for directory in directories)
    toplevels = list(dict.fromkeys(str(tree) for tree in trees if tree is not None))

    # Copies are named by position, the tree's among the records and the file's
    # among its files, as a path may not make a file name; an unreadable file has none.
    recorded: list[_Record] = []
    state.mkdir()
    for toplevel in toplevels:
        with noting(Path(toplevel)):
            head, differing = _head_and_differing(toplevel)
        copies = state / str(len(recorded))
        copies.mkdir()
        large = _large(toplevel, differing)
        files = sorted(differing - large.keys())
        for number, path in enumerate(files):
            content = _content(Path(toplevel) / path)
            if content is not None:
                (copies / str(number)).write_bytes(content)
        recorded.append(_Record(toplevel, head, files, large))
    # Written last, and even with no tree: judge_trees tells the state missing, as
    # after a call that failed or ran out of time, from a command outside any tree.
    (state / "state.json").write_bytes(msgspec.json.encode(_State(recorded, unlocated)))


# After the command: the report on rule breaches since record_trees and on files
# left unjudged, or None; state is removed.
def judge_trees(rules_directory: Path, state: Path) -> str | None:
    if not (state / "state.json").exists():
        unfinished = (
            "francis did not check the text this command wrote: its check before "
            "the command did not finish"
        )
        return _reason([], [unfinished])
    try:
        saved = msgspec.json.decode((state / "state.json").read_bytes(), type=_State)
        changed: list[tuple[Path, str, str]] = []
        unchecked: list[str] = []
        if saved.unlocated:
            unchecked.append(
                "francis cannot tell where this command writes: "
                f"{'; '.join(saved.unlocated)}"
            )
        for number, record in enumerate(saved.trees):
            with noting(Path(record.toplevel)):
                texts_and_large = _changed_texts(record, state / str(number))
                note = (
                    _unchecked_marks(record.toplevel)
                    if texts_and_large and texts_and_large[0]
                    else None
                )
            if texts_and_large is None:
                unchecked.append(
                    f"francis did not check the text this command changed in "
                    f"{record.toplevel}: it moved HEAD, as a commit, a checkout, "
                    "a pull or a rebase does"
                )
            else:
                texts, large = texts_and_large
                changed += texts
                unchecked += [note] if note else []
                if large:
                    unchecked.append(
                        f"francis did not judge {', '.join(large)} in "
                        f"{record.toplevel}, of more than {_MOST_JUDGED} bytes"
                    )
    finally:
        shutil.rmtree(state)
    found: list[str] = []
    if changed:
        from francis.text_rules import RuleSet

        rules = RuleSet(rules_directory)
        for file, new, old in changed:
            try:
                found += (
                    f"{file}: {breach}"
                    for breach in rules.breaches(str(file), [(new, old)])
                )
            except NotImplementedError as error:
                unchecked.append(str(error))
    return _reason(found, unchecked)


# Each text file changed since record was made, with the text it holds and the
# text it held, and the files too large to judge that changed; None when HEAD
# moved since.
def _changed_texts(
    record: _Record, copies: Path
) -> tuple[list[tuple[Path, str, str]], list[str]] | None:
    toplevel = record.toplevel
    if not Path(toplevel).is_dir():
        return [], []
    head, differing = _head_and_differing(toplevel)
    if head != record.head:
        return None
    files = record.files
    now_large = _large(toplevel, differing)
    large = record.large.keys() | now_large.keys()
    # A file that did not differ before held what HEAD commits, which has not moved.
    unlisted = sorted(differing - set(files) - large)
    before = {
        path: _content(copies / str(number))
        for number, path in enumerate(files)
        if path not in large
    } | dict(zip(unlisted, _committed(toplevel, record.head, unlisted), strict=True))

    changed: list[tuple[Path, str, str]] = []
    for path, old_content in sorted(before.items()):
        new_content = _content(Path(toplevel) / path)
        if new_content is None or new_content == old_content:
            continue
        try:
            new = new_content.decode()
        except UnicodeDecodeError:
            continue
        try:
            old = old_content.decode() if old_content is not None else ""
        except UnicodeDecodeError:
            old = ""
        changed.append((Path(toplevel) / path, new, old))
    # A large file left as it was holds no text the command wrote.
    touched = (path for path in large if record.large.get(path) != now_large.get(path))
    return changed, sorted(touched)


# A call refused or interrupted after record_trees never reaches judge_trees; a day
# outlasts any call still waiting, even for the user's approval.
def _remove_stale_states(states: Path) -> None:
    stale_before = time.time() - 24 * 3600
    for state in states.iterdir():
        # Another session may remove the same state first; lstat keeps a link
        # among the states from being taken for a directory to remove.
        with contextlib.suppress(FileNotFoundError):
            status = os.lstat(state)
            if stat.S_ISDIR(status.st_mode) and status.st_mtime < stale_before:
                shutil.rmtree(state)


def _reason(found: list[str], unchecked: list[str]) -> str | None:
    told: list[str] = []
    if found:
        told.append(
            "Text that breaks the user's rules appeared while this command ran: "
            f"{'; '.join(found)}. Fix what you wrote; leave as is what the "
            "command brought in (copied, downloaded or restored) and what the "
            "user wrote meanwhile."
        )
    if unchecked:
        told.append(f"The check did not judge everything: {'; '.join(unchecked)}.")
    return " ".join(told) or None
