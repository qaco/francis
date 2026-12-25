# `francis claude check-settings SETTINGS`: check that a Claude Code settings.json
# registers each francis hook it names on every call the hook must see, and that
# a handler blocks the call when the hook fails if and only if the hook is a guard.
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

import msgspec
from ast_grep_py import Range, SgRoot

from francis.claude.hooks import HOOKS
from francis.claude.protocol import BLOCK
from francis.command_line.shell import expanded_words, program_name, word_node


# The parts of a Claude Code settings.json that the check reads, as documented at
# code.claude.com/docs/en/hooks; a handler that is not a command has an empty command.
# In exec form, args holds the arguments of the program command names.
class _Handler(msgspec.Struct, frozen=True, rename="camel"):
    command: str = ""
    args: list[str] | None = None
    timeout: float | None = None
    on_failure: str | None = None
    background: bool = msgspec.field(default=False, name="async")
    async_rewake: bool = False
    condition: str | None = msgspec.field(default=None, name="if")

    # The shell text that runs what the handler runs.
    def shell_text(self) -> str:
        if self.args is None:
            return self.command
        return shlex.join([self.command, *self.args])


class _Group(msgspec.Struct, frozen=True):
    matcher: str = ""
    hooks: list[_Handler] = []


class _Settings(msgspec.Struct, frozen=True, rename="camel"):
    hooks: dict[str, list[_Group]] = {}
    disable_all_hooks: bool = False


class _Registration(NamedTuple):
    event: str
    matcher: str
    hook: str
    handler: _Handler
    # Start and end indices, in handler.shell_text(), of the word that runs francis.
    francis_span: tuple[int, int]


def _registrations(settings: _Settings) -> list[_Registration]:
    return [
        _Registration(event, group.matcher, hook, handler, span)
        for event, groups in settings.hooks.items()
        for group in groups
        for handler in group.hooks
        for hook, span in _francis_hooks(handler.shell_text())
    ]


# Each hook of francis that command runs, with the span of the word that runs francis.
def _francis_hooks(command: str) -> list[tuple[str, tuple[int, int]]]:
    found: list[tuple[str, tuple[int, int]]] = []
    variables = dict(os.environ)
    for node in SgRoot(command, "bash").root().find_all(kind="command"):
        located: list[tuple[str, Range]] = []
        for child in (child for child in node.children() if child.is_named()):
            # A word francis does not read is UNKNOWN, which names no program: a hook
            # it would run is reported missing.
            words = expanded_words([word_node(child)], variables, [])
            located += ((word, child.range()) for word in words)
        for (word, span), (following, _), (hook, _) in zip(
            located, located[1:], located[2:], strict=False
        ):
            if program_name(word) == "francis" and following == "claude":
                found.append((hook, (span.start.index, span.end.index)))
    return found


# Whether matcher selects tool as Claude Code reads it (code.claude.com/docs/en/hooks):
# a regex there is JavaScript's, which rejects an inline flag such as `(?i)`.
def _selects(matcher: str, tool: str) -> bool:
    if matcher in ("", "*"):
        return True
    elif re.fullmatch(r"[A-Za-z0-9_\- ,|]*", matcher):
        return tool in {name.strip() for name in re.split(r"[|,]", matcher)}
    elif re.search(r"\(\?[A-Za-z]+\)", matcher):
        return False
    else:
        try:
            return re.search(matcher, tool) is not None
        except re.error:
            return False


# The status that command exits with when the word at span names a missing file.
def _status_without_francis(command: str, span: tuple[int, int]) -> int:
    with tempfile.TemporaryDirectory() as empty:
        missing = str(Path(empty) / "francis")
        start, end = span
        result = subprocess.run(
            ["bash", "-c", command[:start] + missing + command[end:]],
            input="",
            capture_output=True,
            check=False,
        )
    return result.returncode


def _failures(settings: _Settings) -> list[str]:
    registrations = _registrations(settings)
    found: list[str] = []
    if settings.disable_all_hooks:
        found.append("disableAllHooks turns every hook off")
    for name in sorted({registration.hook for registration in registrations}):
        hook = HOOKS.get(name)
        if hook is None:
            found.append(f"francis has no hook {name} for Claude Code")
        else:
            found += (
                f"{name} does not run on {event} of {tool}"
                for event, tool in hook.runs_on
                if not any(
                    (registration.event, registration.hook) == (event, name)
                    and _selects(registration.matcher, tool)
                    for registration in registrations
                )
            )

    # A command registered for several events or tools is run once.
    commands = dict.fromkeys(
        (
            registration.hook,
            registration.handler.shell_text(),
            registration.francis_span,
        )
        for registration in registrations
        if registration.hook in HOOKS
    )
    for name, command, francis_span in commands:
        status = _status_without_francis(command, francis_span)
        blocks = HOOKS[name].command.failure == BLOCK
        if blocks and status != BLOCK:
            found.append(
                f"{name} lets the call through when francis cannot start, "
                f"exiting with {status} where Claude Code blocks on {BLOCK}: "
                f"{command}. Make it exit with {BLOCK} when francis cannot start, "
                f"as `|| exit {BLOCK}` right after the francis call does."
            )
        elif not blocks and status == BLOCK:
            found.append(
                f"{name} blocks the call when francis cannot start, though it "
                f"only observes calls: {command}. Make it exit with another status "
                f"than {BLOCK} when francis cannot start."
            )
    return found + _handler_failures(registrations)


def _handler_failures(registrations: list[_Registration]) -> list[str]:
    found: list[str] = []
    for registration in (each for each in registrations if each.hook in HOOKS):
        name, event, handler = (
            registration.hook,
            registration.event,
            registration.handler,
        )
        blocks = HOOKS[name].command.failure == BLOCK
        if handler.timeout is None:
            found.append(
                f"{name} on {event} has no timeout: Claude Code waits 600 seconds "
                "for it"
            )
        if blocks and handler.on_failure != "block":
            found.append(
                f"{name} on {event} lets the call through when it fails or runs "
                'out of time: give it "onFailure": "block"'
            )
        elif not blocks and handler.on_failure == "block":
            found.append(
                f"{name} on {event} blocks the call when it fails, though it "
                'only observes calls: remove its "onFailure": "block"'
            )
        if handler.background or handler.async_rewake:
            found.append(
                f"{name} on {event} runs in the background, where Claude Code does "
                'not wait for it: remove its "async" and "asyncRewake"'
            )
        if handler.condition is not None:
            found.append(
                f'{name} on {event} runs only on the calls its "if" selects: remove it'
            )
    return found


def main(settings: str) -> int:
    found = _failures(msgspec.json.decode(Path(settings).read_bytes(), type=_Settings))
    for failure in found:
        print(f"{settings}: {failure}", file=sys.stderr)
    return 1 if found else 0
