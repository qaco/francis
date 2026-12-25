# The JSON answer the generic adapter's commands write, as the README documents it.
from typing import Literal

import msgspec

from francis.decision import Verdict
from francis.harness import readable, write_answer


class _Answer(msgspec.Struct):
    decision: Verdict | Literal["silent"]
    reason: str


def answer(judgment: tuple[Verdict, str] | None) -> None:
    found = (
        _Answer("silent", "")
        if judgment is None
        else _Answer(judgment[0], readable(judgment[1]))
    )
    write_answer(found)
