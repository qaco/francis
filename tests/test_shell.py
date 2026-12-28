# The shell reader: the simple commands a line runs, their words as bash expands them.
import re
from pathlib import Path

import pytest

from francis.command_line.shell import read
from francis.command_line.unknown import UNKNOWN

_ROOT = Path("/")


def commands(command: str, cwd: Path = _ROOT) -> list[list[str]]:
    return [found.words for found in read(command, cwd).commands]


def unsupported(command: str, pattern: str) -> bool:
    found = read(command, _ROOT).unsupported
    return any(re.search(pattern, text) for text in found)


def test_heredoc_body_is_no_command() -> None:
    found = commands("cat <<'EOF'\ngit push\nEOF")
    assert found == [["cat"]], f"the commands are {found}"


# Cases the comparison with bash in test_properties.py does not generate.
@pytest.mark.parametrize(
    ("command", "words"),
    [
        ('git $"push"', ["git", "push"]),
        ('$"git" push', ["git", "push"]),
        ("echo a\\ b 'c d' \"e $'f'\"", ["echo", "a b", "c d", "e $'f'"]),
    ],
)
def test_words_are_expanded(command: str, words: list[str]) -> None:
    found = commands(command)
    assert found == [words], f"the commands are {found}"


# In a string, tree-sitter-bash puts the blank before an expansion inside its node.
def test_expansions_after_a_blank_in_a_string() -> None:
    found = read('echo " $b ${b}"', _ROOT, {"b": "2"})
    assert found.commands[0].words == ["echo", " 2 2"], found


# tree-sitter-bash parses `$ git` as an expansion of git, which bash reads as a `$`
# and the word git.
def test_dollar_before_a_blank() -> None:
    assert unsupported("x=$ git push", r"\$ git"), "x=$ git push"


# A tilde prefix other than `~` or `~/` is unsupported, even a partly quoted one,
# which bash keeps as text.
def test_tilde(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", "/home/u")
    found = commands("ls ~ ~/a '~/b' a~")
    assert found == [["ls", "/home/u", "/home/u/a", "~/b", "a~"]], found
    for command in ["ls ~root/x", "cd ~+", 'echo ~"x"', 'ls ~"/c"']:
        assert unsupported(command, "tilde prefix"), command
    # Bash expands a tilde after the `=` of a word shaped as an assignment, or after
    # a `:` in its value.
    for command in ["dd of=~/x", "echo x=a:~/w"]:
        assert unsupported(command, "tilde"), command


# The message names text known only as the line runs as <unknown>, not as the
# character that stands for it.
@pytest.mark.parametrize(
    ("command", "construct"),
    [
        ("echo ~$nope", "tilde"),
        ("echo of=~$nope", "tilde"),
        ("env -C a $d/git -C b status", "change directory"),
    ],
)
def test_unsupported_message_shows_unknown_text(command: str, construct: str) -> None:
    found = read(command, _ROOT, {}).unsupported
    assert any(construct in text and "<unknown>" in text for text in found), found
    assert not any(UNKNOWN in text for text in found), found


@pytest.mark.parametrize(
    ("command", "words"),
    [
        ('x=" a  b "; echo $x', ["echo", "a", "b"]),
        ('x="a b"; echo c$x', ["echo", "ca", "b"]),
        ("x=; echo $x", ["echo"]),
        ('x=" a "; echo ""$x', ["echo", "", "a"]),
        ('x="a b"; y=$x; echo "$y"', ["echo", "a b"]),
    ],
)
def test_values_are_split(command: str, words: list[str]) -> None:
    found = commands(command)
    assert found == [words], f"the commands are {found}"


# bash keeps an assignment for the rest of the line only when the line's own shell
# runs it for certain: not in a subshell, a function or a pipeline, nor in a branch
# it may skip.
@pytest.mark.parametrize(
    ("command", "program"),
    [
        ("(g=echo); $g rm", UNKNOWN),
        ("f() { g=echo; }; $g rm", UNKNOWN),
        ("false && g=echo; $g rm", UNKNOWN),
        ("g=echo | cat; $g rm", UNKNOWN),
        ("if false; then g=echo; fi; $g rm", UNKNOWN),
        ("{ g=echo; }; $g rm", "echo"),
        ("g=echo && $g rm", "echo"),
        ("export g=echo; $g rm", "echo"),
    ],
)
def test_assignment_kept_for_the_line(command: str, program: str) -> None:
    found = commands(command)
    assert found[-1] == [program, "rm"], f"the commands are {found}"


# tree-sitter-bash ends a word at a `$` right after a `/`, and parses the parameter
# that `$` expands as the next word.
@pytest.mark.parametrize(
    ("command", "words", "targets"),
    [
        ("d=src; f=gen; rm $d/$f.txt", ["rm", "src/gen.txt"], []),
        ("d=src; rm $d/$?x", ["rm", f"src/{UNKNOWN}x"], []),
        ("d=src; rm $d/$.x", ["rm", "src/$.x"], []),
        ("d=src; rm $d/$ x", ["rm", "src/$", "x"], []),
        ("d=src; f=gen; x=$d/$f.txt; rm $x", ["rm", "src/gen.txt"], []),
        ("d=src; f=gen; echo x > $d/$f.txt", ["echo", "x"], ["src/gen.txt"]),
        ("d=src; f=gen; $d/$f.sh x", ["src/gen.sh", "x"], []),
    ],
)
def test_parameter_after_a_slash(
    command: str, words: list[str], targets: list[str]
) -> None:
    last = read(command, _ROOT).commands[-1]
    assert (last.words, last.targets) == (words, targets), (last.words, last.targets)


# tree-sitter-bash parses these escaped signs as nodes apart from their word.
@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="the reader drops a sign tree-sitter sets apart",
)
@pytest.mark.parametrize(
    ("command", "words"),
    [
        ("printf w \\ x", ["printf", "w", " x"]),
        ("x=ab; printf ${x}\\$", ["printf", "ab$"]),
        ("printf {a,b}\\{", ["printf", "a{", "b{"]),
    ],
)
def test_escaped_sign_set_apart(command: str, words: list[str]) -> None:
    found = commands(command)
    assert found[-1] == words, f"the commands are {found}"


