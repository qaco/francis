# The Emacs lock guard's decisions, through its core, and through the Claude Code hook
# for what only the hook does.
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

import pytest

from francis import emacs_lock_guard
from francis import git as francis_git
from judging import git, lock_decision, lock_edit_decision, lock_judgment
from runner import decision

HOOK = "emacs-lock-guard"


@pytest.fixture(scope="module")
def files(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("files")
    for name in ("saved.txt", "unsaved.txt", "unsaved.ipynb", "plain.txt"):
        (directory / name).touch()
    # Emacs marks a file with unsaved changes by a dangling symlink .#<name>.
    for name in ("unsaved.txt", "unsaved.ipynb"):
        (directory / f".#{name}").symlink_to("user@host.1:1")
    # A regular file named like a lock: only a symlink is one.
    (directory / ".#plain.txt").touch()
    (directory / "sub").mkdir()
    (directory / "sub" / "inner.txt").touch()
    (directory / "sub" / ".#inner.txt").symlink_to("user@host.1:1")
    # Emacs locks a linked file next to its target, not next to the link.
    (directory / "link.txt").symlink_to("unsaved.txt")
    return directory


# The hook runs before every edit, so it must not load the command line reader or the
# policy, which only judging a Bash command needs.
def test_hook_loads_no_command_reader() -> None:
    check = (
        "import sys, francis.claude.emacs_lock_guard; "
        "print(sorted(m for m in sys.modules if m.startswith("
        "('francis.command_line', 'francis.command_policy'))))"
    )
    loaded = subprocess.run(
        [sys.executable, "-c", check], capture_output=True, text=True, check=True
    ).stdout
    assert loaded == "[]\n", loaded


@pytest.mark.parametrize(
    ("expected", "name"),
    [
        ("deny", "unsaved.txt"),
        ("deny", "link.txt"),
        ("silent", "saved.txt"),
        ("silent", "new.txt"),
        ("silent", "plain.txt"),
    ],
)
def test_edit_of_a_locked_file_is_refused(
    files: Path, expected: str, name: str
) -> None:
    assert lock_edit_decision(files / name) == expected, name


@pytest.mark.parametrize(
    ("tool_name", "path_key", "name", "edit"),
    [
        ("Edit", "file_path", "unsaved.txt", {"old_string": "a", "new_string": "x"}),
        ("Write", "file_path", "unsaved.txt", {"content": "x"}),
        ("NotebookEdit", "notebook_path", "unsaved.ipynb", {"new_source": "x"}),
    ],
)
def test_hook_refuses_a_locked_file_in_each_editing_tool(
    files: Path, tool_name: str, path_key: str, name: str, edit: dict[str, str]
) -> None:
    tool_input = {path_key: str(files / name), **edit}
    assert decision(HOOK, tool_name, tool_input) == "deny", tool_input


def test_unlocked_file_passes(files: Path) -> None:
    tool_input = {"file_path": str(files / "saved.txt"), "content": "x"}
    assert decision(HOOK, "Write", tool_input) == "silent", tool_input


# Its input names a locked file, as a known tool's would.
def test_unknown_tool_passes(files: Path) -> None:
    tool_input = {"file_path": "unsaved.txt", "content": "x"}
    assert decision(HOOK, "NewTool", tool_input, cwd=files) == "silent", tool_input


@pytest.mark.parametrize(
    "command",
    [
        "rm unsaved.txt",
        "mv unsaved.txt moved.txt",
        # A target directory an option names receives the operands.
        "cp -t sub inner.txt",
        "clang-format -i *.txt",
        "echo x >unsaved.txt",
        "{ ls; } > unsaved.txt",
        "touch ./unsaved.txt && ls",
        "sed -i '' s/a/b/ 'unsaved.txt'",
        "cd sub && rm inner.txt",
        "pushd sub; cd . && rm inner.txt",
        # new does not exist yet when the guard judges the line.
        "mkdir -p new && cd new && rm ../unsaved.txt",
        "mv unsaved.txt{,.bak}",
        "rm {unsaved,saved}.txt",
        "rm [^a]nsaved.txt",
        # A file system that ignores case, as macOS's default, runs rm for RM.
        "RM unsaved.txt",
        'f="saved.txt unsaved.txt"; rm $f',
        # xargs adds words it reads from its input, which may name any file.
        "ls | xargs rm",
        "ls | xargs -n 1 rm",
        # A lone quote in a comment pairs with nothing.
        '# it\'s stale\nrm "unsaved.txt"',
    ],
)
def test_bash_on_locked_file_is_refused(files: Path, command: str) -> None:
    assert lock_decision(command, cwd=files) == "deny", command


def test_reason_names_the_lock(files: Path) -> None:
    found, reason = lock_judgment("rm unsaved.txt", cwd=files)
    lock = files / ".#unsaved.txt"
    asks = "Ask the user to save it in Emacs (C-x C-s)" in reason
    assert found == "deny" and str(lock) in reason and asks, reason


# An empty policy lets a doubt pass, but a locked file the line names is refused.
@pytest.mark.parametrize(
    ("policy_text", "command", "expected"),
    [
        ("", "echo it's", "silent"),
        ("", "rm unsaved.txt; echo it's", "deny"),
    ],
)
def test_command_it_cannot_judge(
    files: Path, policy: Path, policy_text: str, command: str, expected: str
) -> None:
    policy.write_text(policy_text)
    found = lock_decision(command, cwd=files)
    assert found == expected, found


# The reason of a doubt names what the guard cannot tell, why it looks, and that the
# user's policy decides.
def test_reason_of_a_doubt(tmp_path: Path, policy: Path) -> None:
    policy.write_text('unknown = "ask"')
    found, reason = lock_judgment('cp a "$X"', cwd=tmp_path)
    expected = (
        "The guard cannot tell what `cp a <unknown>` writes. As the command may "
        "write a file that has an unsaved Emacs buffer, the user's policy asks"
    )
    assert found == "ask" and expected in reason, reason


# `bash -c "$X"` raises an unknown doubt, `ls <> f` an unsupported one; the most
# severe decision wins. tmp_path holds no lock, so that no lock decides instead.
@pytest.mark.parametrize(
    ("policy_text", "command", "expected"),
    [
        ('unknown = "deny"', 'bash -c "$X"', "deny"),
        ('unsupported = "deny"', 'bash -c "$X"', "silent"),
        ('unknown = "ask"\nunsupported = "deny"', 'bash -c "$X" && ls <> f', "deny"),
        ('unknown = "deny"\nunsupported = "ask"', 'bash -c "$X" && ls <> f', "deny"),
    ],
)
def test_each_key_decides_on_its_own(
    tmp_path: Path, policy: Path, policy_text: str, command: str, expected: str
) -> None:
    policy.write_text(policy_text)
    found = lock_decision(command, cwd=tmp_path)
    assert found == expected, found


# A program the table of programs does not describe may write any file under the
# directories it runs from: near a lock, the key unknown decides.
@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("make fmt", "ask"),
        ("python fmt.py", "ask"),
        ("ruff format", "ask"),
        ("cd sub && ./fmt.sh", "ask"),
        # make runs from the directory -C names, which holds no lock.
        ("mkdir -p new && make -C new fmt", "silent"),
        # rg --pre runs the command it names on each file.
        ("rg --pre ./fmt.sh x", "ask"),
        ("xargs rg --pre ./fmt.sh x", "ask"),
        # A git command that runs the repository's hooks, which may run a
        # formatter on its whole working tree, wherever the command runs from.
        ("mkdir -p new && cd new && git commit -m x", "ask"),
        ("git add notes.txt", "silent"),
        ("mkdir -p build", "silent"),
        ("ls -R", "silent"),
        ("eval ls", "silent"),
        ("sh -c ls", "silent"),
        # ssh runs its operands, and has effects of its own.
        ("ssh host ls", "ask"),
        # time writes nothing itself, nohup writes nohup.out.
        ("time timeout 5 ls", "silent"),
        ("nohup ls", "ask"),
        # sort writes only with -o, and `o` in -to is the value of -t.
        ("sort -to sub/f.py", "silent"),
    ],
)
def test_program_whose_writes_are_not_described(
    tmp_path: Path, policy: Path, command: str, expected: str
) -> None:
    policy.write_text('unknown = "ask"')
    git(tmp_path, "init", "-q")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "f.py").touch()
    (tmp_path / "sub" / ".#f.py").symlink_to("user@host.1:1")
    assert lock_decision(command, cwd=tmp_path) == expected, command


