# What the francis command runs: the core's own commands and each adapter's.
from typing import NamedTuple

FAILED = 1


class Command(NamedTuple):
    # The module whose main(*paths) runs it and returns its exit status, None for 0.
    module: str
    # The names the usage shows for the paths main takes, in order.
    paths: tuple[str, ...]
    failure: int = FAILED


# An adapter's module exposes one as ADAPTER.
class Adapter(NamedTuple):
    commands: dict[str, Command]
    unknown_command_failure: int
