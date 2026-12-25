# The fixtures the tests of several guards share.
import os
import re
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

from judging import DATA


@pytest.fixture
def policy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "policy.toml"
    monkeypatch.setenv("COMMAND_GUARD_POLICY", str(path))
    return path


@pytest.fixture
def rules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    copy = tmp_path / "text-rules"
    shutil.copytree(DATA / "text-rules", copy)
    monkeypatch.setenv("TEXT_RULES", str(copy))
    return copy


@pytest.fixture
def git_calls(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Path:
    logging_git = tmp_path_factory.mktemp("bin") / "git"
    log = logging_git.with_name("calls.log")
    logging_git.write_text(
        f'#!/bin/sh\necho "$@" >> {log}\nexec {shutil.which("git")} "$@"\n'
    )
    logging_git.chmod(0o755)
    monkeypatch.setenv("PATH", f"{logging_git.parent}:{os.environ['PATH']}")
    return log


# The variables of the machine the tests keep: those the programs they run need, and
# those of coverage, pytest and the Python running them. Any other may change the
# guards' decisions, which read the line with the environment's variables: GIT_DIR, as
# git sets it for the pre-commit hook, or a variable a tested line names, as `$X`.
_KEPT_VARIABLES = re.compile(
    r"PATH|HOME|TMPDIR|USER|LOGNAME|LANG|LC_\w+|(COVERAGE|PYTEST|PYTHON|VIRTUAL_ENV)\w*"
)


# Keep git from reading the machine's configuration, whose aliases would change the
# guards' decisions and whose core.fsmonitor would start a daemon outliving the test;
# keep the guards' state apart from the user's.
@pytest.fixture(scope="session", autouse=True)
def isolated(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    scratch = tmp_path_factory.mktemp("scratch")
    with pytest.MonkeyPatch.context() as env:
        for name in list(os.environ):
            if not _KEPT_VARIABLES.fullmatch(name):
                env.delenv(name)
        env.setenv("GIT_CONFIG_GLOBAL", os.devnull)
        env.setenv("GIT_CONFIG_NOSYSTEM", "1")
        env.setenv("XDG_STATE_HOME", str(scratch / "state"))
        yield
