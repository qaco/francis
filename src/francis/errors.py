# Name where a failure comes from, so that the error says what to fix.
import contextlib
from collections.abc import Generator
from pathlib import Path


@contextlib.contextmanager
def noted(note: str) -> Generator[None]:
    try:
        yield
    except BaseException as error:
        error.add_note(note)
        raise


def noting(path: Path) -> contextlib.AbstractContextManager[None]:
    return noted(f"while reading {path}")
