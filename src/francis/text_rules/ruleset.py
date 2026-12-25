# The rules of a directory, and the breaches of them that a change to a file
# adds.
import re
from collections import Counter
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Annotated, Any, cast

import msgspec
from ast_grep_py import Config, SgRoot

from francis.errors import noting
from francis.text_rules.alignment import new_units
from francis.text_rules.prose import prose_lines
from francis.text_rules.rules import ExampleFile, Rule, load_rule


# Notebooks are not read: each of their cells would need a language of its own.
def notebook_not_read(path: str) -> NotImplementedError:
    return NotImplementedError(f"francis does not read notebooks: {path}")


class RuleSet:
    def __init__(self, directory: Path) -> None:
        with noting(directory / "languages.toml"):
            # A language without suffixes would apply to no file.
            languages = msgspec.toml.decode(
                (directory / "languages.toml").read_bytes(),
                type=dict[str, Annotated[list[str], msgspec.Meta(min_length=1)]],
            )
            self._languages = languages
            # A suffix two languages claim stops the rules from loading, rather than
            # let the language named last win.
            suffix_languages: dict[str, str] = {}
            for language, suffixes in languages.items():
                for suffix in suffixes:
                    # The suffix a file is looked up by starts at its last dot.
                    if Path(f"a{suffix}").suffix != suffix:
                        message = f"`{suffix}` is not a file suffix, as `.md` is"
                        raise ValueError(message)
                    found = suffix_languages.setdefault(suffix.casefold(), language)
                    if found != language:
                        message = f"`{suffix}` is a suffix of {found} and of {language}"
                        raise ValueError(message)
            self._suffix_languages = suffix_languages

        # The ast-grep rule that finds comments, for each language ast-grep
        # parses.
        with noting(directory / "comments.yml"):
            self._comments = msgspec.yaml.decode(
                (directory / "comments.yml").read_bytes(),
                type=dict[str, dict[str, Any]],
            )
            if not self._comments.keys() <= languages.keys():
                raise ValueError(
                    "comments.yml names a language languages.toml does not"
                )
            for language, comment_rule in self._comments.items():
                SgRoot("", language).root().find_all(
                    cast("Config", {"rule": comment_rule})
                )

        self._rules: dict[str, list[Rule]] = {}
        self._rules_by_file: dict[Path, Rule] = {}
        # A misnamed directory would load no rule, silently.
        if not (directory / "rules").is_dir():
            message = f"no directory of rules at {directory / 'rules'}"
            raise FileNotFoundError(message)
        # Path.glob matches hidden files, such as the lock `.#rule.yml` by which
        # Emacs marks a rule file with unsaved changes.
        rule_files = [
            *(directory / "rules").glob("[!.]*.yml"),
            *(directory / "rules").glob("[!.]*.yaml"),
        ]
        for rule_file in sorted(rule_files):
            with noting(rule_file):
                rule = load_rule(rule_file, languages, set(self._comments))
            self._rules.setdefault(rule.language, []).append(rule)
            self._rules_by_file[rule_file] = rule

    # Each match in lines of a rule of language, of "any" or of "comment": the
    # rule and the first and last lines it spans, counted from 0.
    def _matches(
        self, rules: dict[str, list[Rule]], language: str | None, lines: list[str]
    ) -> list[tuple[Rule, int, int]]:
        found: list[tuple[Rule, int, int]] = []

        searched = [(rule, lines) for rule in rules.get("any", [])]
        # A language without a comment rule is prose: its rules read Markdown's
        # prose lines, which are parsed only when there are such rules.
        if language is not None and language not in self._comments:
            prose_rules = rules.get(language, [])
            if prose_rules:
                prose = prose_lines(lines)
                searched += [(rule, prose) for rule in prose_rules]
        elif language is not None:
            root = SgRoot("\n".join(lines), language).root()

            comment_rules = rules.get("comment", [])
            for comment in root.find_all(
                cast("Config", {"rule": self._comments[language]})
            ):
                start, text = comment.range().start.line, comment.text()
                for rule in comment_rules:
                    for match in re.finditer(cast("str", rule.regex), text):
                        line = start + text.count("\n", 0, match.start())
                        found.append((rule, line, line))

            for rule in rules.get(language, []):
                for match in root.find_all(cast("Config", rule.config)):
                    span = match.range()
                    found.append((rule, span.start.line, span.end.line))

        for rule, texts in searched:
            found += (
                (rule, number, number)
                for number, line in enumerate(texts)
                for _ in re.finditer(cast("str", rule.regex), line)
            )
        return found

    # The breaches the change to the file at path adds, given pairs of a text
    # it writes and the text it replaces; each breach is reported once.
    def breaches(self, path: str, pieces: list[tuple[str, str]]) -> list[str]:
        language = self._language_of(path)
        return self._unique_breaches((language, new, old) for new, old in pieces)

    def _language_of(self, path: str) -> str | None:
        suffix = Path(path).suffix.casefold()
        if suffix == ".ipynb":
            raise notebook_not_read(path)
        return self._suffix_languages.get(suffix)

    def _unique_breaches(
        self, changes: Iterable[tuple[str | None, str, str]]
    ) -> list[str]:
        return list(
            dict.fromkeys(
                breach
                for language, new, old in changes
                for breach in self._piece_breaches(self._rules, language, new, old)
            )
        )

    def _piece_breaches(
        self,
        rules: dict[str, list[Rule]],
        language: str | None,
        new: str,
        old: str,
    ) -> Iterator[str]:
        new_lines, old_lines = new.split("\n"), old.split("\n")
        # Unless a rule looks below its match, only the lines above a line decide
        # what it is, so matches before the first line that differs are old ones;
        # when all lie there, skip the alignment and the second parse.
        looks_below = any(
            rule.looks_below for listed in rules.values() for rule in listed
        )
        alike = (
            0
            if looks_below
            else next(
                (
                    i
                    for i, (new_line, old_line) in enumerate(
                        zip(new_lines, old_lines, strict=False)
                    )
                    if new_line != old_line
                ),
                min(len(new_lines), len(old_lines)),
            )
        )
        new_matches = self._matches(rules, language, new_lines)
        if all(last < alike for _, _, last in new_matches):
            return
        units = new_units(new, old)

        old_matches = self._matches(rules, language, old_lines)
        new_counts = Counter((id(rule), units[line]) for rule, line, _ in new_matches)
        old_counts = Counter((id(rule), line) for rule, line, _ in old_matches)
        grown = new_counts - old_counts
        for rule, first, last in new_matches:
            if last >= alike and (id(rule), units[first]) in grown:
                text = "\n".join(new_lines[first : last + 1])
                yield f"`{text.strip()}`: {rule.message}"

    # A line for each example that its rule judges otherwise.
    def example_failures(self) -> list[str]:
        found: list[str] = []
        for rule_file, rule in self._rules_by_file.items():
            alone = {rule.language: [rule]}
            for expected, examples in (
                ("invalid", rule.invalid),
                ("valid", rule.valid),
            ):
                for example in examples:
                    file_and_text = self._example_file_and_text(rule, example)
                    if file_and_text is None:
                        shapes = (
                            "a mapping of a file and a text"
                            if rule.language == "comment"
                            else "a text, nor a mapping of a file and a text"
                        )
                        found.append(
                            f"{rule_file}: {expected} example {example!r} is not "
                            f"{shapes}"
                        )
                        continue
                    path, text = file_and_text
                    breaches = self._piece_breaches(
                        alone, self._language_of(path), text, ""
                    )
                    reported = next(breaches, None) is not None
                    if reported != (expected == "invalid"):
                        outcome = "reported" if reported else "not reported"
                        found.append(
                            f"{rule_file}: {expected} example {text!r} in {path} "
                            f"is {outcome}"
                        )
        return found

    def _example_file_and_text(
        self, rule: Rule, example: object
    ) -> tuple[str, str] | None:
        try:
            shaped = msgspec.convert(example, str | ExampleFile)
        except msgspec.ValidationError:
            return None
        if isinstance(shaped, ExampleFile):
            return shaped.file, shaped.text
        elif rule.language != "comment":
            # A rule of language "any" has no suffix: its file has none.
            suffixes = self._languages.get(rule.language, [""])
            return f"example{suffixes[0]}", shaped
        else:
            return None
