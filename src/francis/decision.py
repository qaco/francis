# What a guard decides about a call, and how several decisions combine.
from typing import Literal, TypeVar

Decision = Literal["deny", "ask"]

DECISIONS: tuple[Decision, ...] = ("deny", "ask")

Verdict = Decision | Literal["allow"]

# What a guard decides on a call it cannot judge: "silent" leaves it to the
# agent's harness. Never "allow", which would let such a call run unasked.
OnUnjudged = Decision | Literal["silent"]

# Why a guard cannot judge a call, each a key of the command policy: "unknown" when
# only running the call would tell, "unsupported" when francis does not handle it.
Doubt = Literal["unknown", "unsupported"]

_Reason = TypeVar("_Reason")


# How the reason of a decision on a call a guard cannot judge ends: that the user's
# policy decided on such a call, as "such a line", and what the agent may do, with
# instead, when it may do something else.
def policy_on_doubt(decision: Decision, such: str, instead: str | None) -> str:
    otherwise = f"{instead}, or " if instead else ""
    if decision == "deny":
        return f"the user's policy denies {such}: {otherwise}leave it to the user."
    else:
        return (
            f"the user's policy asks before {such}: {otherwise}wait for the user's "
            "approval."
        )


def most_severe(
    found: list[tuple[OnUnjudged, _Reason]],
) -> tuple[Decision, list[_Reason]] | None:
    for decision in DECISIONS:
        reasons = [reason for each, reason in found if each == decision]
        if reasons:
            return decision, reasons
    return None
