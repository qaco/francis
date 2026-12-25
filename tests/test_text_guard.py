# Judge sample edits with the text guard and compare its decision: through its
# core, and through the Claude Code hook for what only the hook does.
import re
import subprocess
import sys
from pathlib import Path

import pytest

from francis.claude.protocol import BLOCK
from francis.text_guard import (
    FileEdit,
    Replacement,
    Replacements,
    WholeText,
)
from judging import EM, text_decision, text_judgment
from runner import decision, run

HOOK = "text-guard"
_EN = "\N{EN DASH}"


# The hook runs around every edit, most of which leave every match of a rule
# above the first line they change: loading it loads no pairing of the lines
# of a change.
def test_hook_loads_no_line_pairing() -> None:
    imports = "import sys, francis.claude.text_guard"
    check = f"{imports}; print({{'patiencediff', 'difflib'}} & sys.modules.keys())"
    loaded = subprocess.run(
        [sys.executable, "-c", check], capture_output=True, text=True, check=True
    ).stdout
    assert loaded == "set()\n", loaded


# The suffix decides the language; Markdown has no code rules.
_LANGUAGES = [
    ("deny", "a.cpp", WholeText("assert(x);")),
    ("deny", "a.h", WholeText("assert(x);")),
    ("deny", "a.py", WholeText("assert x")),
    ("silent", "a.md", WholeText("assert(x);")),
]

# Only the lines an edit adds are judged, not the context it repeats.
_ADDED_LINES = [
    (
        "silent",
        "a.cpp",
        Replacements(
            [Replacement("assert(x);\nint coutn = 0;", "assert(x);\nint count = 0;")]
        ),
    ),
    (
        "silent",
        "a.md",
        Replacements(
            [Replacement(f"One {EM} two.\nTypo hree.", f"One {EM} two.\nTypo three.")]
        ),
    ),
    ("deny", "a.cpp", Replacements([Replacement("int y;", "int y;\nassert(y);")])),
    (
        "deny",
        "a.cpp",
        Replacements([Replacement("assert(x);", "assert(x);\nassert(x);")]),
    ),
    (
        "silent",
        "a.cpp",
        Replacements(
            [
                Replacement(
                    'assert(f(a) &&\n       "f holds");',
                    'assert(f(b) &&\n       "f holds");',
                )
            ]
        ),
    ),
    (
        "deny",
        "a.py",
        Replacements(
            [Replacement("x = 1", "x = 2"), Replacement("y = 1", "y = 1\nassert y")]
        ),
    ),
]


# A changed line keeps the breaches it had: only a breach the edit adds is judged.
_CHANGED_LINES = [
    (
        "silent",
        "a.cpp",
        Replacements([Replacement("assert(op);", "assert(operation);")]),
    ),
    (
        "silent",
        "a.cpp",
        Replacements(
            [Replacement("assert(a &&\n       b);", "assert(a &&\n       c);")]
        ),
    ),
    (
        "silent",
        "a.py",
        Replacements([Replacement("    assert n > 0", "    assert count > 0")]),
    ),
    (
        "silent",
        "a.md",
        Replacements(
            [Replacement(f"Fast {EM} and corect.", f"Fast {EM} and correct.")]
        ),
    ),
    (
        "deny",
        "a.cpp",
        Replacements([Replacement("assert(op);", "assert(operation);\nassert(x);")]),
    ),
    (
        "deny",
        "a.md",
        Replacements(
            [
                Replacement(
                    f"Fast {EM} and corect.", f"Fast {EM} and correct {_EN} really."
                )
            ]
        ),
    ),
    # A breach removed from one line does not pay for one added to another.
    (
        "deny",
        "a.md",
        Replacements([Replacement(f"A {EM} B.\nC.", f"A, B.\nC {EM} D.")]),
    ),
    (
        "deny",
        "a.cpp",
        Replacements(
            [
                Replacement(
                    "assert(x);\nint y;", 'assert(x && "x holds");\nint y;\nassert(y);'
                )
            ]
        ),
    ),
    # A line moved elsewhere keeps its breaches, also past lines the change keeps.
    ("silent", "a.md", Replacements([Replacement(f"A {EM} B.\nC.", f"C.\nA {EM} B.")])),
    (
        "silent",
        "a.md",
        Replacements([Replacement(f"A {EM} B.\nX\nY\nC.", f"C.\nX\nY\nA {EM} B.")]),
    ),
]