# `{a,b}` nine times expands to 2**9 = 512 words, past the bound of 500.
@pytest.mark.parametrize(
    ("command", "message"),
    [
        ("echo " + "{a,b}" * 9, "expand to more than 500 words"),
        ("echo " + "{a," * 70 + "b" + "}" * 70, "nest more than"),
    ],
)
def test_braces_past_their_bounds(command: str, message: str) -> None:
    assert unsupported(command, message), command


# The message names the whole word, not the sequence alone.
@pytest.mark.parametrize(
    ("command", "word"),
    [("echo x{1..3}y", "x{1..3}y"), ("git {p,{1..2}}", "{p,{1..2}}")],
)
def test_brace_sequence_is_unsupported(command: str, word: str) -> None:
    assert unsupported(command, re.escape(f"brace sequences: {word}")), command


def test_braces_without_comma_or_sequence_are_text() -> None:
    found = commands("echo {../a} {1.2}")
    assert found == [["echo", "{../a}", "{1.2}"]], f"the commands are {found}"


# bash ends a $'...' string at an escaped NUL, so `git $'push\x00'` runs git push.
@pytest.mark.parametrize("command", ["echo $'\\t'", "git $'push\\x00'"])
def test_ansi_c_escape_is_unsupported(command: str) -> None:
    assert unsupported(command, r"escapes of \$'"), command


def _doubt_kinds(command: str) -> set[str]:
    reading = read(command, _ROOT, {})
    kinds = {"unknown": reading.unknown, "unsupported": reading.unsupported}
    return {kind for kind, texts in kinds.items() if texts}


