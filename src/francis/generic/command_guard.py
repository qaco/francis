# `francis generic command-guard POLICY`: judge a shell command by the user's policy.
from pathlib import Path

import msgspec

from francis.command_guard import judge
from francis.generic.protocol import answer
from francis.harness import read_call, working_directory


class _Request(msgspec.Struct, frozen=True):
    command: str
    cwd: str | None = None


def main(policy: str) -> None:
    request = read_call(_Request)
    answer(judge(Path(policy), request.command, working_directory(request.cwd)))
