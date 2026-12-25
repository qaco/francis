# `francis check policy POLICY`: report each example the policy decides otherwise,
# and each allow rule francis does not apply.
import os
import sys
import tempfile
from pathlib import Path

import msgspec

from francis import git
from francis.command_guard import judge
from francis.command_policy import load_policy, unsupported_allow


def _failures(policy_path: Path, cwd: Path) -> list[str]:
    policy = load_policy(policy_path)
    found = [
        f"{policy_path}: {unsupported_allow(name)}"
        for name in sorted(policy.unsupported_allows)
    ]
    found += (
        f"{policy_path}: [{name}.{decision}] `{key}` names a subcommand with a blank, "
        "which a command line gives as two words: name the subcommand alone"
        for name, tool in policy.tools.items()
        for decision, table in (
            ("deny", tool.deny),
            ("ask", tool.ask),
            ("allow", tool.allow),
        )
        for key in table
        if any(character.isspace() for character in key)
    )
    for tool in policy.tools.values():
        for expected, commands in msgspec.structs.asdict(tool.examples).items():
            for command in commands:
                judgment = judge(policy_path, command, cwd)
                decided, *why = judgment or ("silent",)
                if decided != expected:
                    got = ": ".join([decided, *why])
                    found.append(
                        f"{policy_path}: `{command}`: expected {expected}, got {got}"
                    )
    return found


def main(policy: str) -> int:
    with tempfile.TemporaryDirectory() as empty:
        # Git reads no configuration of the machine, so that an example is decided
        # alike everywhere, but for a subcommand only a git-* program on PATH provides.
        git.environment |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        found = _failures(Path(policy), Path(empty))
    for failure in found:
        print(failure, file=sys.stderr)
    return 1 if found else 0