# Rules of language comment judge only comments, not code or strings; Markdown has none.
_COMMENTS = [
    ("deny", "a.cpp", WholeText("int x = 0; // TODO: check x")),
    ("deny", "a.cpp", WholeText("/* TODO: retry */")),
    ("deny", "a.py", WholeText("# TODO: retry")),
    ("silent", "a.cpp", WholeText('auto s = "TODO";')),
    ("silent", "a.py", WholeText('s = "TODO"')),
    ("silent", "a.md", WholeText("TODO: write this.")),
]


# The rules of language prose judge the text of Markdown files outside their
# code, fenced or inline; inline code counts at its width in a table row.
_WIDE_ROW = "| " + "x" * 37 + " |"
_PROSE = [
    ("deny", "a.md", WholeText("a FIXME b")),
    ("deny", "a.md", WholeText(f"| a |\n|---|\n{_WIDE_ROW}")),
    ("deny", "a.md", WholeText("| `" + "x" * 34 + "` | b |")),
    ("silent", "a.md", WholeText("Run `a FIXME b` first.")),
    ("silent", "a.md", WholeText("```sh\na FIXME b\n```")),
    ("silent", "a.md", WholeText(f"~~~\n{_WIDE_ROW}\n~~~")),
    ("silent", "a.py", WholeText("# a FIXME b")),
    ("silent", "a.txt", WholeText("a FIXME b")),
    # Code as CommonMark reads it: an indented block, and a fence that a
    # shorter run of backquotes inside it does not close.
    ("silent", "a.md", WholeText("Text.\n\n    a FIXME b\n")),
    ("silent", "a.md", WholeText("````\n```\na FIXME b\n```\n````\n")),
    # A suffix in any case, as a file system that ignores case finds the file.
    ("deny", "notes.MD", WholeText("a FIXME b")),
]


_GROUPS = {
    "languages": _LANGUAGES,
    "added-lines": _ADDED_LINES,
    "changed-lines": _CHANGED_LINES,
    "comments": _COMMENTS,
    "prose": _PROSE,
}


@pytest.mark.parametrize(
    ("expected", "name", "edit"),
    [
        pytest.param(expected, name, edit, id=f"{group}-{expected}")
        for group, cases in _GROUPS.items()
        for expected, name, edit in cases
    ],
)
def test_edit_is_judged_by_the_text_rules(
    expected: str, name: str, edit: FileEdit
) -> None:
    assert text_decision(name, edit) == expected, edit


def test_reason_quotes_each_breach() -> None:
    edit = WholeText(f"One {EM} two.\n\nA FIXME here, FIXME there.\n")
    found, reason = text_judgment("a.md", edit)
    assert found == "deny", reason
    assert f"`One {EM} two.`: an em-dash or en-dash" in reason, reason
    assert reason.count("`A FIXME here, FIXME there.`: a FIXME in prose") == 1, reason


@pytest.mark.parametrize(
    ("expected", "content"),
    [
        ("silent", "assert(x);\nint count = 0;\n"),
        ("deny", "assert(x);\nassert(y);\n"),
        ("deny", "int count = 0;\nassert(y);\n"),
    ],
)
def test_write_is_judged_against_the_file_it_replaces(
    tmp_path: Path, expected: str, content: str
) -> None:
    old_file = tmp_path / "old.cpp"
    old_file.write_text("assert(x);\nint coutn = 0;\n")
    assert text_decision(old_file, WholeText(content)) == expected, content


