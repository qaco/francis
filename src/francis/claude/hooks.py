# The hooks francis runs for Claude Code, each declared once: the francis
# command runs them, and check-settings checks the settings that register them.
from typing import NamedTuple

from francis.claude.protocol import (
    BLOCK,
    EDITING_TOOLS,
    SHELL_TOOLS,
    WRITE_CHECKED_TOOL,
)
from francis.commands import FAILED, Adapter, Command


class Hook(NamedTuple):
    command: Command
    # The (event, tool) pairs the settings must register it for.
    runs_on: tuple[tuple[str, str], ...]


_EDITING_TOOLS = sorted(EDITING_TOOLS)

_FILE_WRITING_TOOLS = [*SHELL_TOOLS, *_EDITING_TOOLS]

HOOKS: dict[str, Hook] = {
    "command-guard": Hook(
        Command("francis.claude.command_guard", ("POLICY",), BLOCK),
        runs_on=tuple(("PreToolUse", tool) for tool in SHELL_TOOLS),
    ),
    "emacs-lock-guard": Hook(
        Command("francis.claude.emacs_lock_guard", ("POLICY",), BLOCK),
        runs_on=tuple(("PreToolUse", tool) for tool in _FILE_WRITING_TOOLS),
    ),
    "text-guard": Hook(
        Command("francis.claude.text_guard", ("RULES", "POLICY"), BLOCK),
        runs_on=tuple(("PreToolUse", tool) for tool in _EDITING_TOOLS),
    ),
    # A failed command may still have written text.
    "bash-write-check": Hook(
        Command("francis.claude.bash_write_check", ("RULES",), FAILED),
        runs_on=tuple(
            (event, WRITE_CHECKED_TOOL)
            for event in ["PreToolUse", "PostToolUse", "PostToolUseFailure"]
        ),
    ),
}

# A command francis does not know may be a misspelled guard, which must block the call.
ADAPTER = Adapter(
    {
        **{name: hook.command for name, hook in HOOKS.items()},
        "check-settings": Command("francis.claude.check_settings", ("SETTINGS",)),
    },
    unknown_command_failure=BLOCK,
)