def test_program_whose_writes_are_not_described_without_lock(
    tmp_path: Path, policy: Path
) -> None:
    policy.write_text('unknown = "deny"')
    git(tmp_path, "init", "-q")
    assert lock_decision("make", cwd=tmp_path) == "silent", "make"


# A doubt the policy leaves to the agent's harness is not looked into: the
# guard runs no git to look for an unsaved buffer it would not act on.
def test_doubt_the_policy_leaves_silent_runs_no_git(
    tmp_path: Path, policy: Path, git_calls: Path
) -> None:
    policy.write_text("")
    git(tmp_path, "init", "-q")
    (tmp_path / "f.py").touch()
    (tmp_path / ".#f.py").symlink_to("user@host.1:1")
    git_calls.unlink()
    assert lock_decision("make", cwd=tmp_path) == "silent", "make"
    assert not git_calls.exists(), git_calls.read_text()


def test_command_it_judges_reads_no_policy(files: Path, tmp_path: Path) -> None:
    judgment = emacs_lock_guard.judge(tmp_path / "missing.toml", "ls", files)
    assert judgment is None, judgment


@pytest.mark.parametrize(
    "command",
    [
        'bash -c "rm unsaved.txt"',
        'echo "$(rm unsaved.txt)"',
        "eval 'rm -rf sub'",
        "bash -c 'rm -rf sub'",
        "cd sub && bash -c 'rm inner.txt'",
        "env -C sub bash -c 'rm inner.txt'",
        "env -Csub rm inner.txt",
        "bash -c 'cd sub && rm inner.txt'",
    ],
)
def test_nested_command_on_locked_file_is_refused(files: Path, command: str) -> None:
    assert lock_decision(command, cwd=files) == "deny", command


