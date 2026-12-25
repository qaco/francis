# The Bash write check on commands simulated in a git repository: through its core,
# and through the Claude Code hook for what only the hook does.
import os
import re
import shutil
import stat
import subprocess
import uuid
from collections.abc import Callable
from pathlib import Path

import pytest

from francis import bash_write_check, run_caches
from judging import EM, configuration, git
from runner import added_context, run

HOOK = "bash-write-check"


def _make_repo(directory: Path) -> Path:
    directory.mkdir(exist_ok=True)
    git(directory, "init", "-q")
    (directory / "a.md").write_text("first\n")
    git(directory, "add", "a.md")
    return directory


# The tests read no global git configuration, so a commit needs an identity of its own.
_IDENTITY = ["-c", "user.name=test", "-c", "user.email=test@example.com"]


def commit(repo: Path) -> None:
    git(repo, *_IDENTITY, "commit", "-q", "--allow-empty", "-m", "commit")


# In a directory of its own, so that what a test puts in tmp_path stays outside it.
@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return _make_repo(tmp_path / "repo")


# What the check reports on a command run from cwd that makes change, or None.
# The default command, unknown to francis, may write any file. The caches are
# cleared before each phase, as the hook runs each in a process of its own.
def report(
    cwd: Path,
    change: Callable[[], object],
    command: str = "./build",
    rules: Path | None = None,
) -> str | None:
    rules = rules or Path(configuration("RULES"))
    state = bash_write_check.call_state(f"test-{uuid.uuid4()}")
    run_caches.clear()
    bash_write_check.record_trees(state, command, cwd)
    change()
    run_caches.clear()
    return bash_write_check.judge_trees(rules, state)


# What report gives, through the hook; outcome is the event that ends the command.
def _hook_report(
    cwd: Path,
    change: Callable[[], object],
    command: str = "./build",
    outcome: str = "PostToolUse",
) -> str | None:
    # All tests share one state directory, so each call needs a tool_use_id of its own.
    event = {
        "tool_use_id": f"test-{uuid.uuid4()}",
        "tool_name": "Bash",
        "cwd": str(cwd),
        "tool_input": {"command": command},
    }
    before = run(HOOK, event | {"hook_event_name": "PreToolUse"})
    assert added_context(HOOK, "PreToolUse", before) is None, before
    change()
    after = run(HOOK, event | {"hook_event_name": outcome})
    return added_context(HOOK, outcome, after)


def append(directory: Path, text: str) -> None:
    with (directory / "a.md").open("a") as file:
        file.write(text)


def _append_dash(directory: Path) -> None:
    append(directory, f"one {EM} two\n")


def _write_assert(directory: Path) -> None:
    (directory / "n.py").write_text("assert x\n")


def _write_binary(directory: Path) -> None:
    (directory / "b.bin").write_bytes(b"\xff\n\x00\n")


def delete(directory: Path) -> None:
    (directory / "a.md").unlink()


# A working tree whose .git git cannot read, as one naming a removed
# repository, fails the check, which says what git says, rather than leave the
# tree unchecked.
def test_git_directory_git_cannot_read(repo: Path) -> None:
    shutil.rmtree(repo / ".git")
    (repo / ".git").write_text("gitdir: /nonexistent\n")
    with pytest.raises(subprocess.CalledProcessError) as caught:
        report(repo, lambda: _write_assert(repo))
    git_says = caught.value.stderr.decode().strip()
    assert git_says in caught.value.__notes__, caught.value.__notes__


# A link is judged by the path it leads to, the text git stores for it.
def test_link_is_judged_by_its_target(repo: Path) -> None:
    reason = report(repo, lambda: (repo / "l.md").symlink_to(f"one {EM} two"))
    assert reason and "l.md" in reason and "em-dash" in reason, reason


def test_added_dash_is_reported(repo: Path) -> None:
    reason = report(repo, lambda: _append_dash(repo))
    assert reason and "a.md" in reason and "em-dash" in reason, reason


