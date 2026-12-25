# The text rules, as their files write them, loaded and checked.
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import msgspec
from ast_grep_py import Config, SgRoot


# Whether part, an ast-grep rule or a part of one, holds at any depth a mapping for
# which holds is true.
def _holds(part: object, holds: Callable[[dict[str, Any]], bool]) -> bool:
    if isinstance(part, dict):
        mapping = cast("dict[str, Any]", part)
        return holds(mapping) or any(_holds(value, holds) for value in mapping.values())
    elif isinstance(part, list):
        return any(_holds(item, holds) for item in cast("list[Any]", part))
    else:
        return False


# Whether a part of an ast-grep rule matches a node by what comes after it: the
# nodes it precedes, a node it lies inside, which may end below it, or its place
# counted from its last sibling.
def _looks_below(mapping: dict[str, Any]) -> bool:
    nth_child = mapping.get("nthChild")
    return (
        "precedes" in mapping
        or "inside" in mapping
        or (
            isinstance(nth_child, dict)
            and cast("dict[str, Any]", nth_child).get("reverse") is True
        )
    )


# A text rule as its file writes it, less the keys ast-grep reads. Only
# `francis check rules` reads valid and invalid, the examples it checks.
class _RuleFile(msgspec.Struct, forbid_unknown_fields=True, frozen=True):
    language: str
    message: str
    regex: str | None = None
    valid: list[Any] = []
    invalid: list[Any] = []


# looks_below: whether a match depends on the lines after it.
class Rule(_RuleFile, frozen=True):
    config: dict[str, Any] = {}
    looks_below: bool = False


class ExampleFile(msgspec.Struct, forbid_unknown_fields=True, frozen=True):
    file: str
    text: str


# Of languages, ast-grep parses code_languages; the others are read as Markdown prose.
def load_rule(
    rule_file: Path, languages: dict[str, list[str]], code_languages: set[str]
) -> Rule:
    table = msgspec.yaml.decode(rule_file.read_bytes(), type=dict[str, Any])
    config = {key: table[key] for key in Config.__optional_keys__ & table.keys()}
    rule = Rule(
        **msgspec.structs.asdict(
            msgspec.convert(
                {key: value for key, value in table.items() if key not in config},
                _RuleFile,
            )
        ),
        config=config,
        looks_below=_holds(config, _looks_below),
    )
    known = ["any", "comment", *languages]
    if rule.language not in known:
        raise ValueError(f"unknown language {rule.language!r}, expected one of {known}")
    if rule.language not in code_languages:
        if config:
            raise ValueError(
                f"a {rule.language} rule holds a regex, not {sorted(config)}"
            )
        if rule.regex is None:
            raise ValueError(f"a {rule.language} rule needs a regex")
        re.compile(rule.regex)
    elif rule.regex is not None or _holds(config, lambda mapping: "regex" in mapping):
        raise ValueError(
            f"a {rule.language} rule holds a regex: make it a comment or an any "
            "rule, whose regexes are Python's"
        )
    else:
        SgRoot("", rule.language).root().find_all(cast("Config", config))
    return rule