@pytest.mark.parametrize(
    "command",
    [
        "git checkout -- sub",
        "git restore sub",
        "git clean -fd sub",
        "rm -rf sub",
        "rm -R sub",
        "cd sub && git restore .",
        "rm -rf su*",
        "rm -rf */",
        "git -C sub restore .",
        "find sub -delete",
        # bfs's name for -delete.
        "find sub -rm",
        "rsync -a elsewhere/ sub/",
    ],
)
def test_destructive_command_on_directory_with_lock_is_refused(
    files: Path, command: str
) -> None:
    assert lock_decision(command, cwd=files) == "deny", command


# The system resolves the `..` of a directory option from where a link before it
# leads, as it does a cd's.
def test_directory_option_through_a_link(tmp_path: Path) -> None:
    (tmp_path / "real" / "proj").mkdir(parents=True)
    lib = tmp_path / "real" / "lib"
    lib.mkdir()
    (lib / "notes.txt").touch()
    (lib / ".#notes.txt").symlink_to("user@host.1:1")
    (tmp_path / "sym").mkdir()
    (tmp_path / "sym" / "link").symlink_to("../real/proj")
    command = "env -C ../lib rm -f notes.txt"
    assert lock_decision(command, cwd=tmp_path / "sym" / "link") == "deny", command


def test_destructive_command_after_cd_is_refused(files: Path) -> None:
    elsewhere = files / "elsewhere"
    elsewhere.mkdir(exist_ok=True)
    command = "cd ../sub && git restore ."
    assert lock_decision(command, cwd=elsewhere) == "deny", command


GIT_ALIASES = {
    "co": "checkout",
    "up": "pull --rebase",
    "sync": "up",
    "save": "!git stash push",
    "lg": "log --oneline",
    "loop": "loop2",
    "loop2": "loop",
}


# Locks are found though .gitignore ignores them, but not under build/: git does not
# walk an ignored directory, and no buffer is edited in a build.
@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("repo")
    git(Path(), "init", "-q", str(directory))
    (directory / ".gitignore").write_text(".#*\nbuild/\n")
    for name in ("sub", "build"):
        (directory / name).mkdir()
        (directory / name / "a.txt").touch()
        (directory / name / ".#a.txt").symlink_to("user@host.1:1")
    (directory / "docs").mkdir()
    (directory / "docs" / "b.txt").touch()
    for name, expansion in GIT_ALIASES.items():
        git(directory, "config", f"alias.{name}", expansion)
    return directory