# Only the run tells where the command writes, which may be outside every tree the
# check judges: the report names the write.
def test_write_located_only_as_the_command_runs(repo: Path) -> None:
    reason = report(repo, lambda: None, 'printf x >> "$(cat place)/a.md"')
    assert reason and "cannot tell where" in reason, reason
    assert "<unknown>/a.md" in reason, reason


def test_command_francis_does_not_handle_is_checked(repo: Path) -> None:
    reason = report(repo, lambda: _append_dash(repo), "ls <> f")
    assert reason and "a.md" in reason, reason


# A command that fails may have written before failing.
@pytest.mark.parametrize("outcome", ["PostToolUse", "PostToolUseFailure"])
def test_hook_reports_after_each_outcome(repo: Path, outcome: str) -> None:
    reason = _hook_report(repo, lambda: _write_assert(repo), outcome=outcome)
    assert reason and "n.py" in reason and "assert" in reason, reason


# The hook says nothing after a command that writes no breach.
def test_hook_says_nothing_without_breach(repo: Path) -> None:
    reason = _hook_report(repo, lambda: append(repo, "fine\n"))
    assert reason is None, reason


# A binary file among the changed files does not keep the others from being judged.
def test_several_files_are_judged(repo: Path) -> None:
    def change() -> None:
        _write_binary(repo)
        _append_dash(repo)
        _write_assert(repo)

    reason = report(repo, change)
    assert reason and "a.md" in reason and "n.py" in reason, reason


# Files with the same content share one blob; each is still reported.
def test_files_with_the_same_content_are_each_judged(repo: Path) -> None:
    def change() -> None:
        _append_dash(repo)
        (repo / "b.md").write_text((repo / "a.md").read_text())

    reason = report(repo, change)
    assert reason and "a.md" in reason and "b.md" in reason, reason


# Git lists a new directory as a whole, not file by file; a user's setting that
# hides untracked files must not hide them from the hook.
def test_file_in_new_directory_is_judged(repo: Path) -> None:
    git(repo, "config", "status.showUntrackedFiles", "no")

    def change() -> None:
        (repo / "new" / "sub").mkdir(parents=True)
        _write_assert(repo / "new" / "sub")

    reason = report(repo, change)
    assert reason and "new/sub/n.py" in reason, reason


# A dash the committed file already had is not the command's; a dash it adds is.
@pytest.mark.parametrize(
    ("added", "reported"), [("plain\n", False), (f"new {EM} dash\n", True)]
)
def test_committed_file_changed_by_the_command(
    repo: Path, added: str, reported: bool
) -> None:
    (repo / "a.md").write_text(f"first\nold {EM} dash\n")
    git(repo, "add", "a.md")
    commit(repo)
    reason = report(repo, lambda: append(repo, added))
    assert (reason is not None) == reported, reason
    assert reason is None or ("`new" in reason and "`old" not in reason), reason


# A staged deletion leaves the path in HEAD only, in neither the index nor the tree.
def test_deletion_staged_by_the_user(repo: Path) -> None:
    commit(repo)
    git(repo, "rm", "-q", "a.md")
    reason = report(repo, lambda: _write_assert(repo))
    assert reason and "n.py" in reason, reason


# A rebase stopped on a conflict leaves upstream's text in a file differing from HEAD.
def test_command_moving_head_is_not_judged(repo: Path) -> None:
    commit(repo)
    git(repo, "checkout", "-q", "-b", "upstream")
    (repo / "a.md").write_text(f"upstream {EM} here\n")
    git(repo, "add", "a.md")
    commit(repo)
    git(repo, "checkout", "-q", "-")
    (repo / "a.md").write_text("mine\n")
    git(repo, "add", "a.md")
    commit(repo)

    def rebase() -> None:
        command = ["git", *_IDENTITY, "rebase", "upstream"]
        result = subprocess.run(command, cwd=repo, capture_output=True, check=False)
        assert result.returncode != 0, "the rebase did not stop on a conflict"

    reason = report(repo, rebase)
    assert reason and "it moved HEAD" in reason, reason
    assert EM not in reason, reason