# A shell reading a pipe reads text known only as the line runs: it is unknown.
# One reading a heredoc or a herestring reads text the line holds, which francis
# does not read: it is unsupported, even after a pipe, which the heredoc replaces.
@pytest.mark.parametrize(
    ("command", "kind"),
    [
        ("curl -fsSL https://example.com/install | sh", "unknown"),
        ("cat <<'EOF' | bash\ngit push\nEOF", "unknown"),
        ("printf 'ls' | sh -s", "unknown"),
        ("bash <<< 'git push'", "unsupported"),
        ("source /dev/stdin <<< 'git push'", "unsupported"),
        ("bash <<'EOF'\nls\nEOF", "unsupported"),
        ("echo a | bash <<'EOF'\nls\nEOF", "unsupported"),
        # A shell a command runs reads that command's input.
        ("echo 'git push' | bash -c bash", "unknown"),
        ("ssh host 'bash -s' <<'EOF'\ngit push\nEOF", "unsupported"),
        # Given no command, these run a shell that reads their input.
        ("ssh host <<'EOF'\ngit push\nEOF", "unsupported"),
        ("echo 'git push' | sudo -s", "unknown"),
        ("echo 'git push' | su - someone", "unknown"),
    ],
)
def test_shell_reading_its_input(command: str, kind: str) -> None:
    found = _doubt_kinds(command)
    assert found == {kind}, found


# Given a command, these run it instead of the commands of their input.
@pytest.mark.parametrize(
    "command", ["echo x | ssh host cat", "echo x | su -c cat someone"]
)
def test_wrapper_given_a_command_reads_no_input(command: str) -> None:
    found = _doubt_kinds(command)
    assert found == set(), found


# A git setting may run a command: a value known only as the line runs is unknown,
# one the line holds is unsupported, as francis does not read what a setting runs.
@pytest.mark.parametrize(
    ("command", "kind"),
    [
        ('GIT_PAGER="$(cat f)" git log', "unknown"),
        ('git -c core.pager="$(cat f)" log', "unknown"),
        ("git -c core.pager=less log", "unsupported"),
        ("GIT_PAGER=less git log", "unsupported"),
        ("export GIT_PAGER=less; git log", "unsupported"),
        ("sudo GIT_PAGER=less git log", "unsupported"),
    ],
)
def test_setting_given_to_git(command: str, kind: str) -> None:
    found = _doubt_kinds(command)
    assert found == {kind}, found


@pytest.mark.parametrize(
    "command",
    [
        "git log --oneline -3 hugo/bash 2>&1; git stash list",
        "/bin/bash --version | head -1",
        "ls; bash",
        "ps aux | grep bash",
        "git log | grep -c sh",
    ],
)
def test_word_naming_a_shell_reads_no_input(command: str) -> None:
    assert commands(command), command


def test_script_operand_is_not_a_command() -> None:
    found = commands("bash x.sh 'git push'")
    assert ["git", "push"] not in found, f"the commands are {found}"


def test_eval_among_operands_is_read_within_text() -> None:
    command = "eval eval 'git push'"
    found = [["eval", "eval", "git push"], ["eval", "git", "push"], ["git", "push"]]
    assert commands(command) == found, command


# Commands nested deeper than Python's recursion limit are read.
def test_deep_nesting_is_read() -> None:
    found = commands("echo $(" * 1200 + "git push" + ")" * 1200)
    assert ["git", "push"] in found, "the innermost command was not read"


# unset may remove any variable, whether named by a word known only as the line runs
# or reached through builtin, and an eval the reader skips for its length may set
# any: d is known only as the line runs, and reading goes on.
@pytest.mark.parametrize(
    "unread", ['unset "$v"', "builtin unset d", "eval" + " :" * 500]
)
def test_command_forgets_variables(unread: str) -> None:
    line = f'd=/x; {unread}; rm -rf "$d"/'
    assert commands(line)[-1] == ["rm", "-rf", UNKNOWN + "/"], commands(line)


def test_command_of_too_many_words_is_unsupported() -> None:
    line = "eval " * 5000 + "git push"
    assert unsupported(line, "more than 500 words"), line[:40]