@pytest.mark.parametrize(
    ("expected", "command"),
    [
        ("deny", "git restore sub"),
        ("deny", "git checkout -- ."),
        ("silent", "rm -r build"),
    ],
)
def test_destructive_command_in_working_tree(
    repo: Path, expected: str, command: str
) -> None:
    assert lock_decision(command, cwd=repo) == expected, command


# Run from docs, which holds no lock: a git command that rewrites the whole tree is
# refused; one that names paths is refused only when a path it names holds a lock.
@pytest.mark.parametrize(
    ("expected", "command"),
    [
        ("deny", "git apply fix.patch"),
        ("deny", "git bisect start"),
        ("deny", "git -C .. restore sub"),
        ("deny", "git -C ../sub rm a.txt"),
        ("deny", "git -C ../sub clean -fd"),
        # git's help.autocorrect may run a misspelled subcommand as the one it
        # resembles.
        ("deny", "git chekout main"),
        ("silent", "git checkout -b feature"),
        ("silent", "git switch -c feature"),
        ("silent", "git reset --soft HEAD~1"),
        ("silent", "git reset"),
        ("silent", "git apply --cached fix.patch"),
        ("silent", "sudo git apply --cached fix.patch"),
        ("deny", "git reset --hard"),
        ("deny", "git checkout main"),
        ("deny", "git switch feature"),
        ("deny", "git stash pop"),
        ("deny", "git pull --rebase origin main"),
        ("deny", "git merge feature"),
        ("deny", "git rebase main"),
        ("deny", "git -c core.pager=cat reset --hard"),
        ("deny", "cd .. && git checkout main"),
        # new does not exist yet when the guard judges the line.
        ("ask", "mkdir new && git -C new reset --hard"),
        ("silent", "git checkout main -- b.txt"),
        ("silent", "git grep reset"),
        ("silent", "git log --grep checkout"),
        ("silent", "git status"),
        ("silent", "git --version"),
        ("silent", "git stash list"),
        ("silent", "git stash show -p"),
        ("deny", "git stash -m list"),
        ("deny", "git checkout -f"),
        ("deny", "git switch --orphan x"),
        ("deny", "git submodule update --init"),
        ("deny", "git sparse-checkout set sub"),
        # gh, as git, may rewrite the tree, unless the table lists the group, as
        # auth, or the subcommand of a group, as `pr view`, as writing only what
        # it names.
        ("deny", "gh extension exec x"),
        ("deny", "gh pr checkout 3"),
        ("silent", "gh pr view 3"),
        ("silent", "gh auth status"),
        # A pathspec's wildcard matches across directories, and `:/` names the
        # top of the tree.
        ("deny", "git -C .. restore '*.txt'"),
        ("deny", "git rm -r ':/sub'"),
        # A subcommand the table does not describe may rewrite the tree; one it
        # lists as naming what it writes does not.
        ("deny", "git read-tree -mu HEAD"),
        ("silent", "git branch -D x"),
        # The pre-push hook, as pre-commit, may write any file of the tree.
        ("ask", "git push"),
    ],
)
def test_git_command_rewriting_the_working_tree(
    repo: Path, expected: str, command: str
) -> None:
    cwd = repo / "docs"
    assert lock_decision(command, cwd=cwd) == expected, command


@pytest.mark.parametrize("command", ["git checkout main", "rm -r docs sub"])
def test_working_tree_is_looked_up_once(
    repo: Path, git_calls: Path, command: str
) -> None:
    found = lock_decision(command, cwd=repo)
    assert found == "deny", found
    calls = git_calls.read_text().splitlines()
    lookups = [call for call in calls if call.startswith("rev-parse --show-toplevel")]
    assert len(lookups) == 1, lookups


def test_directory_outside_a_tree_runs_no_git(tmp_path: Path, git_calls: Path) -> None:
    (tmp_path / "out").mkdir()
    found = lock_decision("rm -r out", cwd=tmp_path)
    assert found == "silent", found
    assert not git_calls.exists(), git_calls.read_text()