def test_dash_before_the_command_is_not_reported(repo: Path) -> None:
    (repo / "a.md").write_text(f"first\nmine {EM} here\n")
    reason = report(repo, lambda: append(repo, "clean\n"))
    assert reason is None, reason


# A file whose modification time no longer matches its index entry makes git status
# rewrite the index, unless given --no-optional-locks.
def test_index_is_untouched(repo: Path) -> None:
    os.utime(repo / "a.md", (0, 0))
    index = repo / ".git" / "index"
    before = index.read_bytes()
    report(repo, lambda: None)
    assert index.read_bytes() == before, "the check rewrote the index"


@pytest.mark.parametrize("change", [delete, _write_binary], ids=["delete", "binary"])
def test_file_without_text_is_not_judged(
    repo: Path, change: Callable[[Path], object]
) -> None:
    reason = report(repo, lambda: change(repo))
    assert reason is None, reason


def test_file_that_was_not_utf8(repo: Path) -> None:
    (repo / "a.md").write_bytes(b"caf\xe9\n")
    reason = report(repo, lambda: (repo / "a.md").write_text(f"cafe {EM} bar\n"))
    assert reason and "a.md" in reason and "em-dash" in reason, reason


# git reads a path starting with ":" as pathspec magic unless told to take it as is.
def test_path_starting_with_a_colon(repo: Path) -> None:
    def change() -> None:
        (repo / ":new").mkdir()
        (repo / ":new" / "n.py").write_text("assert x\n")

    reason = report(repo, change)
    assert reason and ":new/n.py" in reason and "assert" in reason, reason


@pytest.mark.parametrize(
    "command",
    [
        "cd {repo} && printf x >> n.py",
        "printf x > {repo}/n.py",
        "cd {repo}/ && ./build",
    ],
)
def test_repository_a_command_names(repo: Path, tmp_path: Path, command: str) -> None:
    elsewhere = tmp_path.parent
    reason = report(elsewhere, lambda: _write_assert(repo), command.format(repo=repo))
    assert reason and "n.py" in reason, reason


@pytest.mark.parametrize(
    "command",
    [
        "bash -c 'cd {repo} && ./build'",
        'echo "$(cd {repo} && ./build)"',
        "eval 'cd {repo} && ./build'",
    ],
)
def test_repository_a_nested_command_enters(
    repo: Path, tmp_path: Path, command: str
) -> None:
    elsewhere = tmp_path.parent
    reason = report(elsewhere, lambda: _write_assert(repo), command.format(repo=repo))
    assert reason and "n.py" in reason, reason


def test_repository_a_glob_names(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path / "repo")
    reason = report(tmp_path, lambda: _append_dash(repo), "sed -i '' s/x/y/ */a.md")
    assert reason and "a.md" in reason, reason


# Single quotes keep the variable unexpanded, and 300 characters is too long for a name.
def test_words_naming_no_directory(repo: Path) -> None:
    command = f"./build missing/dir/file '${{TMPDIR:-/tmp}}'/x '{'x' * 300}'"
    reason = report(repo, lambda: _write_assert(repo), command)
    assert reason and "n.py" in reason, reason


def test_untracked_file_that_cannot_be_read(repo: Path) -> None:
    (repo / "private.txt").write_text("secret\n")
    (repo / "private.txt").chmod(0)
    reason = report(repo, lambda: _write_assert(repo))
    assert reason and "n.py" in reason, reason


def test_files_beside_a_cloned_repository_are_judged(
    repo: Path, tmp_path: Path
) -> None:
    source = _make_repo(tmp_path / "source")
    commit(source)

    def change() -> None:
        git(repo, "clone", "-q", str(source), "nested")
        _write_assert(repo)

    reason = report(repo, change)
    assert reason and "n.py" in reason, reason


