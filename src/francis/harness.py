# What every adapter reads from the agent's harness and writes back to it, alike.
import sys
from pathlib import Path
from typing import TypeVar

import msgspec

_Call = TypeVar("_Call")


def read_call(kind: type[_Call]) -> _Call:
    return msgspec.json.decode(sys.stdin.buffer.read(), type=kind)


def working_directory(cwd: str | None) -> Path:
    return Path(cwd or ".")


def named_file(cwd: str | None, path: str) -> Path:
    return working_directory(cwd) / path


def readable(reason: str) -> str:
    return reason.encode("utf-8", "surrogateescape").decode("utf-8", "backslashreplace")


def write_answer(answer: object) -> None:
    sys.stdout.buffer.write(msgspec.json.encode(answer) + b"\n")
