# Running git, and finding the working tree a directory lies in.
import os
import subprocess
from collections.abc import Iterable
from pathlib import Path

from francis.run_caches import per_run

# Variables git runs with besides the process's own, which `francis check policy`
# sets so that git reads no configuration of the machine, while the guards compare
# the variables a line sets with the process's own.
environment: dict[str, str] = {}


# A git that hangs is not bounded here: what runs the hook, as an agent's harness
# does, bounds the whole hook.
def run(directory: str | Path, *args: str, stdin: bytes | None = None) -> bytes:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=directory,
            input=stdin,
            capture_output=True,
            check=True,
            env=os.environ | environment,
        ).stdout
    except subprocess.CalledProcessError as error:
        error.add_note(os.fsdecode(error.stderr).strip())
        raise


# The files under directories that git neither tracks nor ignores, relative to
# toplevel, a nested repository as its directory with a "/" after; options are
# more ls-files options. A directory is matched as written, not as a pattern.
def untracked(
    toplevel: str | Path, directories: Iterable[str | Path], *options: str
) -> list[bytes]:
    listing = run(
        toplevel,
        "--literal-pathspecs",
        "ls-files",
        "-z",
        "--others",
        "--exclude-standard",
        *options,
        "--",
        *map(str, directories),
    )
    return listing.split(b"\0")[:-1]


# Raises as run does when git fails, outside any tree among other causes. options
# has no default: the cache would key a call without it apart from one with ().
@per_run
def _toplevel(directory: str | Path, options: tuple[str, ...]) -> Path:
    found = run(directory, *options, "rev-parse", "--show-toplevel")
    return Path(found.decode().removesuffix("\n"))


# As _toplevel, or None where it raises, outside any tree among other causes,
# which the cache does not keep.
def toplevel(directory: str | Path, options: tuple[str, ...]) -> Path | None:
    try:
        return _toplevel(directory, options)
    except (subprocess.CalledProcessError, OSError):
        return None


# A tree git finds only through its environment, as GIT_DIR sets it, with no
# ".git" above directory, counts as none. A ".git" that git cannot read, as one
# naming a removed repository, raises as run does rather than count as none.
def tree_of(directory: Path) -> Path | None:
    normalized = Path(os.path.realpath(directory))
    for parent in [normalized, *normalized.parents]:
        # Not Path.exists: before Python 3.14, it raises on a path inside a
        # directory the user cannot look into.
        if os.path.exists(parent / ".git"):  # noqa: PTH110
            return _toplevel(parent, ())
    return None
