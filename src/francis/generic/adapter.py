# The adapter for any harness that runs `francis generic COMMAND` on each call.
from francis.commands import FAILED, Adapter, Command

ADAPTER = Adapter(
    {
        "command-guard": Command("francis.generic.command_guard", ("POLICY",)),
        "text-guard": Command("francis.generic.text_guard", ("RULES", "POLICY")),
    },
    unknown_command_failure=FAILED,
)
