# PreToolUse hook of Claude Code: refuse writing a file with an unsaved Emacs buffer.
from pathlib import Path

from francis.claude.protocol import (
    EDITING_TOOLS,
    answer,
    edited_file,
    editing_inputs,
    read_event,
    shell_command,
)
from francis.emacs_lock_guard import judge, judge_edit


def main(policy: str) -> None:
    event = read_event()
    if (command := shell_command(event)) is not None:
        judgment = judge(Path(policy), command, event.working_directory())
    elif event.tool_name in EDITING_TOOLS:
        judgment = judge_edit(edited_file(event, editing_inputs(event)))
    else:
        judgment = None

    if judgment is not None:
        answer(*judgment)