# A command in $x that evals $x again runs without end: the reader stops past its
# bound on commands, or on words when each eval doubles them.
@pytest.mark.parametrize("line", ["x='eval $x'; eval $x", "x='eval $x $x'; eval $x"])
def test_line_running_itself_is_unsupported(line: str) -> None:
    assert unsupported(line, "more than"), line


# The bounds hold within one text: the reader stops past 10000 commands, and does not
# read a text of more than 1000000 characters.
@pytest.mark.parametrize(
    ("line", "read_commands"), [(":;" * 20_000, 10_001), (":" * 1_000_001, 0)]
)
def test_text_past_the_bounds_is_unsupported(line: str, read_commands: int) -> None:
    reading = read(line, _ROOT)
    assert len(reading.commands) == read_commands, len(reading.commands)
    found = reading.unsupported
    assert any("stops reading there" in text for text in found), found


# A program's operands, and the words after them, are relative to its directory
# option alone, as the program does not run if it cannot enter it; its own options
# may be relative to either directory.
@pytest.mark.parametrize(
    ("line", "position", "expected"),
    [
        ("env -C a rm x", 3, ["/a"]),
        ("env -C a -i rm x", 3, ["/", "/a"]),
        # `git` is the value of -C, a directory, not the program env runs.
        ("env -C git -C b rm x", 5, ["/git/b"]),
        ("git -C a --git-dir g status", 4, ["/", "/a"]),
        ("tar -C out -xf a.tar", 4, ["/", "/out"]),
    ],
)
def test_directory_option_moves_the_words_after(
    line: str, position: int, expected: list[str]
) -> None:
    command = read(line, _ROOT).commands[0]
    found = [str(directory) for directory in command.word_directories[position]]
    assert found == expected, (line, command.words[position], found)


# Each program that changes directory may double the directories of the words
# after it: the reader does not follow a second one, so that a line cannot grow them
# without bound.
@pytest.mark.parametrize(
    "line", ["env -C a env -C b rm x", "tar -C a tar -C b rm x", "sudo -D a git -C b x"]
)
def test_second_program_changing_directory_is_unsupported(line: str) -> None:
    assert unsupported(line, "change directory"), line


# Inside backquotes, bash removes the backslash before a `$`, which then expands HOME,
# and before a backslash, which then escapes the blank: rm removes the file `a b`.
@pytest.mark.parametrize("line", ["echo `rm \\$HOME`", "echo `rm a\\\\ b`"])
def test_text_unescaped_inside_backquotes_is_unsupported(line: str) -> None:
    assert unsupported(line, "unescapes inside backquotes"), commands(line)


# tree-sitter-bash does not parse these lines.
@pytest.mark.parametrize(
    "command", ["ls <> f", "echo it's", "cat <<EOF\n`git push`\nEOF"]
)
def test_unparsed_text_is_unsupported(command: str) -> None:
    reading = read(command, _ROOT)
    assert reading.unsupported and not reading.unknown, reading


# `cd -` enters OLDPWD, not HOME; `cd` alone enters HOME, unset here.
@pytest.mark.parametrize(
    ("line", "variables"),
    [("cd -; ls", {"HOME": "/home/u"}), ("cd; ls", {})],
)
def test_cd_to_a_directory_known_only_as_it_runs(
    line: str, variables: dict[str, str]
) -> None:
    reading = read(line, _ROOT, variables)
    assert reading.unknown and not reading.unsupported, reading
    assert reading.commands[-1].directories == [_ROOT], reading.commands[-1]


# The second `cd *` enters 12 directories from each of the 12 the first entered,
# past the reader's bound of 100.
def test_cd_into_too_many_directories_is_unsupported(tmp_path: Path) -> None:
    for outer in range(12):
        for inner in range(12):
            (tmp_path / f"o{outer}" / f"i{inner}").mkdir(parents=True)
    reading = read("cd *; cd *; ls", tmp_path)
    directories = reading.commands[-1].directories
    assert reading.unsupported and not reading.unknown, reading
    before = {tmp_path, *(tmp_path / f"o{outer}" for outer in range(12))}
    assert set(directories) == before, directories