# Alias names ignore case, as do the names of git's configuration variables; a chain
# the guard cannot follow to its end, as a cycle, may rewrite the whole tree.
@pytest.mark.parametrize(
    ("expected", "command"),
    [
        ("deny", "git co main"),
        ("deny", "git CO main"),
        ("deny", "git sync"),
        ("deny", "git -c alias.x=reset x --hard"),
        ("deny", "git save"),
        ("deny", "git loop"),
        ("silent", "git co main -- b.txt"),
        ("silent", "git lg"),
    ],
)
def test_git_alias_rewriting_the_working_tree(
    repo: Path, expected: str, command: str
) -> None:
    cwd = repo / "docs"
    assert lock_decision(command, cwd=cwd) == expected, command


# GIT_TRACE2_EVENT leaves git's configuration as it is: the line is judged as
# without it.
def test_trace_variables_do_not_reach_the_guard_git(repo: Path, tmp_path: Path) -> None:
    trace = tmp_path / "trace.json"
    for variables in ["GIT_TRACE2_EVENT=/dev/stdout", f"GIT_TRACE2_EVENT={trace}"]:
        command = f"{variables} git chekout main"
        assert lock_decision(command, cwd=repo) == "deny", command
    assert not trace.exists(), "the guard's git wrote the trace"


# The tests' policy asks about a line whose git configuration the guard cannot read.
def test_configuration_the_line_selects_is_not_read(repo: Path) -> None:
    command = "GIT_CONFIG_GLOBAL=/tmp/other git chekout main"
    found, reason = lock_judgment(command, cwd=repo)
    assert found == "ask" and "GIT_CONFIG_GLOBAL" in reason, (found, reason)


# A sourced script may set GIT_CONFIG_GLOBAL, so chekout may then be any alias.
def test_configuration_known_only_as_the_command_runs(repo: Path) -> None:
    command = "source script.sh; git chekout main"
    assert lock_decision(command, cwd=repo) == "ask", command


def test_alias_francis_does_not_handle(tmp_path: Path, policy: Path) -> None:
    git(Path(), "init", "-q", str(tmp_path))
    git(tmp_path, "config", "alias.zz", "!echo {1..3}")
    policy.write_text('unsupported = "deny"\n')
    assert lock_decision("git zz", cwd=tmp_path) == "deny", "git zz"


# git runs a shell alias from the top of the working tree, wherever it is invoked.
@pytest.mark.parametrize("directory", [".", "sub"])
def test_alias_naming_a_locked_file(tmp_path: Path, directory: str) -> None:
    git(Path(), "init", "-q", str(tmp_path))
    git(tmp_path, "config", "alias.zz", "!rm f.txt")
    (tmp_path / "sub").mkdir()
    (tmp_path / "f.txt").touch()
    (tmp_path / ".#f.txt").symlink_to("user@host.1:1")
    assert lock_decision("git zz", cwd=tmp_path / directory) == "deny", "git zz"


def test_alias_holding_text_known_only_as_it_runs(tmp_path: Path, policy: Path) -> None:
    git(Path(), "init", "-q", str(tmp_path))
    git(tmp_path, "config", "alias.zz", "!cat f | sh")
    policy.write_text('unknown = "deny"\n')
    assert lock_decision("git zz", cwd=tmp_path) == "deny", "git zz"


# The line changes the aliases before zz runs: zz may run any command, which may
# write outside the working tree.
def test_alias_the_line_changes(tmp_path: Path, policy: Path) -> None:
    repo = tmp_path / "repo"
    git(Path(), "init", "-q", str(repo))
    (tmp_path / "notes.txt").touch()
    (tmp_path / ".#notes.txt").symlink_to("user@host.1:1")
    policy.write_text('unknown = "deny"\n')
    command = "git config alias.zz '!rm ../notes.txt' && git zz"
    assert lock_decision(command, cwd=repo) == "deny", command


# rm runs from sub/other, which the guard does not follow past a second program that
# changes directory: the file rm names may be anywhere.
def test_second_program_changing_directory(tmp_path: Path, policy: Path) -> None:
    (tmp_path / "sub" / "other").mkdir(parents=True)
    (tmp_path / "sub" / "other" / "f.txt").touch()
    (tmp_path / "sub" / "other" / ".#f.txt").symlink_to("user@host.1:1")
    policy.write_text('unknown = "deny"\n')
    command = "env -C sub env -C other rm f.txt"
    assert lock_decision(command, cwd=tmp_path) == "deny", command


