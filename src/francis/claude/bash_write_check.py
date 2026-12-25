# Hook of Claude Code before and after a Bash command, failed or not: report to
# Claude the text the command added that breaks the user's text rules.
from pathlib import Path

from francis.bash_write_check import call_state, judge_trees, record_trees
from francis.claude.protocol import (
    WRITE_CHECKED_TOOL,
    Bash,
    add_context,
    read_event,
)


def main(rules: str) -> None:
    event = read_event()
    if event.tool_name != WRITE_CHECKED_TOOL:
        return
    if not event.tool_use_id:
        raise ValueError("the event names no tool_use_id to pair it with")
    state = call_state(event.tool_use_id)
    if event.hook_event_name == "PreToolUse":
        command = event.inputs(Bash).command
        record_trees(state, command, event.working_directory())
    # additionalContext is the one output that both PostToolUse and
    # PostToolUseFailure document.
    elif reason := judge_trees(Path(rules), state):
        add_context(event, reason)
