# The Claude Code hook format: the event of a tool call and a hook's answer.
# Fields the hooks do not read are ignored rather than refused, so that a newer
# Claude Code, which adds fields, does not break the hooks.
from pathlib import Path
from typing import TypeVar

import msgspec

from francis import harness
from francis.decision import Verdict

_Inputs = TypeVar("_Inputs")

BLOCK = 2


# tool_input stays undecoded: each hook decodes it into the inputs of its tool.
class Event(msgspec.Struct, frozen=True):
    tool_name: str
    tool_input: msgspec.Raw = msgspec.Raw(b"{}")
    hook_event_name: str | None = None
    cwd: str | None = None
    tool_use_id: str | None = None

    def working_directory(self) -> Path:
        return harness.working_directory(self.cwd)

    def inputs(self, kind: type[_Inputs]) -> _Inputs:
        return msgspec.json.decode(self.tool_input, type=kind)


def read_event() -> Event:
    return harness.read_call(Event)


class Bash(msgspec.Struct, frozen=True):
    command: str


# A Monitor that opens a WebSocket runs no command.
class Monitor(msgspec.Struct, frozen=True):
    command: str | None = None


# The tools that run a command line in Claude Code's shell.
SHELL_TOOLS: dict[str, type[Bash | Monitor]] = {"Bash": Bash, "Monitor": Monitor}

# The tool whose writes bash-write-check judges.
WRITE_CHECKED_TOOL = "Bash"


def shell_command(event: Event) -> str | None:
    tool = SHELL_TOOLS.get(event.tool_name)
    return None if tool is None else event.inputs(tool).command


class Write(msgspec.Struct, frozen=True):
    path: str = msgspec.field(name="file_path")
    content: str


class Replacement(msgspec.Struct, frozen=True):
    old_string: str
    new_string: str
    replace_all: bool = False


class Edit(Replacement, frozen=True, kw_only=True):
    path: str = msgspec.field(name="file_path")


class MultiEdit(msgspec.Struct, frozen=True):
    path: str = msgspec.field(name="file_path")
    edits: list[Replacement]


class NotebookEdit(msgspec.Struct, frozen=True):
    path: str = msgspec.field(name="notebook_path")


EDITING_TOOLS: dict[str, type[Write | Edit | MultiEdit | NotebookEdit]] = {
    "Write": Write,
    "Edit": Edit,
    "MultiEdit": MultiEdit,
    "NotebookEdit": NotebookEdit,
}


def editing_inputs(event: Event) -> Write | Edit | MultiEdit | NotebookEdit:
    return event.inputs(EDITING_TOOLS[event.tool_name])


def edited_file(event: Event, inputs: Write | Edit | MultiEdit | NotebookEdit) -> Path:
    return harness.named_file(event.cwd, inputs.path)


class _Permission(msgspec.Struct, rename="camel"):
    permission_decision: Verdict
    permission_decision_reason: str
    hook_event_name: str = "PreToolUse"


class _Context(msgspec.Struct, rename="camel"):
    hook_event_name: str
    additional_context: str


class _Output(msgspec.Struct, rename="camel"):
    hook_specific_output: _Permission | _Context


def answer(decision: Verdict, reason: str) -> None:
    output = _Output(_Permission(decision, harness.readable(reason)))
    harness.write_answer(output)


def add_context(event: Event, context: str) -> None:
    output = _Output(_Context(event.hook_event_name or "", harness.readable(context)))
    harness.write_answer(output)