# chekout is an alias where the line starts, not in the tree the cd enters.
def test_alias_of_another_directory(repo: Path, tmp_path: Path) -> None:
    git(Path(), "init", "-q", str(tmp_path))
    git(tmp_path, "config", "alias.chekout", "status")
    command = f"cd {repo / 'docs'}; git chekout main"
    assert lock_decision(command, cwd=tmp_path) == "deny", command


def test_git_command_rewriting_the_working_tree_dash_c_names(
    repo: Path, tmp_path: Path
) -> None:
    command = f"git -C {repo / 'docs'} reset --hard"
    assert lock_decision(command, cwd=tmp_path) == "deny", command


# git lists neither the files of a nested repository nor those of a submodule, so a
# lock there would go unseen.
@pytest.mark.parametrize(
    ("nested", "cause"),
    [
        ("repository", "a repository of its own"),
        ("submodule", "submodules"),
        ("gitlink", "a repository of its own"),
    ],
)
def test_nested_tree_is_asked(tmp_path: Path, nested: str, cause: str) -> None:
    git(tmp_path, "init", "-q")
    if nested == "repository":
        git(tmp_path, "init", "-q", "vendor")
    else:
        # A submodule not checked out: mode 160000 records a commit in the index,
        # which `git add` of a repository also records without .gitmodules.
        (tmp_path / "vendor").mkdir()
        if nested == "submodule":
            submodule = '[submodule "v"]\n\tpath = vendor\n'
            (tmp_path / ".gitmodules").write_text(submodule)
        commit = f"160000,{'1' * 40},vendor"
        git(tmp_path, "update-index", "--add", "--cacheinfo", commit)
    found, reason = lock_judgment("rm -rf .", cwd=tmp_path)
    assert found == "ask" and cause in reason, reason


# A tree the guard cannot list, as one holding submodules or a nested repository,
# leaves the locks of the other trees, and of the rest of its own, to refuse on.
@pytest.mark.parametrize("command", ["rm -rf other/sub here/sub", "rm -rf here"])
def test_lock_beside_a_tree_not_listed(tmp_path: Path, command: str) -> None:
    other, here = tmp_path / "other", tmp_path / "here"
    for tree in (other, here):
        (tree / "sub").mkdir(parents=True)
        git(tree, "init", "-q")
    (other / ".gitmodules").write_text('[submodule "v"]\n\tpath = vendor\n')
    git(here, "init", "-q", "vendor")
    (here / "sub" / "a.txt").touch()
    (here / "sub" / ".#a.txt").symlink_to("user@host.1:1")
    assert lock_decision(command, cwd=tmp_path) == "deny", command