def test_file_replacing_a_nested_repository(repo: Path) -> None:
    nested = _make_repo(repo / "nested")
    commit(nested)

    def change() -> None:
        shutil.rmtree(nested)
        nested.write_text(f"one {EM} two\n")

    reason = report(repo, change)
    assert reason and "nested" in reason and "em-dash" in reason, reason


# A file past the bound, as a dataset, is neither copied nor read.
def test_large_file_is_not_judged(repo: Path) -> None:
    large = repo / "large.md"
    large.write_text("x\n" * (1 << 20))

    def change() -> None:
        with large.open("a") as file:
            file.write(f"one {EM} two\n")

    reason = report(repo, change)
    assert reason and "did not judge" in reason and "large.md" in reason, reason
    assert "em-dash" not in reason, reason
    # Left as it was, it is not reported.
    reason = report(repo, lambda: _append_dash(repo))
    assert reason and "large.md" not in reason, reason


# Rewritten at the same size, a large file is told apart by its modification time,
# set here so that the test does not depend on the clock.
def test_large_file_rewritten_at_its_size(repo: Path) -> None:
    large = repo / "large.md"
    large.write_text("x\n" * (1 << 20))
    os.utime(large, ns=(0, 0))

    def change() -> None:
        large.write_text("y\n" * (1 << 20))
        os.utime(large, ns=(1, 1))

    reason = report(repo, change)
    assert reason and "did not judge" in reason and "large.md" in reason, reason


# git 2.54 answers a gitlink in cat-file with no size.
def test_command_moving_a_gitlink(repo: Path) -> None:
    nested = _make_repo(repo / "nested")
    commit(nested)
    git(repo, "add", "nested")
    commit(repo)

    def change() -> None:
        commit(nested)
        _append_dash(repo)

    reason = report(repo, change)
    assert reason and "a.md" in reason, reason


def test_working_tree_is_looked_up_once(repo: Path, git_calls: Path) -> None:
    for name in ("d0", "d1", "d2"):
        (repo / name).mkdir()
    reason = report(repo, lambda: _write_assert(repo), "./build d0/x d1/x d2/x")
    assert reason and "n.py" in reason, reason
    calls = git_calls.read_text().splitlines()
    lookups = [call for call in calls if call.startswith("rev-parse --show-toplevel")]
    assert len(lookups) == 1, lookups


# Most commands change nothing: a file that differed from HEAD before the command,
# and still does after it, makes no git process read what HEAD holds.
def test_unchanged_tree_reads_no_index_content(repo: Path, git_calls: Path) -> None:
    (repo / "a.md").write_text("changed before\n")
    reason = report(repo, lambda: None)
    assert reason is None, reason
    calls = git_calls.read_text().splitlines()
    reads = [call for call in calls if "cat-file" in call.split()]
    assert not reads, reads


# Find the tree, list the changes and HEAD before and after the command, read the
# commit's copy, then check the marks of the index since a file changed.
def test_head_is_read_with_the_changes(repo: Path, git_calls: Path) -> None:
    commit(repo)
    git_calls.write_text("")
    reason = report(repo, lambda: _append_dash(repo))
    assert reason and "a.md" in reason, reason
    commands = [
        next(word for word in call.split() if not word.startswith("-"))
        for call in git_calls.read_text().splitlines()
    ]
    assert commands == ["rev-parse", "status", "status", "cat-file", "ls-files"], (
        commands
    )