# A changed line is read in the construct it belongs to, such as a comment or an assert.
_CPP_FILE = (
    'int y = 0;\nassert(z);\nassert(x &&\n       "x holds");\n'
    "/* Retry the call,\n   then give up. */\n"
)
_WHOLE_FILE_EDITS = [
    # Only the second line of the comment changes, out of its "/*".
    ("deny", Replacements([Replacement("   then give up. */", "   then TODO. */")])),
    # Only the last line of the assert changes, dropping its message.
    ("deny", Replacements([Replacement('       "x holds");', "       x > 0);")])),
    (
        "deny",
        Replacements(
            [
                Replacement("int y = 0;", "int y = 1;"),
                Replacement('       "x holds");', "       x > 0);"),
            ]
        ),
    ),
    ("deny", Replacements([Replacement('"x holds"', "x > 0", all_occurrences=True)])),
    # The assert without message already there is not the edit's.
    ("silent", Replacements([Replacement("int y = 0;", "int y = 1;")])),
]


@pytest.mark.parametrize(
    ("name", "text", "old", "new"),
    [
        ("a.cpp", "int x;\nint TODO = 1;\nint y;\n*/\n", "int x;\n", "int x;\n/*\n"),
        ("a.md", "Intro.\n\n```\nFIXME later\n```\n", "```\nFIXME", "FIXME"),
    ],
)
def test_kept_line_is_judged_in_its_new_context(
    tmp_path: Path, name: str, text: str, old: str, new: str
) -> None:
    file = tmp_path / name
    file.write_text(text)
    edit = Replacements([Replacement(old, new)])
    assert text_decision(file, edit) == "deny", edit


@pytest.mark.parametrize(("expected", "edit"), _WHOLE_FILE_EDITS)
def test_edit_is_judged_on_the_whole_file(
    tmp_path: Path, expected: str, edit: FileEdit
) -> None:
    file = tmp_path / "a.cpp"
    file.write_text(_CPP_FILE)
    assert text_decision(file, edit) == expected, edit


# A replacement of every occurrence of a text the file holds several times is
# judged on the whole file it leaves, as one that applies once is.
def test_replacement_of_every_occurrence(tmp_path: Path) -> None:
    file = tmp_path / "a.py"
    file.write_text("x = 1  # note\ny = 2  # note\n")
    edit = Replacements([Replacement("note", "TODO later", all_occurrences=True)])
    assert text_decision(file, edit) == "deny", edit


def test_edit_that_does_not_apply_is_judged_alone(tmp_path: Path) -> None:
    file = tmp_path / "a.cpp"
    file.write_text(_CPP_FILE)
    edit = Replacements([Replacement("missing", "assert(w);")])
    assert text_decision(file, edit) == "deny", edit


# Over 200 lines, half of them blank, so many that difflib would ignore them.
_FILLER = "".join(f"Paragraph {n}.\n\n" for n in range(120))


@pytest.mark.parametrize(
    ("expected", "name", "disk", "edit"),
    [
        pytest.param(
            "deny",
            "a.py",
            "x = 1\ny = 2\nassert x\n",
            Replacements([Replacement("x = 1", "x = 1\nassert x")]),
            id="added-above-a-copy",
        ),
        pytest.param(
            "deny",
            "a.md",
            f"Intro.\nOne {EM} two.\nOutro.\n",
            Replacements(
                [Replacement(f"One {EM} two.", f"One, two, three.\nFour {EM} five.")]
            ),
            id="breach-moved-to-an-added-line",
        ),
        pytest.param(
            "deny",
            "a.md",
            f"{_FILLER}One {EM} two.\n{_FILLER}",
            Replacements(
                [Replacement(f"One {EM} two.", f"One, two, three.\nFour {EM} five.")]
            ),
            id="breach-moved-in-a-long-file",
        ),
        pytest.param(
            "deny",
            "a.py",
            "# TODO: x\nz = 1\n",
            Replacements([Replacement("# TODO: x", "# TODO: x, TODO: y")]),
            id="second-match-in-a-comment",
        ),
        pytest.param(
            "silent",
            "a.py",
            "assert x\nz = 1\n",
            WholeText("z = 1\n\n\ndef f():\n    assert x\n"),
            id="moved-and-indented",
        ),
    ],
)
def test_breach_counts_on_its_line_of_the_change(
    tmp_path: Path, expected: str, name: str, disk: str, edit: FileEdit
) -> None:
    file = tmp_path / name
    file.write_text(disk)
    assert text_decision(file, edit) == expected, edit