# An agent's `git add -A` may stage a lock, which git then no longer lists among
# the untracked files.
def test_staged_lock_is_found(tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.txt").touch()
    (tmp_path / "sub" / ".#a.txt").symlink_to("user@host.1:1")
    git(tmp_path, "add", "-A")
    command = "rm -rf sub"
    assert lock_decision(command, cwd=tmp_path) == "deny", command


# Given --git-dir without --work-tree, git takes the current directory as the tree.
def test_git_command_given_a_git_directory(repo: Path, files: Path) -> None:
    command = f"git --git-dir {repo / '.git'} reset --hard"
    assert lock_decision(command, cwd=files) == "deny", command


@pytest.mark.parametrize("command", ["ls sub", "cp -r sub copy", "rm -f sub/x"])
def test_other_command_on_directory_with_lock_passes(files: Path, command: str) -> None:
    assert lock_decision(command, cwd=files) == "silent", command


def test_bash_on_locked_file_by_absolute_path_is_refused(files: Path) -> None:
    command = f"rm {files / 'unsaved.txt'}"
    assert lock_decision(command, cwd=Path("/")) == "deny", command


@pytest.mark.parametrize(
    "command",
    [
        "ls",
        "rm saved.txt",
        "rm *.md",
        "echo unsaved",
        # inner.txt is locked only in sub.
        "rm inner.txt",
        "cat ./unsaved.txt && ls",
        "grep -n x unsaved.txt | sort",
        "head unsaved.txt > /dev/null",
        # git apply --cached writes only the index; sort writes a file only with -o,
        # even beside a word known only as it runs.
        "git apply --cached unsaved.txt",
        'sort "$X" unsaved.txt',
        "ls | xargs grep x",
        "ls | xargs -n 1 cat",
        # xargs given no command runs echo.
        "ls | xargs",
        "ls | xargs -I{}",
        # A word too long for a file name.
        f"echo '{'x' * 300}'",
    ],
)
def test_bash_writing_no_locked_file_passes(files: Path, command: str) -> None:
    assert lock_decision(command, cwd=files) == "silent", command


# A file copied into a directory under a name known only as the command runs
# may overwrite any file of that directory.
def test_copy_under_an_unknown_name(tmp_path: Path) -> None:
    (tmp_path / "dst").mkdir()
    (tmp_path / "dst" / "a.txt").touch()
    (tmp_path / "dst" / ".#a.txt").symlink_to("user@host.1:1")
    command = 'for f in x; do cp "$f" dst/; done'
    assert lock_decision(command, cwd=tmp_path) == "deny", command


# A path known only as the command runs may lie in any directory, deeper than a
# glob of the word would look.
@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("find . -name '*.txt' | xargs rm", "ask"),
        ('echo x > "$(git rev-parse --show-toplevel)/notes.txt"', "ask"),
        ('cd "$DIR" && rm -rf build', "ask"),
        ('cd "$DIR" && echo x > notes.txt', "ask"),
        ('cd "$DIR" && ls', "silent"),
    ],
)
def test_written_path_known_only_as_it_runs(
    tmp_path: Path, policy: Path, command: str, expected: str
) -> None:
    policy.write_text('unknown = "ask"')
    assert lock_decision(command, cwd=tmp_path) == expected, command


# With -I, xargs adds no word past the command it runs, and puts the words it reads
# in place of the string -I names, the rest of the word kept; GNU's -i, which
# names that string or not, is not read.
@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("ls | xargs -I{} cp {} ../dst/", "deny"),
        ("ls | xargs -I{} touch ../dst/{}", "deny"),
        ("ls | xargs -i cp {} ../dst/{}", "ask"),
        ("ls | xargs --replace=@ cp @ ../dst/@", "ask"),
        # This -i is grep's.
        ("ls | xargs grep -i x", "silent"),
    ],
)
def test_xargs_replacing_a_string(
    tmp_path: Path, policy: Path, command: str, expected: str
) -> None:
    policy.write_text('unsupported = "ask"')
    for name in ("dst", "proj"):
        (tmp_path / name).mkdir()
    (tmp_path / "dst" / "a.txt").touch()
    (tmp_path / "dst" / ".#a.txt").symlink_to("user@host.1:1")
    found = lock_decision(command, cwd=tmp_path / "proj")
    assert found == expected, command


# The system resolves `..` from where link leads, real/x, not from link's place.
def test_parent_of_a_link(tmp_path: Path) -> None:
    (tmp_path / "real" / "x").mkdir(parents=True)
    (tmp_path / "real" / "a.txt").touch()
    (tmp_path / "real" / ".#a.txt").symlink_to("user@host.1:1")
    (tmp_path / "link").symlink_to(tmp_path / "real" / "x")
    command = "rm link/../a.txt"
    assert lock_decision(command, cwd=tmp_path) == "deny", command


# "$X" may name any working tree.
def test_tree_rewritten_from_a_directory_known_only_as_it_runs(
    tmp_path: Path, policy: Path
) -> None:
    policy.write_text('unknown = "ask"')
    command = 'env -C "$X" git reset --hard'
    assert lock_decision(command, cwd=tmp_path) == "ask", command
    command = 'env -C "$X" rm ../a.txt'
    assert lock_decision(command, cwd=tmp_path) == "ask", command


# "$d" may name dst, which holds a lock.
def test_command_given_an_unknown_directory(tmp_path: Path) -> None:
    (tmp_path / "dst").mkdir()
    (tmp_path / "dst" / "a.txt").touch()
    (tmp_path / "dst" / ".#a.txt").symlink_to("user@host.1:1")
    command = 'for d in x; do git -C "$d" rm *.txt; done'
    assert lock_decision(command, cwd=tmp_path) == "deny", command