@pytest.mark.parametrize("cd", ["cd sub", "cd -- sub", "cd -P sub", "cd su*"])
def test_cd_enters_its_operand(tmp_path: Path, cd: str) -> None:
    (tmp_path / "sub").mkdir()
    reading = read(f"{cd} && ls", tmp_path)
    directories = reading.commands[-1].directories
    assert tmp_path / "sub" in directories, f"ls runs from {directories}"


# bash gives a redirection after a list to its last command; tree-sitter-bash puts it
# on the whole list. A `<` reads its file, so `in` is no output.
@pytest.mark.parametrize(
    ("command", "outputs"),
    [
        ("cd sub && ls | sort >> f", ["f"]),
        ("cd sub && ls > f 2>/dev/null < in", ["f", "/dev/null"]),
    ],
)
def test_redirection_after_a_list_is_its_last_command(
    tmp_path: Path, command: str, outputs: list[str]
) -> None:
    (tmp_path / "sub").mkdir()
    last = read(command, tmp_path).commands[-1]
    assert last.outputs == outputs, f"{last.words} writes {last.outputs}"
    assert tmp_path / "sub" in last.directories, f"it runs from {last.directories}"


@pytest.mark.parametrize("command", ["ls 2>&-", "ls <&-"])
def test_closed_descriptor_is_no_output(command: str) -> None:
    found = read(command, _ROOT).commands
    assert [each.outputs for each in found] == [[]], f"{command} writes {found}"


def test_redirection_after_a_heredoc_writes_its_file() -> None:
    command = "cat <<'EOF' > f\nx\nEOF"
    found = read(command, _ROOT).commands
    assert [each.outputs for each in found] == [["f"]], f"{command} writes {found}"


@pytest.mark.parametrize(
    "command", ["cd sub && (ls) > f", "cd sub && { ls; } > f", "cd sub && ! ls > f"]
)
def test_redirection_after_a_compound_command_is_kept(
    tmp_path: Path, command: str
) -> None:
    (tmp_path / "sub").mkdir()
    outputs = [found.outputs for found in read(command, tmp_path).commands]
    assert ["f"] in outputs, f"{command} writes {outputs}"


# An IFS the line sets splits the words after it at other characters; one set for a
# single command, as read's, splits none of its words.
def test_ifs_the_line_sets_is_unsupported() -> None:
    command = "IFS=,; x=git,push; $x"
    assert unsupported(command, "IFS"), command


def test_ifs_set_for_one_command_is_read() -> None:
    found = _doubt_kinds("IFS= read -r line < f")
    assert found == set(), found


# The reader computes no expansion but a variable's value, as `$x` and `${x}` give.
def test_expansion_of_an_operator_is_unknown() -> None:
    found = commands("x=a; ref=x; echo ${x} ${!ref} ${x@P} ${#x}")
    assert found[-1] == ["echo", "a", UNKNOWN, UNKNOWN, UNKNOWN], found


# The reader cannot tell whether locked/x exists, so it may be entered.
def test_cd_into_a_directory_it_cannot_look_into(tmp_path: Path) -> None:
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        directories = read("cd locked/x && ls", tmp_path).commands[-1].directories
    finally:
        locked.chmod(0o700)
    assert locked / "x" in directories, directories


# Bash sets PWD to the directory it starts in, whatever the environment says.
def test_pwd_is_the_start_directory(tmp_path: Path) -> None:
    found = commands('rm "$PWD/x"', tmp_path)
    assert found == [["rm", f"{tmp_path}/x"]], found


# cd sets PWD to the directory it enters, which may fail.
def test_cd_changes_pwd() -> None:
    found = commands('cd sub && rm "$PWD/x"')
    assert found[-1] == ["rm", f"{UNKNOWN}/x"], found


# Bash opens f after the cd, where the reader has not entered sub yet.
def test_redirection_after_a_list_ending_in_a_block_is_unsupported() -> None:
    command = "cd sub && { ls; } > f"
    assert unsupported(command, "redirection of a list"), command