@pytest.mark.parametrize(
    ("expected", "content"), [("silent", "cafe\n"), ("deny", f"cafe {EM} bar\n")]
)
def test_write_over_a_file_that_is_not_utf8(
    tmp_path: Path, expected: str, content: str
) -> None:
    old_file = tmp_path / "latin1.txt"
    old_file.write_bytes(b"caf\xe9\n")
    assert text_decision(old_file, WholeText(content)) == expected, content


@pytest.mark.parametrize(
    ("tool_name", "tool_input"),
    [
        ("Write", {"file_path": "a.txt", "content": f"a {EM} b"}),
        (
            "Edit",
            {
                "file_path": "a.txt",
                "old_string": "a",
                "new_string": f"a {_EN} b",
                "replace_all": True,
            },
        ),
        (
            "MultiEdit",
            {
                "file_path": "a.txt",
                "edits": [
                    {"old_string": "x = 0", "new_string": "x = 1"},
                    {"old_string": "a", "new_string": f"a {EM} b"},
                ],
            },
        ),
    ],
)
def test_hook_judges_each_editing_tool(
    tool_name: str, tool_input: dict[str, object]
) -> None:
    assert decision(HOOK, tool_name, tool_input) == "deny", tool_input


def test_relative_path_names_a_file_of_the_cwd(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text(f"Old {EM} line.\n")
    tool_input = {"file_path": "a.md", "content": f"Old {EM} line.\nNew line.\n"}
    assert decision(HOOK, "Write", tool_input, cwd=tmp_path) == "silent", tool_input


def test_unknown_tool_passes() -> None:
    tool_input = {"command": f"echo 'a {EM} b' > a.md"}
    assert decision(HOOK, "Bash", tool_input) == "silent", tool_input


# A broken rule blocks every call, even one on a file the rule does not apply to.
@pytest.mark.parametrize(
    "broken",
    [
        pytest.param(
            "language: comment\nmessage: x\nregex: '\\x{2026}'\n",
            id="regex-not-compiling",
        ),
        pytest.param("language: any\nmessage: x\n", id="regex-missing"),
        pytest.param(
            "language: any\nmessage: x\nregex: 'x'\nrule: {kind: comment}\n",
            id="rule-in-regex-rule",
        ),
        pytest.param("language: python\nmessage: x\n", id="rule-missing"),
        pytest.param(
            "language: python\nmessage: x\nrule: {kind: asert_statement}\n",
            id="kind-unknown",
        ),
        # ast-grep would read a regex in Rust's syntax, unlike every other rule.
        pytest.param(
            "language: cpp\nmessage: x\nregex: 'x'\nrule: {kind: comment}\n",
            id="regex-in-code-rule",
        ),
        pytest.param(
            "language: cpp\nmessage: x\nrule:\n  any: [{kind: comment, regex: 'x'}]\n",
            id="regex-nested-in-code-rule",
        ),
        pytest.param(
            "language: python\nmessage: x\nrule: {kind: comment}\nconstrants: {}\n",
            id="key-misspelled",
        ),
        pytest.param(
            "language: python\nmessage: x\nrule: {kind: comment}\nconfig: {}\n",
            id="config-key",
        ),
        pytest.param(
            "language: pyhton\nmessage: x\nrule: {kind: comment}\n",
            id="language-unknown",
        ),
        pytest.param(
            "language: [python]\nmessage: x\nrule: {kind: comment}\n",
            id="language-not-a-name",
        ),
        pytest.param("language: python\nrule: {kind: comment}\n", id="message-missing"),
        pytest.param("message: x\nregex: 'x'\n", id="language-missing"),
        # A rule's file names it.
        pytest.param("id: x\nlanguage: any\nmessage: x\nregex: 'x'\n", id="id"),
        pytest.param("", id="empty"),
    ],
)
def test_broken_rule_blocks(rules: Path, broken: str) -> None:
    (rules / "rules" / "broken.yml").write_text(broken)
    result = run(
        HOOK,
        {"tool_name": "Write", "tool_input": {"file_path": "a.md", "content": "x"}},
    )
    assert result.returncode == BLOCK, f"the call was not blocked: {result}"
    assert "broken.yml" in result.stderr, result.stderr


@pytest.mark.parametrize(
    ("languages", "comments"),
    [
        pytest.param(
            'cpp = [".cc"]\npython = [".py"]\n',
            "cpp:\n  kind: comentt\npython:\n  kind: comment\n",
            id="kind-unknown",
        ),
        pytest.param(
            'cpp = [".cc"]\npyhton = [".py"]\n',
            "cpp:\n  kind: comment\npyhton:\n  kind: comment\n",
            id="language-unknown",
        ),
        pytest.param(
            'python = [".py"]\n',
            "cpp:\n  kind: comment\npython:\n  kind: comment\n",
            id="language-without-suffixes",
        ),
    ],
)
def test_broken_comment_rule_blocks(rules: Path, languages: str, comments: str) -> None:
    (rules / "languages.toml").write_text(languages)
    (rules / "comments.yml").write_text(comments)
    result = run(
        HOOK,
        {"tool_name": "Write", "tool_input": {"file_path": "a.md", "content": "x"}},
    )
    assert result.returncode == BLOCK, f"the call was not blocked: {result}"
    assert "comments.yml" in result.stderr, result.stderr


# The traceback quotes the line that opens languages.toml, so the test looks for
# the note naming its path rather than the file name alone.
def test_broken_languages_blocks(rules: Path) -> None:
    (rules / "languages.toml").write_text("cpp = [\n")
    result = run(
        HOOK,
        {"tool_name": "Write", "tool_input": {"file_path": "a.md", "content": "x"}},
    )
    assert result.returncode == BLOCK, f"the call was not blocked: {result}"
    note = f"while reading {rules / 'languages.toml'}"
    assert note in result.stderr, result.stderr


# A suffix two languages claim, in any case, stops the rules from loading rather
# than let the language named last win; a file's suffix starts at its last dot, so a
# language given another, or none, applies to no file.
@pytest.mark.parametrize(
    ("cpp", "error"),
    [
        ('[".PY"]', r"`\.PY` is a suffix of python and of cpp"),
        ('["cc"]', r"`cc` is not a file suffix"),
        ('[".tar.gz"]', r"`\.tar\.gz` is not a file suffix"),
        ("[]", r"length >= 1"),
    ],
    ids=["claimed-twice", "without-dot", "two-dots", "none"],
)
def test_suffixes_that_stop_loading(rules: Path, cpp: str, error: str) -> None:
    languages = f'python = [".py"]\ncpp = {cpp}\nprose = [".md"]\n'
    (rules / "languages.toml").write_text(languages)
    with pytest.raises(ValueError, match=error):
        text_decision("a.md", WholeText("x"))


def test_rules_directory_missing_fails(rules: Path) -> None:
    (rules / "rules").rename(rules / "rule")
    with pytest.raises(FileNotFoundError, match=r"text-rules/rules"):
        text_decision("a.md", WholeText("x"))


# The match of a rule that looks at the lines after it, here `import os`, may be
# new though the edit leaves its lines as they were: by the node it precedes, or by
# its place counted from the last sibling.
@pytest.mark.parametrize(
    "condition",
    ["{precedes: {pattern: import sys}}", "{nthChild: {position: 2, reverse: true}}"],
)
def test_rule_looking_below_its_match(
    rules: Path, tmp_path: Path, condition: str
) -> None:
    (rules / "rules" / "order.yml").write_text(
        "language: python\nmessage: os before sys\n"
        f"rule: {{all: [{{pattern: import os}}, {condition}]}}\n"
    )
    file = tmp_path / "a.py"
    file.write_text("import os\n")
    edit = Replacements([Replacement("import os\n", "import os\nimport sys\n")])
    assert text_decision(file, edit) == "deny", edit


def test_rule_in_a_yaml_file_applies(rules: Path) -> None:
    (rules / "rules" / "word.yaml").write_text(
        "language: any\nmessage: a forbidden word\nregex: '\\bforbidden\\b'\n"
    )
    edit = WholeText("a forbidden word")
    assert text_decision("a.txt", edit) == "deny", edit


# The file spells the edit's old text otherwise, which Claude Code finds: the key
# unsupported decides the edit.
@pytest.mark.parametrize(
    ("disk", "old"),
    [
        (
            "He said \N{LEFT DOUBLE QUOTATION MARK}hi\N{RIGHT DOUBLE QUOTATION MARK}.",
            'He said "hi".',
        ),
        (f"Fast {EM} and correct.", "Fast \\u2014 and correct."),
        ("Fast \\u2014 ok.", f"Fast {EM} ok."),
    ],
    ids=["curly-quotes", "escapes-decoded", "escapes-encoded"],
)
def test_edit_matching_another_spelling_is_unsupported(
    tmp_path: Path, policy: Path, disk: str, old: str
) -> None:
    policy.write_text('unsupported = "ask"')
    file = tmp_path / "a.md"
    file.write_text(f"{disk}\n")
    tool_input = {"file_path": str(file), "old_string": old, "new_string": "x"}
    assert decision(HOOK, "Edit", tool_input) == "ask", tool_input


# Claude Code still writes new_string, whose breach the rules deny before the key
# unsupported, silent by default, decides.
def test_edit_matching_another_spelling_is_judged(tmp_path: Path) -> None:
    file = tmp_path / "a.md"
    file.write_text("It\N{RIGHT SINGLE QUOTATION MARK}s a note.\n")
    tool_input = {
        "file_path": str(file),
        "old_string": "It's a note.",
        "new_string": f"It's a note {EM} with a dash.",
    }
    assert decision(HOOK, "Edit", tool_input) == "deny", tool_input


# Claude Code may delete the line's newline with a line an Edit empties; without the
# blank line, `    FIXME later` goes on the paragraph instead of being code.
def test_line_deleted_with_its_newline(tmp_path: Path) -> None:
    file = tmp_path / "a.md"
    file.write_text("Para text.\n# Heading\n    FIXME later\n")
    tool_input = {"file_path": str(file), "old_string": "# Heading", "new_string": ""}
    assert decision(HOOK, "Edit", tool_input) == "deny", tool_input


# Emacs locks a rule file with unsaved changes by a dangling symbolic link next to
# it, which the rules must not trip on.
def test_emacs_lock_of_a_rule_file_is_not_a_rule(rules: Path) -> None:
    (rules / "rules" / ".#dashes.yml").symlink_to("user@host.1:1")
    edit = WholeText(f"a {EM} b")
    assert text_decision("a.md", edit) == "deny", edit


@pytest.mark.parametrize(
    ("policy_text", "expected"), [("", "silent"), ('unsupported = "deny"', "deny")]
)
def test_notebook_edit_is_decided_by_unsupported(
    policy: Path, policy_text: str, expected: str
) -> None:
    policy.write_text(policy_text)
    found, reason = text_judgment("a.IPYNB", WholeText("x"))
    assert found == expected, (found, reason)
    assert found == "silent" or re.search(
        r"notebooks: .*a\.IPYNB; the user's policy denies such an edit", reason
    ), reason
    tool_input = {"notebook_path": "a.ipynb", "new_source": "x"}
    assert decision(HOOK, "NotebookEdit", tool_input) == expected, tool_input


def test_rules_with_the_same_message_are_counted_apart(rules: Path) -> None:
    dashes = (rules / "rules" / "dashes.yml").read_text()
    (rules / "rules" / "foo.yml").write_text(
        re.sub(r"(?m)^regex: .*$", "regex: 'foo'", dashes)
    )
    edit = Replacements([Replacement("a foo b", f"a {EM} b")])
    assert text_decision("a.md", edit) == "deny", edit


# A language that ast-grep does not read, which comments.yml gives no comment
# rule, is read as Markdown prose, whatever its name.
def test_prose_language_of_another_name(rules: Path) -> None:
    languages = (rules / "languages.toml").read_text()
    (rules / "languages.toml").write_text(languages.replace("prose", "markdown"))
    for rule_file in (rules / "rules").iterdir():
        text = rule_file.read_text()
        rule_file.write_text(text.replace("language: prose", "language: markdown"))
    edit = WholeText("Run `a FIXME b`, then FIXME.")
    assert text_decision("a.md", edit) == "deny", edit