# The unset word may name .config, which a written * would not match.
def test_unknown_word_names_hidden_files(tmp_path: Path) -> None:
    (tmp_path / ".config").mkdir()
    (tmp_path / ".config" / "a.txt").touch()
    (tmp_path / ".config" / ".#a.txt").symlink_to("user@host.1:1")
    command = 'rm -rf "$FRANCIS_TESTS_UNSET"'
    assert lock_decision(command, cwd=tmp_path) == "deny", command


# The unknown directory may be any working tree: the tests' policy asks about it, but
# from repo, which holds locks, the guard refuses it.
def test_tree_rewritten_in_an_unknown_directory(repo: Path, tmp_path: Path) -> None:
    git(tmp_path, "init", "-q")
    command = 'git -C "$FRANCIS_TESTS_UNSET" rebase main'
    assert lock_decision(command, cwd=tmp_path) == "ask", command
    assert lock_decision(command, cwd=repo) == "deny", command


# The bound counts the entries of all directories together: 4 here, past a bound of 3,
# though each directory holds 2.
@pytest.mark.parametrize("command", ["rm -rf a b", "cd a && make; cd ../b && make"])
def test_directories_too_large_to_look_through(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, policy: Path, command: str
) -> None:
    policy.write_text('unknown = "ask"')
    for directory in ("a", "b"):
        (tmp_path / directory).mkdir()
        for number in range(2):
            (tmp_path / directory / f"f{number}.txt").touch()
    monkeypatch.setattr(emacs_lock_guard, "_MOST_LOOKED_AT", 3)
    found, reason = lock_judgment(command, cwd=tmp_path)
    assert found == "ask" and "more than 3 entries" in reason, reason


# A working tree git lists whole does not clear the doubt about one it cannot: here
# a, which holds submodules, before b.
def test_doubt_about_one_working_tree_of_several(tmp_path: Path, policy: Path) -> None:
    policy.write_text('unknown = "ask"')
    for directory in ("a", "b"):
        git(tmp_path, "init", "-q", directory)
    (tmp_path / "a" / ".gitmodules").touch()
    found, reason = lock_judgment("rm -rf a b", cwd=tmp_path)
    assert found == "ask" and "holds submodules" in reason, reason


# The bound counts the entries git lists too: once a's 2 entries pass a bound of 1,
# the working tree b is not listed.
def test_working_trees_too_large_to_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, policy: Path
) -> None:
    policy.write_text('unknown = "ask"')
    for directory in ("a", "b"):
        git(tmp_path, "init", "-q", directory)
        for number in range(2):
            (tmp_path / directory / f"f{number}.txt").touch()
    monkeypatch.setattr(emacs_lock_guard, "_MOST_LOOKED_AT", 1)
    found, reason = lock_judgment("rm -rf a b", cwd=tmp_path)
    assert found == "ask" and "more than 1 entries" in reason, reason


# A directory whose .git git cannot read, as one naming a removed repository,
# is not looked through: the guard decides as the policy says, here "ask", and
# says what git says.
def test_git_directory_git_cannot_read(tmp_path: Path, policy: Path) -> None:
    policy.write_text('unknown = "ask"')
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / ".git").write_text("gitdir: /nonexistent\n")
    found, reason = lock_judgment("rm -rf sub", cwd=tmp_path)
    assert found == "ask" and "git cannot find its working tree" in reason, reason


# tree_of is replaced so that tmp_path counts as a working tree, whose files git
# then fails to list.
def test_git_that_fails_to_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "sub").mkdir()

    def given_tree(*_: object) -> Path:
        return tmp_path

    def failing(args: list[str], **_: object) -> NoReturn:
        raise subprocess.CalledProcessError(128, args, stderr=b"fatal: broken\n")

    monkeypatch.setattr(francis_git, "tree_of", given_tree)
    monkeypatch.setattr(subprocess, "run", failing)
    found, reason = lock_judgment("rm -rf sub", cwd=tmp_path)
    assert found == "ask" and "fatal: broken" in reason, reason
