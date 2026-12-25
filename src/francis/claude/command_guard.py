# PreToolUse hook of Claude Code: judge a shell command by the user's command policy.
from pathlib import Path

from francis.claude.protocol import answer, read_event, shell_command
from francis.command_guard import judge


def main(policy: str) -> None:
    event = read_event()
    command = shell_command(event)
    if command is None:
        return
    judgment = judge(Path(policy), command, event.working_directory())
    if judgment is not None:
        answer(*judgment)
