# `francis check rules RULES`: report each example a rule of RULES judges otherwise.
import sys
from pathlib import Path

from francis.text_rules import RuleSet


def main(rules: str) -> int:
    found = RuleSet(Path(rules)).example_failures()
    for failure in found:
        print(failure, file=sys.stderr)
    return 1 if found else 0
