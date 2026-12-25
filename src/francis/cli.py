# The francis command: `francis check ...` checks a configuration, and
# `francis AGENT COMMAND`, followed by the paths it takes, runs a command of the
# agent's adapter. Besides the adapter, it imports only the module of the
# command it runs: an agent runs its hooks around every tool call.
import importlib
import sys

from francis.commands import Adapter, Command

_ADAPTERS = {
    "claude": "francis.claude.hooks",
    "generic": "francis.generic.adapter",
}

_CHECKS = {
    "policy": Command("francis.check_policy", ("POLICY",)),
    "rules": Command("francis.check_rules", ("RULES",)),
}

_USAGE_ERROR = 2


def _adapter(agent: str) -> Adapter:
    adapter: object = importlib.import_module(_ADAPTERS[agent]).ADAPTER
    assert isinstance(adapter, Adapter), f"the adapter for {agent} is no Adapter"
    return adapter


def _usage() -> str:
    groups = [
        *((agent, _adapter(agent).commands) for agent in _ADAPTERS),
        ("check", _CHECKS),
    ]
    lines = (
        " ".join(["  francis", group, name, *command.paths])
        for group, commands in groups
        for name, command in commands.items()
    )
    return "usage:\n" + "\n".join(lines)


def main() -> None:
    arguments = sys.argv[1:]
    group = arguments[0] if arguments else ""
    if group in _ADAPTERS:
        adapter = _adapter(group)
    elif group == "check":
        adapter = Adapter(_CHECKS, _USAGE_ERROR)
    else:
        adapter = Adapter({}, _USAGE_ERROR)
    command = adapter.commands.get(arguments[1]) if len(arguments) > 1 else None
    given = arguments[2:]
    named = " ".join(["francis", *arguments[:2]])
    if command is None:
        print(f"{named}: no such command\n{_usage()}", file=sys.stderr)
        sys.exit(adapter.unknown_command_failure)
    elif len(given) != len(command.paths):
        expected = " ".join(command.paths)
        print(f"{named}: expects {expected}\n{_usage()}", file=sys.stderr)
        sys.exit(command.failure)
    try:
        status = importlib.import_module(command.module).main(*given)
    except BaseException as error:
        # Deferred: only a failure needs it.
        import traceback

        print(f"{named} failed: {error}", file=sys.stderr)
        traceback.print_exc()
        raise SystemExit(command.failure) from error
    sys.exit(status)
