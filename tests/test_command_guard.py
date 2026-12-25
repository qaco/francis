# The command guard's decisions, under tests/data's policy or one a test writes.
from collections.abc import Iterator
from pathlib import Path

import msgspec
import pytest

from judging import command_decision, command_judgment, git

GIT_ALIASES = {
    "amend": "commit --amend --no-edit",
    "pf": "push --force",
    "save": '!git stash push -m "$1"',
    "rewind": "!f() { git rebase -i HEAD~${1:-2}; }; f",
    "lg": "log --oneline --graph",
    "loop": "!git loop",
    "wrap": "!timeout 5 rm x",
    "unparsable": "!ls <> f",
    "up": "pull --rebase",
    "g": "!git",
    "pc.command": "push",
    # git runs its own status, whatever an alias of that name says.
    "status": "push",
}


# Use a git config of the test's own: the machine's aliases would change the decisions.
@pytest.fixture(scope="module", autouse=True)
def aliases(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    configs = tmp_path_factory.mktemp("configs")
    with pytest.MonkeyPatch.context() as env:
        env.setenv("GIT_CONFIG_NOSYSTEM", "1")
        env.setenv("GIT_CONFIG_GLOBAL", str(configs / "gitconfig"))
        for name, expansion in GIT_ALIASES.items():
            git(Path(), "config", "--global", f"alias.{name}", expansion)
        yield


_COMMAND_LINES = [
    ("deny", "git commit -m x"),
    ("deny", "git commit"),
    ("deny", "git push origin main"),
    ("deny", "git -C /src/repo commit -m x"),
    ("deny", "git -c user.name=x commit -m x"),
    ("deny", "git --no-pager -C repo push"),
    # The table says --no-pager takes no value: push is the subcommand for certain.
    ("deny", "git --no-pager push origin"),
    ("deny", "/usr/bin/git commit -m x"),
    ("deny", "GIT_EDITOR=true git commit"),
    ("deny", "cd repo && git status && git push"),
    ("deny", "git status\ngit commit -m x"),
    ("deny", "git --attr-source HEAD push"),
    ("deny", "echo $(git commit -m x)"),
    ("deny", 'out="$(git push 2>&1)"'),
    ("deny", "echo `git push`"),
    ("deny", 'echo "`git push`"'),
    ("deny", "echo ${v#p}; git push"),
    ("deny", "curl https://x/y#frag && git push"),
    # A lone quote in a heredoc body or a comment must not hide the commands after it.
    ("deny", "cat > n.md <<EOF\nDon't forget\nEOF\necho $(git push)"),
    ("deny", "cat > n.md <<EOF\nDon't forget\nEOF\ncd r&&git push"),
    ("deny", "# Let's push\ngit push\n# That's it"),
    ("deny", 'cat > n.md <<EOF\nDon\'t forget\nEOF\nbash -c "git push"'),
    # Bash expands these words to push, and programs and subcommands match in any case.
    ("deny", "git $'push'"),
    ("deny", "git push$''"),
    # A word francis does not expand, in an argument, a value or a redirection, is
    # read as one known only as the line runs, and the reading goes on past it.
    ("deny", "cut -d$'\\t' -f1 a.tsv && git push"),
    ("deny", "touch f{1..3} && git push"),
    ("deny", "IFS=$'\\n'; git push"),
    ("deny", "ls > ~+/f; git push"),
    ("deny", "git {push,}"),
    ("deny", "GIT push"),
    ("deny", "git PUSH"),
    ("deny", "Bash -c 'git push'"),
    # Grouped short options: the last one, if it takes a value, takes the next word.
    ("deny", "bash -euo pipefail -c 'git push'"),
    ("deny", "bash -co pipefail 'git push'"),
    ("deny", "su -lc 'git push'"),
    ("ask", "echo 'git push' | sudo -iu root bash"),
    # Any word that names a program counts as a run of it, even an argument of echo,
    # which runs none.
    ("deny", "echo git push"),
    # A program or subcommand known only at run time may be any: the policy's unknown
    # key decides.
    ("ask", "git $unset_variable"),
    ("ask", "$(echo git) push"),
    ("ask", "x=ls; x=git; $x push"),
    ("ask", "a=(git push); $a"),
    # Also the program a wrapper or xargs runs.
    ("ask", 'sudo "$g" push'),
    ("ask", 'xargs sudo "$g" push'),
    ("deny", 'x="git push"; $x'),
    ("deny", 'x="push origin"; git $x'),
    ("deny", 'x="pr create"; gh $x'),
    # Quoted, "pr create" is one word: a subcommand gh does not define, maybe an alias.
    ("ask", 'x="pr create"; gh "$x"'),
    # read, printf -v, eval and source set variables the guard does not follow.
    ("ask", "read SHELL <<< git; $SHELL push"),
    ("ask", "printf -v SHELL git; $SHELL push"),
    ("ask", "printf -vSHELL git; $SHELL push"),
    ("ask", "builtin eval SHELL=git; $SHELL push"),
    ("ask", "eval SHELL=git; $SHELL push"),
    ("ask", "source env.sh; $SHELL push"),
    # Yet a variable the environment already sets, as HOME, which selects
    # git's settings, is taken to keep its value, so a git run after
    # activating a virtualenv is still judged.
    ("silent", "source env.sh && git log -1"),
    ("silent", "read x; echo $x"),
    # A variable a loop sets may hold, in its next turn, what it set before.
    ("ask", "for i in 1 2; do $SHELL push; SHELL=git; done"),
    ("ask", "while true; do $SHELL push; read SHELL; done"),
    ("ask", "for i in 1 2; do $SHELL push; source env.sh; done"),
    ("ask", "for i in 1; do for SHELL in git; do $SHELL push; done; done"),
    ("silent", "for f in a b; do ls $f; done"),
    # A backslash-newline joins the lines, even inside a word or twice in a row.
    ("deny", "g\\\nit push"),
    ("deny", "gh p\\\nr create"),
    ("deny", "git pu\\\n\\\nsh"),
    ("ask", "cat <<EOF\n`git push`\nEOF"),
    ("ask", "cat <<EOF\n$HOME `git push`\nEOF"),
    ("silent", "cat <<'EOF'\n`git push`\nEOF"),
    # tree-sitter-bash leaves these command substitutions as plain text, which bash
    # runs: in a `<<-` body indented by tabs, a pattern, and a default value.
    ("ask", "cat <<-EOF\n\t$(git push)\n\tEOF"),
    ("ask", 'echo "${x#$(git push)}"'),
    ("ask", "echo ${x:=`git push`}"),
    # Inside backquotes, bash removes the backslash before a backquote, which then
    # starts a command substitution; inside `$(...)` it stays a backquote.
    ("ask", "echo `echo \\`git push\\``"),
    ("ask", 'echo `echo "\\`git push\\`"`'),
    ("silent", "echo $(echo \\`git push\\`)"),
    # Settings given to git, and variables git reads that the line sets, may make git
    # run any command; the guard does not read what they run.
    # git config may change the aliases of the commands after it.
    ("ask", "git config alias.lg push && git lg"),
    ("silent", "git lg && git config alias.lg push"),
    ("ask", "git -c core.pager='git push' log"),
    ("ask", "git -c user.name=x log"),
    ("ask", "X='git push' git --config-env=core.pager=X log"),
    ("ask", "GIT_PAGER='git push' git log"),
    ("ask", "GIT_CONFIG_GLOBAL=x.cfg git status"),
    ("ask", "HOME=/tmp/x git log"),
    ("ask", "export XDG_CONFIG_HOME=/tmp/x; git log"),
    ("ask", "export GIT_EXEC_PATH=bin; git status"),
    ("ask", "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.pager git status"),
    ("ask", "echo push | xargs git"),
    ("ask", "echo push | xargs -n 1 git"),
    # With -I, xargs puts the words it reads in place of the string -I names, here
    # `{}`, even before the last word.
    ("ask", "echo merge | xargs -I{} gh pr {} 3"),
    # A shell run by env or sudo, past their variable assignments, reads its input.
    ("ask", "echo 'git push' | env X=1 bash"),
    # So does a shell in a block the pipe feeds, and one reading a script or
    # its input from a file known only as the line runs.
    ("ask", "echo 'git push' | if true; then bash; fi"),
    ("ask", "bash <(echo 'git push')"),
    ("ask", "bash < <(echo 'git push')"),
    ("ask", "echo 'git push' | sudo X=1 bash"),
    ("silent", "echo x | xargs git status"),
    ("silent", "wc -l f | xargs"),
    ("ask", "echo it's"),
    ("deny", "git push\necho it's"),
    # An option that runs a command, given by a prefix or past the operands.
    ("deny", "git rebase --exe 'git push' main"),
    ("deny", "git difftool HEAD -x 'git push'"),
    ("deny", "rsync -av src/ host:dst/ -e 'git push'"),
    ("deny", "fish --command='git push'"),
    # A shell's options may sit between -c and its command, or share a word with -c.
    ("deny", "bash -c -- 'git push'"),
    ("deny", "sh -ec 'git push'"),
    ("deny", "env -S 'git push'"),
    ("deny", "env --split-string='git push'"),
    ("deny", "su -c 'git push' someone"),
    ("deny", "trap 'git push' EXIT"),
    ("deny", "rsync -e 'git push' a host:b"),
    ("deny", "tar --to-command='git push' -xf a.tar"),
    ("deny", "sort --compress-program='git push' f"),
    ("deny", "git rebase -x 'git push' main"),
    # An alias the line defines is unsupported, which the tests' policy asks about;
    # alias given no definition runs nothing.
    ("ask", "alias g=git\ng push"),
    ("ask", "command alias g=git\ng push"),
    ("deny", "alias g=git\ngit push"),
    ("silent", "alias g"),
    ("deny", "ssh -p 22 host 'cd repo && git push'"),
    ("silent", "ssh host"),
    ("deny", "script -q -c 'git push' /dev/null"),
    # These programs read options past their operands too, up to the program they run.
    ("deny", "su someone -c 'git push'"),
    ("deny", "su someone -c'git push'"),
    ("deny", "su someone -c ls; git push"),
    ("deny", "git rebase main -x 'git push'"),
    ("deny", "flock -w 5 /tmp/l -c 'git push'"),
    ("deny", "flock -w 5 /tmp/l bash -c 'git push'"),
    ("deny", "watch -n 1 'git push'"),
    ("deny", "git submodule foreach 'git push'"),
    # A git shell alias gets the words after it, and alias.pc.command defines pc.
    ("deny", "git g push"),
    ("deny", "git pc"),
    # git may correct a subcommand it does not know, even where it cannot list commands.
    ("ask", "git psh"),
    ("ask", "git -C /nonexistent psh"),
    # A -c whose value is known only at run time may define any alias: ask, not fail.
    ("ask", 'git -c "$FRANCIS_TESTS_UNSET" st'),
    ("silent", "git status"),
    ("deny", 'bash -c "git commit -m x"'),
    ("deny", 'eval "git push"'),
    ("deny", 'dash -c "git push"'),
    ("deny", 'fish -c "git push"'),
    # all_but exempts list only as the subcommand: in `stash -m list` it is -m's value.
    ("deny", "git stash"),
    ("deny", "git stash -u"),
    ("deny", "git -C repo stash drop"),
    ("deny", "git stash -m list"),
    ("silent", "git stash list"),
    ("silent", "git stash show -p stash@{0}"),
    ("deny", "git amend"),
    ("deny", "git pf"),
    ("deny", "git save wip"),
    ("silent", "git lg"),
    ("ask", "git rewind 3"),
    # Git matches alias names in any case, and takes aliases from -c too.
    ("deny", "git AMEND"),
    ("deny", "git -c alias.x=push x"),
    ("deny", "git -c alias.X=push x"),
    ("ask", "git loop"),
    ("silent", "git log --grep commit"),
    ("silent", "git -C repo diff --cached"),
    ("silent", "git commit-graph write"),
    ("silent", 'grep -rn "git commit" .'),
    ("silent", "ls"),
    ("deny", "gh pr create --fill"),
    ("deny", "gh pr --repo o/r merge 3"),
    ("deny", "gh pr -R o/r comment 3 -b x"),
    # A gh group reads an option it does not define, short or long, as taking the
    # next word.
    ("deny", "gh pr -m 3 merge"),
    ("deny", "gh pr --admin 3 merge"),
    ("deny", "git --shallow-file status push"),
    # bash's -o in a group takes the next word, and reads the letters after it.
    ("deny", "bash -oc pipefail 'git push'"),
    # tar's first word without a dash gives options, whose values follow it; -I's
    # is a program to run.
    ("ask", "tar cIf 'git push' a.tar ."),
    ("silent", "tar xzf a.tar.gz"),
    # The guard does not read the command these options run.
    ("ask", "ssh -o ProxyCommand='git push' host true"),
    ("ask", "tar -cf /dev/null --checkpoint-action=exec='git push' ."),
    ("ask", "git grep -O'git push;' x"),
    # find's -exec runs the words after it, which the guard reads.
    ("silent", "find -exec ls ;"),
    ("deny", "GH_REPO=o/r gh pr merge 3"),
    ("deny", 'cd repo && bash -c "gh pr comment 3 -b x"'),
    ("silent", "gh pr view 3 --comments"),
    ("silent", "gh pr list --repo o/r"),
    ("silent", "gh pr checkout 3"),
    ("deny", "gh codespace list"),
    ("ask", "gh prc --fill"),
    ("silent", "gh issue list"),
    ("silent", "gh"),
    ("ask", "git pull"),
    ("ask", "git up"),
    ("ask", "git rebase -i main"),
    ("ask", "git branch -D feature"),
    ("ask", "git branch -Dr origin/feature"),
    ("ask", "git branch --del feature"),
    ("ask", "gh api -XDELETE repos/o/r/labels/x"),
    ("ask", "gh api repos/o/r/issues -f title=x"),
    # A word known only at run time may be the one a rule reads, as -D for git branch.
    ("ask", "git branch $unset_variable feature"),
    ("ask", "gh pr $unset_variable 3"),
    ("silent", "git branch -a"),
    ("silent", "git branch feature"),
    ("silent", "gh api repos/o/r/pulls/3/comments"),
    # Letters after one that takes a value are that value, as `f` in -Hf.
    ("silent", "gh api -Hf repos/o/r"),
    # An escaped backslash ending a line is literal, so the newline ends the command.
    ("ask", "git branch \\\n  -D feature"),
    ("ask", "echo a\\\\\ngit branch -D feature"),
    # A comment does not continue on the next line, even after a backslash.
    ("deny", "echo hi # see x\\\ngit commit -m y"),
    # A redirection, its descriptor number included, does not end the arguments.
    ("ask", "git branch >/dev/null -D feature"),
    ("ask", "git branch 2>&1 -D feature"),
    ("deny", "gh pr 2>&1 merge 3"),
    ("deny", "git pull && git push"),
    ("deny", "gh api -X DELETE repos/o/r; gh pr merge 3"),
]


@pytest.mark.parametrize(("expected", "command"), _COMMAND_LINES)
def test_command_line_is_read_as_bash_runs_it(expected: str, command: str) -> None:
    assert command_decision(command) == expected, command


# Bash ends `$'\\'` at its last quote, but tree-sitter-bash reads on to the next quote,
# past `git push`: the guard asks where bash's reading denies.
@pytest.mark.xfail(
    strict=True, raises=AssertionError, reason="tree-sitter reads past the string's end"
)
def test_ansi_c_string_ending_with_a_backslash() -> None:
    command = "echo $'\\\\'\ngit push\necho '"
    assert command_decision(command) == "deny", command


@pytest.mark.parametrize(
    ("expected", "command", "named"),
    [
        ("deny", "cd r && git push origin", "`git push`"),
        ("deny", "gh pr --repo o/r merge 3", "`gh pr merge`"),
        ("deny", "git stash drop", "`git stash drop`"),
        ("ask", "git branch -D x", "`git branch -D`"),
        ("ask", "git $unset_variable", "(git <unknown>)"),
        ("ask", "git psh", "(git psh (which git does not know and may correct"),
        ("ask", 'git -C "$d" co', "(git co (which may be an alias"),
        ("ask", 'env -C "$d" git co', "(git co (which may be an alias"),
        ("ask", "git stash $x", "(git stash <unknown> (which a rule may apply to"),
        (
            "ask",
            'bash -c "$X"',
            '(bash -c "$X" (whose effect is known only as the line runs))',
        ),
        ("ask", "cat f | bash", "(bash (whose effect is known only as the line runs))"),
        ("ask", "echo it's", "francis does not parse this text: 's"),
        (
            "ask",
            "env -C a git -C b status",
            "change directory in one command: env and git",
        ),
        ("ask", "gh prc", "francis does not read gh's aliases: gh prc"),
        ("ask", "$(echo git) push", "(a program the guard cannot name)"),
    ],
)
def test_reason_names_the_command(expected: str, command: str, named: str) -> None:
    found, reason = command_judgment(command)
    assert found == expected and named in reason, (command, found, reason)


@pytest.mark.parametrize(
    ("command", "sentence"),
    [
        ("git push", "The user's policy denies `git push`: leave it to the user"),
        ("ls <> f", "The guard cannot judge part of this line (francis does not"),
    ],
)
def test_reason_tells_a_rule_from_a_doubt(command: str, sentence: str) -> None:
    reason = command_judgment(command)[1]
    assert sentence in reason and reason.count("policy") == 1, reason


@pytest.mark.parametrize(
    "command",
    [
        "git -C {repo} x",
        "git --git-dir={repo}/.git x",
        "git --git-dir {repo}/.git x",
    ],
)
def test_alias_of_the_repository_the_command_names(
    tmp_path: Path, command: str
) -> None:
    repo = tmp_path / "repo"
    git(Path(), "init", "-q", str(repo))
    for name, expansion in [("x", "y"), ("y", "push")]:
        git(repo, "config", f"alias.{name}", expansion)
    command = command.format(repo=repo)
    assert command_decision(command, cwd=tmp_path) == "deny", command


@pytest.mark.parametrize(
    "command",
    [
        "cd repo && git x",
        "bash -c 'cd repo && git x'",
        "cd repo; bash -c 'git x'",
        "env -C repo git x",
    ],
)
def test_alias_of_the_repository_a_cd_enters(tmp_path: Path, command: str) -> None:
    repo = tmp_path / "repo"
    git(Path(), "init", "-q", str(repo))
    git(repo, "config", "alias.x", "push")
    assert command_decision(command, cwd=tmp_path) == "deny", command


# The alias is followed though the policy has no rule on git.
def test_alias_running_a_program_the_policy_rules(policy: Path, tmp_path: Path) -> None:
    policy.write_text('[rm.deny]\n"*" = {}\n')
    git(Path(), "init", "-q", str(tmp_path))
    git(tmp_path, "config", "alias.nuke", "!rm -rf build")
    assert command_decision("git nuke", cwd=tmp_path) == "deny", "git nuke"


# In b, where pusj is no alias, git may correct pusj to push.
def test_alias_of_one_directory_only(tmp_path: Path) -> None:
    for name in ("a", "b"):
        git(Path(), "init", "-q", str(tmp_path / name))
    git(tmp_path / "a", "config", "alias.pusj", "status")
    command = "cd ../b; git pusj"
    found = command_decision(command, cwd=tmp_path / "a")
    assert found == "ask", command


# Past a cd into a directory known only as the line runs, git may read the aliases
# of another repository than the current one.
def test_alias_after_a_cd_into_an_unknown_directory(
    policy: Path, tmp_path: Path
) -> None:
    policy.write_text(
        'unknown = "ask"\n[git.deny]\npush = {}\n[git.allow]\nstatus = {}\n'
        '[cd.allow]\n"*" = {}\n'
    )
    git(Path(), "init", "-q", str(tmp_path))
    git(tmp_path, "config", "alias.co", "status")
    command = 'cd "$unset_variable" && git co'
    assert command_decision(command, cwd=tmp_path) == "ask", command


# With no git on PATH the aliases are unknown, so pf may be any command.
def test_alias_of_a_tool_that_cannot_run(tmp_path: Path) -> None:
    command = "git pf"
    with pytest.MonkeyPatch.context() as env:
        env.setenv("PATH", str(tmp_path))
        assert command_decision(command) == "ask", command


_DOCKER_POLICY = """
[docker.deny]
rm = { with_args = ["-f", "--force", "."] }
kill = { without_args = ["--help"] }
tag = { with_operands = true }
"""


_GH_API_POLICY = """
[gh.ask.api]
with_args = ["-X", "--method"]
without_values = { "-X" = ["GET"], "--method" = ["GET"] }

[gh.allow.api]
with_values = { "-X" = ["GET"], "--method" = ["GET"] }
"""


# A value that lets a command through must be the only one given, and known.
@pytest.mark.parametrize(
    ("expected", "command"),
    [
        ("allow", "gh api -X GET repos/o/r"),
        ("allow", "gh api -XGET repos/o/r"),
        ("allow", "gh api -iX GET repos/o/r"),
        # --silent is one long option, not a group ending in -t, which takes a value.
        ("allow", "gh api --silent -X GET repos/o/r"),
        ("allow", "gh api --method=GET repos/o/r"),
        ("allow", "gh api -H 'Accept: x' --method GET repos/o/r"),
        ("ask", "gh api -X POST repos/o/r"),
        ("ask", "gh api -XPOST repos/o/r"),
        ("ask", "gh api -X GET -X POST repos/o/r"),
        # An unknown method is a doubt, and this policy has no unknown key.
        ("silent", "gh api -X $m repos/o/r"),
        ("silent", "gh api repos/o/r"),
    ],
)
def test_rule_on_option_values(policy: Path, expected: str, command: str) -> None:
    policy.write_text(_GH_API_POLICY)
    assert command_decision(command) == expected, command


# A value a deny rule names, or an allow rule excludes, counts when given among
# others, as gh keeps the last one given; gh reads `-X=DELETE` as -X given DELETE.
_DENY_DELETE = '[gh.deny]\napi = { with_values = { "-X" = ["DELETE"] } }'


@pytest.mark.parametrize(
    ("policy_text", "expected", "command"),
    [
        (_DENY_DELETE, "deny", "gh api -X GET -X DELETE r"),
        (
            '[gh.allow]\napi = { without_values = { "-X" = ["DELETE"] } }',
            "silent",
            "gh api -X GET -X DELETE r",
        ),
        (_DENY_DELETE, "deny", "gh api -X=DELETE r"),
    ],
)
def test_rule_on_one_of_the_values(
    policy: Path, policy_text: str, expected: str, command: str
) -> None:
    policy.write_text(policy_text)
    assert command_decision(command) == expected, command


# An allow rule reads short options given together as the program reads them:
# -i and -X in -iX, the value of -X apart.
def test_allow_rule_on_options_given_together(policy: Path) -> None:
    policy.write_text('[gh.allow]\napi = { with_args = ["-i"] }\n')
    command = "gh api -iX GET repos/o/r"
    assert command_decision(command) == "allow", command


# gh api writes when given a method other than GET, a field without -X GET, or --input.
_GH_API_READS_POLICY = """
[[gh.ask.api]]
with_args = ["-X", "--method", "-f", "-F"]
without_values = { "-X" = ["GET"], "--method" = ["GET"] }

[[gh.ask.api]]
with_args = ["--input"]

[[gh.allow.api]]
without_args = ["-X", "--method", "-f", "-F", "--input"]

[[gh.allow.api]]
with_values = { "-X" = ["GET"], "--method" = ["GET"] }
without_args = ["--input"]
"""


@pytest.mark.parametrize(
    ("expected", "command"),
    [
        ("allow", "gh api repos/o/r"),
        ("allow", "gh api -X GET search/issues -f q=x"),
        ("ask", "gh api search/issues -f q=x"),
        ("ask", "gh api -X POST repos/o/r"),
        ("ask", "gh api -X GET --input body.json repos/o/r"),
    ],
)
def test_rule_with_alternatives(policy: Path, expected: str, command: str) -> None:
    policy.write_text(_GH_API_READS_POLICY)
    assert command_decision(command) == expected, command


# A required option counts grouped or abbreviated; an exempting one only spelled out.
@pytest.mark.parametrize(
    ("expected", "command"),
    [
        ("deny", "docker rm -f c"),
        ("deny", "docker rm -vf c"),
        ("deny", "docker rm --for c"),
        ("deny", "docker rm --force=true c"),
        ("deny", "docker rm ."),
        ("deny", "docker rm -- ."),
        ("silent", "docker rm c"),
        ("silent", "docker rm --volumes c"),
        ("deny", "docker kill c"),
        ("silent", "docker kill --help"),
        ("deny", "docker kill --hel c"),
        ("silent", "docker tag --help"),
        ("deny", "docker tag a b"),
        ("deny", "docker tag -- -a"),
    ],
)
def test_rule_on_arguments(policy: Path, expected: str, command: str) -> None:
    policy.write_text(_DOCKER_POLICY)
    assert command_decision(command) == expected, command


# An exempting argument counts only as an option of git push: not as the value of
# -o, which takes one, nor past `--`, nor as an argument of another command find runs.
# Outside find, `;` is an argument like any other.
@pytest.mark.parametrize(
    ("expected", "command"),
    [
        ("silent", "git push --dry-run"),
        ("silent", "git push -n origin"),
        ("silent", "git push origin --dry-run"),
        ("silent", "git push ';' --dry-run"),
        ("deny", "git push -o --dry-run origin"),
        ("deny", "git push origin -- --dry-run"),
        ("deny", "find . -exec git push \\; -exec echo --dry-run \\;"),
        ("deny", "find . -exec git push {} + -exec echo --dry-run \\;"),
    ],
)
def test_exempting_argument_is_an_option(
    policy: Path, expected: str, command: str
) -> None:
    policy.write_text('[git.deny]\npush = { without_args = ["--dry-run", "-n"] }\n')
    assert command_decision(command) == expected, command


@pytest.mark.parametrize(
    ("unknown", "expected", "command"),
    [
        ('unknown = "deny"', "deny", "$(echo git) push"),
        ('unknown = "deny"', "deny", "git $unset_variable"),
        ('unknown = "silent"', "silent", "$(echo git) push"),
        ('unknown = "silent"', "silent", "git psh"),
        ('unknown = "silent"', "deny", "git push; $(echo git) push"),
        ('unknown = "ask"', "ask", "$(echo git) push"),
        ("", "silent", "$(echo git) push"),
    ],
)
def test_decision_on_what_the_guard_cannot_read(
    policy: Path, unknown: str, expected: str, command: str
) -> None:
    policy.write_text(f"{unknown}\n[git.deny]\npush = {{}}\n")
    assert command_decision(command) == expected, command


@pytest.mark.parametrize(
    ("unsupported", "expected", "command"),
    [
        ('unsupported = "deny"', "deny", "echo it's"),
        ('unsupported = "ask"', "ask", "ls <> f"),
        ('unsupported = "ask"', "deny", "ls <> f; git push"),
        # The reader reads on past two programs that change directory in one command.
        ('unsupported = "ask"', "deny", "env -C a git -C b status; git push"),
        ('unsupported = "ask"', "ask", "gh prc"),
        ('unsupported = "ask"', "ask", "git loop"),
        ('unknown = "ask"', "silent", "ls <> f"),
        ('unknown = "ask"', "silent", "gh prc"),
        ('unknown = "ask"', "silent", "git loop"),
        ("", "silent", "echo it's"),
    ],
)
def test_decision_on_what_francis_does_not_handle(
    policy: Path, unsupported: str, expected: str, command: str
) -> None:
    policy.write_text(f"{unsupported}\n[git.deny]\npush = {{}}\n[gh.deny]\npr = {{}}\n")
    assert command_decision(command) == expected, command


ALLOW_POLICY = """
[ls.allow]
"*" = {}

[tar.allow]
"*" = {}

[git.deny]
push = {}
commit = {}

[git.ask]
pull = {}

[git.allow]
status = {}
grep = {}
log = { without_args = ["--output"] }
stash = { all_but = ["drop", "clear"] }

[gh.allow]
pr = { only = ["view", "list"] }
"""


# Allowed when the policy covers every command, nested or aliased, none writing a file.
@pytest.mark.parametrize(
    ("expected", "command"),
    [
        ("allow", "git status"),
        ("allow", "git -C repo status"),
        ("allow", "ls -la"),
        ("allow", "ls $unset_variable"),
        ("allow", "git status && ls"),
        # export -n removes the export of a variable, and makes no name reference.
        ("allow", "export -n PATH; ls"),
        ("allow", "ls $(git status)"),
        ("allow", "ls > /dev/null 2>&1"),
        ("allow", "git status >&2"),
        ("allow", "git lg"),
        ("allow", "git stash list"),
        ("allow", "gh pr view 3"),
        ("allow", "gh pr --repo o/r view 3"),
        ("silent", "git status; rm -rf x"),
        ("silent", "ls $(rm x)"),
        ("silent", "ls | xargs git status"),
        ("silent", "ls && bash script.sh"),
        ("silent", "git rewind 3"),
        ("silent", "git"),
        ("silent", "ls > f"),
        ("silent", "{ git status; } > f"),
        ("silent", "git log --output=f"),
        ("silent", "git log --out=f"),
        ("silent", "git log $unset_variable"),
        ("silent", "git stash -q drop"),
        # git grep -O and tar's checkpoint exec run a program the guard does not judge.
        ("silent", "git grep -Ocat x"),
        ("allow", "git grep x"),
        ("silent", "tar --checkpoint-action=exec=x -cf a.tar ."),
        # /bin/ls, LS or a changed PATH may run another program than the policy's ls.
        ("silent", "/bin/ls"),
        ("silent", "LS"),
        ("silent", "PATH=. ls"),
        ("silent", "export PATH=.; ls"),
        ("deny", "ls; git push"),
        ("deny", "git status $(git push)"),
        ("ask", "git status; git pull"),
        ("deny", "git amend"),
        ("silent", "git $unset_variable"),
        ("silent", "git status && $(rm x)"),
        ("silent", "ls; echo it's"),
    ],
)
def test_allowed_line(policy: Path, expected: str, command: str) -> None:
    policy.write_text(ALLOW_POLICY)
    assert command_decision(command) == expected, command


_WRAPPERS_POLICY = f"""
{ALLOW_POLICY}
[xargs.allow]
"*" = {{}}

[find.allow]
"*" = {{}}

[sort.allow]
"*" = {{}}

[su.allow]
"*" = {{}}
"""


# bash -c or eval is allowed when the policy covers the text it runs; timeout, sudo or
# ssh never is, nor find given -exec or a word known only at run time, which may be
# -exec.
# A rule on a program covers the files it writes, as with find -delete or sort -o.
@pytest.mark.parametrize(
    ("expected", "command"),
    [
        ("allow", "bash -c 'git status'"),
        ("allow", "bash -c ls"),
        ("allow", "sh -c 'ls; git status'"),
        ("allow", "eval git status"),
        ("allow", "eval 'git status'"),
        ("allow", "eval eval ls"),
        ("allow", "find . -name x"),
        ("silent", "timeout 5 ls"),
        ("silent", "sudo -u root ls"),
        # ssh opens a tunnel back to this machine.
        ("silent", "ssh -f -N -R 2222:localhost:22 prod ls"),
        ("silent", "bash -c 'rm x'"),
        ("silent", "eval rm x"),
        ("silent", "eval 'ls; rm x'"),
        ("silent", "ls && bash script.sh"),
        ("silent", "ls | xargs ls"),
        ("silent", "find . -exec rm {} ;"),
        ("silent", "find . $X rm {} \\;"),
        # $X may be --compress-program, which runs a command.
        ("silent", 'sort "$X" f'),
        # su given no command runs a shell that reads its input.
        ("allow", "su -c ls root"),
        ("silent", "echo 'rm -rf x' | su root"),
        # ssh's ProxyCommand and bash's rcfile run code of their own.
        ("silent", "ssh -o ProxyCommand='rm -rf x' host ls"),
        ("silent", "bash --rcfile ./x.sh -ic ls"),
        ("allow", "find . -name '*.pyc' -delete"),
        ("allow", "sort -o out.txt f.txt"),
        ("deny", "timeout 5 git push"),
        ("deny", "sudo bash -c 'git push'"),
    ],
)
def test_allowed_wrapper(policy: Path, expected: str, command: str) -> None:
    policy.write_text(_WRAPPERS_POLICY)
    assert command_decision(command) == expected, command


# An allow rule on timeout loads but allows nothing: a run of timeout is unsupported.
@pytest.mark.parametrize(
    ("unsupported", "expected", "command"),
    [
        ("", "silent", "timeout 5 ls"),
        ('unsupported = "ask"', "ask", "timeout 5 ls"),
        ('unsupported = "ask"', "silent", "ls"),
    ],
)
def test_allow_rule_on_a_wrapper(
    policy: Path, unsupported: str, expected: str, command: str
) -> None:
    policy.write_text(f'{unsupported}\n[timeout.allow]\n"*" = {{}}\n')
    found, reason = command_judgment(command)
    assert found == expected, (command, found, reason)
    assert found != "ask" or "allow rules on timeout" in reason, reason


# Options of these git subcommands run a command, which the allow rule on git does
# not cover.
@pytest.mark.parametrize(
    ("expected", "command"),
    [
        ("allow", "git ls-remote ."),
        ("silent", "git ls-remote --upload-pack='touch p' ."),
        ("silent", "git clone -u 'touch p' file:///tmp/r d"),
        ("silent", "git clone -c core.sshCommand='touch p' host:r d"),
        ("silent", "git archive --remote=file:///tmp/r --exec='touch p' HEAD"),
        ("silent", "git --exec-path=/tmp/x log"),
        ("silent", "git push --receive-pack='touch p' ../other"),
        ("silent", "git bisect run rm -rf x"),
        ("silent", "git difftool -x 'touch p'"),
    ],
)
def test_allowed_git_running_a_command(
    policy: Path, expected: str, command: str
) -> None:
    policy.write_text('[git.allow]\n"*" = {}\n')
    assert command_decision(command) == expected, command


def test_allow_rule_on_a_wrapper_through_an_alias(policy: Path) -> None:
    policy.write_text('[git.allow]\n"*" = {}\n[timeout.allow]\n"*" = {}\n')
    assert command_decision("git wrap") == "silent", "git wrap"


def test_word_naming_a_wrapper(policy: Path) -> None:
    policy.write_text(
        'unsupported = "ask"\n[grep.allow]\n"*" = {}\n[timeout.allow]\n"*" = {}\n'
    )
    assert command_decision("grep timeout f") == "allow", "grep timeout f"


# "*" covers neither an alias, judged as its expansion, nor a word that may be one:
# an unknown word, or `sav`, which git may correct to the alias `save`.
@pytest.mark.parametrize(
    ("expected", "command"),
    [
        ("allow", "git push"),
        ("allow", "git lg"),
        ("allow", "gh pr create"),
        ("silent", "git rewind 3"),
        ("silent", "git sav"),
        ("silent", "git $unset_variable"),
        ("silent", "gh $unset_variable"),
        ("silent", "# a line that runs nothing"),
        ("silent", "git -c alias.x=x x"),
        ("silent", 'git -c "alias.x=!git status \'" x'),
        ("allow", "{ git status; } > /dev/null"),
    ],
)
def test_tool_allowed_whole(policy: Path, expected: str, command: str) -> None:
    policy.write_text('[git.allow]\n"*" = {}\n[gh.allow]\n"*" = {}\n')
    assert command_decision(command) == expected, command


@pytest.mark.parametrize(
    ("policy_text", "command", "expected"),
    [
        ('[rm.deny]\n"*" = {}', "rm -rf build", "deny"),
        ('[curl.ask]\n"*" = { with_args = ["-X"] }', "curl -X POST u", "ask"),
        ('[curl.ask]\n"*" = { with_args = ["-X"] }', "curl u", "silent"),
        ('[git.deny]\n"*" = { with_args = ["--force"] }', "git push --force", "deny"),
        # Past the subcommand, git's own options, as -c, which takes a value,
        # do not apply: -cf gives -c and -f to git branch.
        ('[git.deny]\n"*" = { with_args = ["-f"] }', "git branch -cf a b", "deny"),
    ],
)
def test_rule_on_any_run(
    policy: Path, policy_text: str, command: str, expected: str
) -> None:
    policy.write_text(policy_text)
    assert command_decision(command) == expected, command


# `$X` may be -f, the alias `unparsable` runs text tree-sitter-bash does not parse,
# and assigning r assigns PATH, which r names.
# `$x` may be any alias, which no deny or ask rule can apply to: the policy's unknown
# key does not decide.
@pytest.mark.parametrize(
    ("policy_text", "command"),
    [
        (
            '[git.ask]\npush = { with_args = ["-f"] }\n[git.allow]\npush = {}\n',
            "git push $X",
        ),
        ('[git.allow]\n"*" = {}\n[ls.allow]\n"*" = {}\n', "git unparsable"),
        ('[ls.allow]\n"*" = {}\n', "local -rn r=PATH; r=/tmp; ls"),
        ('unknown = "ask"\n[git.allow]\n"*" = {}\n', 'git "$x"'),
    ],
)
def test_line_in_doubt_is_not_allowed(
    policy: Path, policy_text: str, command: str
) -> None:
    policy.write_text(policy_text)
    assert command_decision(command) == "silent", command


def test_reason_names_the_allowed_commands(policy: Path) -> None:
    policy.write_text(ALLOW_POLICY)
    found, reason = command_judgment("git status && ls; ls")
    assert found == "allow" and "`git status`, `ls`." in reason, (found, reason)


_DOUBT_POLICY = """
[git.deny]
push = {}
branch = { with_args = ["-D"] }
stash = { all_but = ["list", "show"] }
merge = { without_args = ["--abort"] }
tag = { with_operands = true }
notes = { only = ["remove"] }

[gh.deny]
pr = { only = ["merge"] }
extension = { only = ["remove"] }
api = { with_args = ["-X"], without_values = { "-X" = ["GET"] } }
"""


# git notes' --ref, which the table of programs does not describe, may take the next
# word as its value, so a later `remove` may be the subcommand: the guard asks.
@pytest.mark.parametrize(
    ("expected", "command"),
    [
        ("deny", "gh pr merge 3"),
        ("ask", "gh pr $unset_variable 3"),
        ("deny", "gh extension -R o/r remove x"),
        ("deny", "gh pr -b x merge 3"),
        ("deny", "git notes remove"),
        ("ask", "git notes --ref foo remove"),
        ("ask", "git notes --ref foo --bar baz remove"),
        ("silent", "git notes --ref=foo list"),
        ("silent", "git notes list"),
        ("silent", "git tag"),
        ("silent", "gh api -X GET repos/o/r"),
        # $more may give -X again, with another method.
        ("ask", "gh api -X GET $more repos/o/r"),
    ],
)
def test_rule_in_doubt(policy: Path, expected: str, command: str) -> None:
    policy.write_text(f'unknown = "ask"\n{_DOUBT_POLICY}')
    assert command_decision(command) == expected, command


_KUBECTL_POLICY = """
unknown = "ask"

[kubectl.deny]
delete = {}
drain = { only = ["node"] }

[kubectl.allow]
get = {}
"""


# The guard does not know kubectl's options, so the word after one may be its value,
# not the subcommand: in doubt, a deny rule asks and an allow rule never applies.
@pytest.mark.parametrize(
    ("expected", "command"),
    [
        ("deny", "kubectl delete pod x"),
        ("deny", "kubectl --namespace=prod delete pod x"),
        ("ask", "kubectl -n prod delete pod x"),
        ("ask", "kubectl -v delete pod x"),
        ("ask", "kubectl -n x drain node n1"),
        ("silent", "kubectl -n x drain pod p1"),
        ("allow", "kubectl get pods"),
        ("silent", "kubectl -n get delete-me x"),
        ("silent", "kubectl -n prod get pods"),
        # The word known only as the line runs may be the subcommand.
        ("ask", 'kubectl -n prod "$verb" pod x'),
    ],
)
def test_subcommand_past_an_option_the_table_does_not_describe(
    policy: Path, expected: str, command: str
) -> None:
    policy.write_text(_KUBECTL_POLICY)
    assert command_decision(command) == expected, command


def test_reason_for_a_subcommand_it_cannot_tell(policy: Path) -> None:
    policy.write_text(_KUBECTL_POLICY)
    found, reason = command_judgment("kubectl -n prod delete pod x")
    assert found == "ask" and "put the subcommand right after" in reason, reason


@pytest.mark.parametrize(
    "broken",
    [
        "[git.deny",
        '[git.deny]\nstash = { al_but = ["list"] }',
        '[git.deny]\nstash = { only = ["pop"], all_but = ["list"] }',
        '[git.deny]\nstash = { all_but = "list" }',
        '[git]\noptions = ["-C"]',
        # No top-level list of programs: a program is allowed in its own "*" table.
        'allow = ["ls"]',
        'git = "ask"',
        "[unknown.deny]\npush = {}",
        # The table of programs knows no value of these options.
        '[gh.ask]\npr = { with_values = { "-X" = ["GET"] } }',
        '[ls.allow]\n"*" = { without_values = { "-l" = ["x"] } }',
        '[gh.ask]\npr = [{ with_values = { "-X" = ["GET"] } }]',
        "[git.allow]\nbranch = []",
        '[git.ask]\nbranch = [[{ with_args = ["-D"] }]]',
        "[git.deny]\npush = { only = [] }",
        "[git.deny]\npush = { all_but = [] }",
        "[git.deny]\npush = { with_args = [] }",
        "[git.deny]\npush = { without_args = [] }",
        '[gh.deny]\napi = { with_values = { "-X" = [] } }',
        "[gh.allow]\napi = { without_values = {} }",
        '[git.ask]\nbranch = { any = [{ with_args = ["-D"] }] }',
        # Names differing only in case are one: one's rules would replace the other's.
        "[git.deny]\npush = {}\n[GIT.ask]\npull = {}",
        "[git.deny]\npush = {}\nPUSH = {}",
    ],
)
def test_broken_policy_fails(policy: Path, broken: str) -> None:
    policy.write_text(broken)
    # Checked by the note below, which any error the policy raises carries.
    with pytest.raises(ValueError) as caught:  # noqa: PT011
        command_decision("git status")
    assert f"while reading {policy}" in caught.value.__notes__, caught.value


@pytest.mark.parametrize(
    ("broken", "note"),
    [
        ('[git.deny]\npush = { with_arg = ["-f"] }', "in [git.deny] push"),
        ("[git]\ndeny = 1", "in [git]"),
        ('unknown = "allow"', "in unknown"),
        ('unsupported = "allow"', "in unsupported"),
    ],
)
def test_policy_error_names_where_it_lies(policy: Path, broken: str, note: str) -> None:
    policy.write_text(broken)
    with pytest.raises(msgspec.ValidationError) as caught:
        command_decision("git status")
    assert note in caught.value.__notes__, caught.value


# The guard runs git in its own environment, so it does not read the aliases selected
# by a GIT_DIR or GIT_CONFIG_GLOBAL the line sets: the subcommand is unsupported.
@pytest.mark.parametrize(
    ("command", "variable"),
    [
        ("GIT_DIR=repo/.git git x", "GIT_DIR"),
        ("export GIT_DIR=repo/.git; git x", "GIT_DIR"),
        ("GIT_CONFIG_GLOBAL=x.cfg git x", "GIT_CONFIG_GLOBAL"),
        ("env GIT_CONFIG_GLOBAL=x.cfg git x", "GIT_CONFIG_GLOBAL"),
    ],
)
def test_aliases_a_variable_selects_are_not_read(command: str, variable: str) -> None:
    found, reason = command_judgment(command)
    assert found == "ask" and variable in reason, (found, reason)