# A rules directory that does not exist fails only once the rules are loaded.
def test_unchanged_tree_loads_no_rule(
    repo: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    missing = tmp_path_factory.mktemp("rules") / "missing"
    reason = report(repo, lambda: None, rules=missing)
    assert reason is None, reason


def test_outside_a_repository(tmp_path: Path) -> None:
    reason = report(tmp_path, lambda: _write_assert(tmp_path))
    assert reason is None, reason


def test_directory_the_user_cannot_look_into(repo: Path) -> None:
    locked = repo / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        reason = report(locked, lambda: _write_assert(repo))
    finally:
        locked.chmod(0o700)
    assert reason and "n.py" in reason, reason


# A call refused or interrupted after PreToolUse never gets its later event.
def test_stale_state_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    states = tmp_path / "francis" / "bash-write-trees"
    stale, waiting = states / "stale", states / "waiting"
    for state in (stale, waiting):
        (state / "0").mkdir(parents=True)
    os.utime(stale, (0, 0))
    reason = report(tmp_path, lambda: None)
    assert reason is None, reason
    assert not stale.exists(), "the stale state was kept"
    assert waiting.exists(), "the state of a waiting call was removed"


# Without the record made before the command, as when that call failed or ran out of
# time, the check tells that it judged nothing.
def test_command_without_a_record(tmp_path: Path) -> None:
    state = bash_write_check.call_state(f"test-{uuid.uuid4()}")
    reason = bash_write_check.judge_trees(tmp_path, state)
    assert reason and "did not check" in reason, reason


def test_repository_objects_are_untouched(
    repo: Path,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    temporary = tmp_path_factory.mktemp("temporary")
    monkeypatch.setenv("XDG_STATE_HOME", str(temporary))
    objects = repo / ".git" / "objects"
    before = sorted(objects.rglob("*"))
    reason = report(repo, lambda: _write_assert(repo))
    assert reason and "n.py" in reason, reason
    assert sorted(objects.rglob("*")) == before, "the hook wrote into the repository"
    states = temporary / "francis" / "bash-write-trees"
    assert not any(states.iterdir()), "the state of the judged command was kept"


def test_repository_reached_through_a_link(repo: Path, tmp_path: Path) -> None:
    elsewhere = tmp_path.parent / f"elsewhere-{uuid.uuid4()}"
    elsewhere.mkdir()
    (elsewhere / "link").symlink_to(repo)
    reason = report(elsewhere, lambda: _write_assert(repo), "cd link && ./build")
    assert reason and "n.py" in reason, reason


# git status leaves out a marked file's changes, so the report names the file instead.
@pytest.mark.parametrize("mark", ["--assume-unchanged", "--skip-worktree"])
def test_file_marked_in_the_index(repo: Path, mark: str) -> None:
    git(repo, "update-index", mark, "a.md")
    reason = report(repo, lambda: _write_assert(repo))
    assert reason and re.search(r"assume-unchanged .*: a\.md", reason), reason
    assert "n.py" in reason, reason


def test_many_files_marked_in_the_index(repo: Path) -> None:
    names = [f"m{i}.md" for i in range(3)]
    for name in names:
        (repo / name).write_text("x\n")
    git(repo, "add", *names)
    git(repo, "update-index", "--skip-worktree", "a.md", *names)
    reason = report(repo, lambda: _write_assert(repo))
    assert reason and "and 1 more" in reason, reason


def test_removed_working_tree(repo: Path) -> None:
    reason = report(repo, lambda: shutil.rmtree(repo))
    assert reason is None, reason


# A sparse checkout marks every file outside it, so marks are told only after a change.
def test_marks_of_a_tree_left_as_it_was(repo: Path) -> None:
    git(repo, "update-index", "--skip-worktree", "a.md")
    reason = report(repo, lambda: None)
    assert reason is None, reason


def test_notebook_written_is_reported(repo: Path) -> None:
    reason = report(repo, lambda: (repo / "n.ipynb").write_text("{}\n"))
    assert reason and "francis does not read notebooks" in reason, reason


# The hook, which only observes calls, shows the failure and lets the call through.
def test_tree_git_cannot_list(repo: Path) -> None:
    (repo / ".git" / "index").write_bytes(b"not an index")
    with pytest.raises(subprocess.CalledProcessError) as caught:
        report(repo, lambda: _write_assert(repo))
    notes = caught.value.__notes__
    git_says = caught.value.stderr.decode().strip()
    assert f"while reading {repo}" in notes and git_says in notes, notes
    event = {
        "tool_use_id": f"test-{uuid.uuid4()}",
        "tool_name": "Bash",
        "cwd": str(repo),
        "tool_input": {"command": "./build"},
        "hook_event_name": "PreToolUse",
    }
    result = run(HOOK, event)
    assert result.returncode == 1 and str(repo) in result.stderr, result


# Without a tool_use_id, two such calls would share one state.
def test_event_without_a_call_id_fails() -> None:
    event = {
        "tool_name": "Bash",
        "tool_input": {"command": "ls"},
        "hook_event_name": "PreToolUse",
    }
    result = run(HOOK, event)
    assert result.returncode == 1 and "tool_use_id" in result.stderr, result


def test_states_through_a_link_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    victim = tmp_path.parent / f"victim-{uuid.uuid4()}"
    (victim / "old").mkdir(parents=True)
    # Old enough for the cleanup to remove it, if the cleanup followed the link.
    os.utime(victim / "old", (0, 0))
    root = tmp_path.parent / f"state-{uuid.uuid4()}"
    (root / "francis").mkdir(parents=True)
    (root / "francis" / "bash-write-trees").symlink_to(victim)
    monkeypatch.setenv("XDG_STATE_HOME", str(root))
    with pytest.raises(PermissionError):
        bash_write_check.call_state(f"test-{uuid.uuid4()}")
    assert (victim / "old").exists(), "the check removed through the link"


# The states hold copies of the user's files: a directory of states another user
# owns is refused, here as seen by a process of another user id.
def test_states_of_another_user_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    bash_write_check.call_state(f"test-{uuid.uuid4()}")
    monkeypatch.setattr(os, "getuid", lambda: os.geteuid() + 1)
    with pytest.raises(PermissionError):
        bash_write_check.call_state(f"test-{uuid.uuid4()}")


# Others lose their access to a directory of states that gave them some.
def test_states_are_made_the_user_s_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    states = tmp_path / "francis" / "bash-write-trees"
    states.mkdir(parents=True)
    states.chmod(0o755)
    bash_write_check.call_state(f"test-{uuid.uuid4()}")
    assert stat.S_IMODE(states.stat().st_mode) == 0o700, oct(states.stat().st_mode)


@pytest.mark.parametrize(
    "command",
    [
        "ls -la && grep -rn x . | head -3",
        "git -C sub log --oneline -3 2>/dev/null",
        "cd sub; find . -name '*.py' | sort -u > /dev/null",
    ],
)
def test_line_that_only_reads_runs_no_git(
    repo: Path, git_calls: Path, command: str
) -> None:
    reason = report(repo, lambda: None, command)
    assert reason is None, reason
    assert not git_calls.exists(), git_calls.read_text()


@pytest.mark.parametrize(
    "command",
    [
        "sort -o n.py x",
        "git diff --output=n.py",
        "find . -name x -delete",
        "rg --pre ./build x",
        "cd sub && cat x > ../n.py",
    ],
)
def test_reader_that_writes_is_judged(repo: Path, command: str) -> None:
    (repo / "sub").mkdir()
    reason = report(repo, lambda: _write_assert(repo), command)
    assert reason and "n.py" in reason, reason


# Once staged, the written file no longer differs from the index.
def test_file_the_command_stages_is_judged(repo: Path) -> None:
    def change() -> None:
        _write_assert(repo)
        git(repo, "add", "n.py")

    reason = report(repo, change)
    assert reason and "n.py" in reason, reason


def test_file_staged_as_it_was_is_not_reported(repo: Path) -> None:
    _append_dash(repo)
    reason = report(repo, lambda: git(repo, "add", "a.md"))
    assert reason is None, reason
