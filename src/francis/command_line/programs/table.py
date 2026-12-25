# How the programs the guards know behave: facts, the same for every user.
from msgspec.structs import replace

from francis.command_line.programs.model import Program, Writes

_SHELL = Program(
    options_with_values=frozenset({"-o", "+o", "-O", "+O", "--rcfile", "--init-file"}),
    grouped_value_follows=True,
    plus_options=True,
    command_letter="c",
    input_operands=frozenset({"-", "/dev/stdin"}),
    input_without_operand=True,
    input_letter="s",
    runs_with=frozenset({"--rcfile", "--init-file"}),
)

_DIRECTORY = frozenset({"-C", "--directory"})

# git ignores an alias named after one of its own commands. List only commands every
# git of recent years has: an older git runs an alias named after a command it lacks.
_GIT_BUILTINS = frozenset(
    {
        "add", "am", "apply", "archive", "bisect", "blame", "branch", "bundle",
        "cat-file", "check-ignore", "checkout", "cherry", "cherry-pick", "clean",
        "clone", "commit", "commit-tree", "config", "count-objects", "describe",
        "diff", "diff-files", "diff-index", "diff-tree", "fetch", "for-each-ref",
        "format-patch", "fsck", "gc", "grep", "hash-object", "help", "init", "log",
        "ls-files", "ls-remote", "ls-tree", "merge", "merge-base", "mv",
        "name-rev", "notes", "pull", "push", "range-diff", "rebase", "reflog",
        "remote", "replace", "reset", "restore", "rev-list", "rev-parse",
        "revert", "rm", "shortlog", "show", "show-ref", "sparse-checkout",
        "stash", "status", "submodule", "switch", "symbolic-ref", "tag",
        "update-index", "update-ref", "var", "version", "worktree",
    }
)  # fmt: skip

# gh refuses an alias named after one of its own commands.
_GH_BUILTINS = frozenset(
    {
        "alias", "api", "attestation", "auth", "browse", "cache", "codespace",
        "completion", "config", "extension", "gist", "gpg-key", "help", "issue",
        "label", "org", "pr", "project", "release", "repo", "ruleset", "run",
        "search", "secret", "ssh-key", "status", "variable", "workflow",
    }
)  # fmt: skip

_GH_API_VALUE_OPTIONS = frozenset(
    {
        "-X", "--method", "-f", "--raw-field", "-F", "--field", "-H", "--header",
        "--input", "-q", "--jq", "-t", "--template", "-p", "--preview", "--cache",
        "--hostname",
    }
)  # fmt: skip

_GH_PR_VALUE_OPTIONS = frozenset(
    {
        "-b", "--body", "-F", "--body-file", "-t", "--title", "--subject", "-B",
        "--base", "-H", "--head", "-a", "--assignee", "-l", "--label",
    }
)  # fmt: skip

# gh's groups whose subcommands talk to GitHub, or write only the files their words
# name, as `gh codespace cp`. A group or an extension missing here may rewrite the
# working tree, as `gh extension exec` may.
_GH_NAMING_GROUPS = [
    "agent-task", "alias", "auth", "browse", "cache", "codespace", "completion",
    "config", "gpg-key", "help", "label", "licenses", "org", "project", "ruleset",
    "search", "secret", "ssh-key", "status", "variable", "workflow",
]  # fmt: skip

# The subcommands of a group whose others may rewrite the working tree, as
# `gh pr checkout`, `gh pr merge -d`, `gh repo sync`, `gh issue develop --checkout`
# or `gh run download` do.
_GH_PR_NAMING = [
    "view", "list", "status", "diff", "checks", "create", "edit", "comment",
    "review", "ready", "close", "reopen", "lock", "unlock", "update-branch", "revert",
]  # fmt: skip
_GH_REPO_NAMING = [
    "view", "list", "create", "edit", "delete", "archive", "unarchive", "rename",
    "set-default", "deploy-key", "gitignore", "license", "autolink", "clone",
    "fork",
]  # fmt: skip
_GH_ISSUE_NAMING = [
    "view", "list", "status", "create", "edit", "comment", "close", "reopen",
    "delete", "lock", "unlock", "pin", "unpin", "transfer",
]  # fmt: skip
_GH_RELEASE_NAMING = [
    "view", "list", "create", "edit", "delete", "delete-asset", "upload", "verify",
    "verify-asset",
]  # fmt: skip


def _gh_group(naming: list[str]) -> Program:
    return Program(
        subcommands=dict.fromkeys(naming, Program()),
        writes=_TREE,
        options_take_next_word=True,
    )


# Includes variables git reads that are not its own, as EDITOR, PAGER and HOME.
_GIT_SETTING_VARIABLES = frozenset(
    {
        "GIT_EDITOR", "GIT_SEQUENCE_EDITOR", "GIT_PAGER", "GIT_SSH",
        "GIT_SSH_COMMAND", "GIT_ASKPASS", "GIT_EXTERNAL_DIFF", "GIT_PROXY_COMMAND",
        "EDITOR", "VISUAL", "PAGER", "GIT_CONFIG_COUNT", "GIT_CONFIG_GLOBAL",
        "GIT_CONFIG_SYSTEM", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS", "GIT_EXEC_PATH",
        "GIT_TEMPLATE_DIR", "HOME", "XDG_CONFIG_HOME",
    }
)  # fmt: skip

_XARGS_VALUES = frozenset(
    {
        "-a", "--arg-file", "-d", "--delimiter", "-E", "-I", "-J", "-L", "-n",
        "--max-args", "-P", "--max-procs", "-R", "-S", "-s", "--max-chars",
        "--process-slot-var",
    }
)  # fmt: skip

_SUDO_VALUES = frozenset(
    {
        "-u", "--user", "-g", "--group", "-p", "--prompt", "-C", "--close-from",
        "-r", "--role", "-t", "--type", "-T", "--command-timeout", "-U",
        "--other-user",
    }
)  # fmt: skip

_SSH_VALUES = frozenset(
    {
        "-B", "-b", "-c", "-D", "-E", "-e", "-F", "-I", "-i", "-J", "-L", "-l",
        "-m", "-O", "-o", "-P", "-p", "-Q", "-R", "-S", "-W", "-w",
    }
)  # fmt: skip

_SCRIPT_VALUES = frozenset(
    {
        "-E", "--echo", "-I", "--log-in", "-O", "--log-out", "-B", "--log-io",
        "-T", "--log-timing", "-m", "--logging-format", "-F",
    }
)  # fmt: skip

_TAR_COMMAND_OPTIONS = frozenset(
    {
        "-I", "--use-compress-program", "--rsh-command", "--rmt-command", "-F",
        "--info-script", "--new-volume-script", "--to-command",
    }
)  # fmt: skip

_TREE = Writes(tree=True)

# A run of a git subcommand that may run a command given as shell text, which git
# reads also past the operands: here the program it runs on the other side of a
# local repository, as --upload-pack.
_GIT_UPLOADING = Program(
    command_options=frozenset({"--upload-pack"}), options_past_operands=True
)

_GIT_READERS = Program(writes=Writes(only_with=frozenset({"--output"})))
_GIT_READING_SUBCOMMANDS = [
    "status", "log", "diff", "show", "blame", "ls-files", "ls-tree", "rev-parse",
    "describe", "shortlog", "cat-file", "show-ref", "for-each-ref", "merge-base",
    "rev-list", "name-rev", "diff-tree", "diff-index", "diff-files", "check-ignore",
    "version", "whatchanged", "show-branch", "check-attr", "range-diff", "cherry",
    "var", "help", "count-objects", "fsck",
]  # fmt: skip

# Subcommands that write, besides git's own directory, only the files their words
# name.
_GIT_NAMING_SUBCOMMANDS = [
    "add", "branch", "bundle", "format-patch", "init",
    "tag", "update-index", "update-ref", "symbolic-ref", "commit-tree", "hash-object",
    "replace", "reflog", "remote", "gc",
]  # fmt: skip

# A subcommand missing here may rewrite the working tree.
_GIT_SUBCOMMANDS: dict[str, Program] = {
    **dict.fromkeys(_GIT_NAMING_SUBCOMMANDS, Program()),
    "config": Program(changes_aliases=True),
    "grep": replace(
        _GIT_READERS,
        runs_with=frozenset({"-O", "--open-files-in-pager"}),
        writes=Writes(only_with=frozenset({"-O", "--open-files-in-pager"})),
    ),
    **dict.fromkeys(_GIT_READING_SUBCOMMANDS, _GIT_READERS),
    **dict.fromkeys(["merge", "cherry-pick", "revert", "am"], Program(writes=_TREE)),
    "pull": replace(_GIT_UPLOADING, writes=_TREE),
    "fetch": _GIT_UPLOADING,
    # A setting clone's -c gives, as core.sshCommand, may run any command.
    "clone": replace(
        _GIT_UPLOADING,
        options_with_values=frozenset({"-c", "--config"}),
        command_options=_GIT_UPLOADING.command_options | {"-u"},
        runs_with=frozenset({"-c", "--config"}),
    ),
    "archive": replace(_GIT_UPLOADING, command_options=frozenset({"--exec"})),
    "ls-remote": replace(
        _GIT_UPLOADING, command_options=_GIT_UPLOADING.command_options | {"-u"}
    ),
    "bisect": Program(
        subcommands={"run": Program(runs_operands_from=0, writes=_TREE)},
        writes=_TREE,
    ),
    "difftool": replace(_GIT_UPLOADING, command_options=frozenset({"-x", "--extcmd"})),
    # commit runs the repository's pre-commit hook, which may run a formatter
    # over the working tree.
    "commit": Program(writes=Writes(runs_hooks=True)),
    "rebase": Program(
        command_options=frozenset({"-x", "--exec"}),
        options_past_operands=True,
        writes=_TREE,
    ),
    "apply": Program(writes=replace(_TREE, untouched_with=frozenset({"--cached"}))),
    "checkout": Program(
        options_with_values=frozenset({"-b", "-B", "--orphan"}),
        writes=Writes(
            operands=True,
            pathspec_operands=True,
            recursive=True,
            tree_with=frozenset({"-f", "--force"}),
            tree_with_operand=True,
        ),
    ),
    # --orphan empties the working tree.
    "switch": Program(
        options_with_values=frozenset({"-c", "-C", "--orphan"}),
        writes=Writes(tree_with=frozenset({"--orphan"}), tree_with_operand=True),
    ),
    "restore": Program(
        options_with_values=frozenset({"-s", "--source"}),
        writes=Writes(operands=True, recursive=True, pathspec_operands=True),
    ),
    "reset": Program(
        writes=Writes(tree_with=frozenset({"--hard", "--keep", "--merge"}))
    ),
    "rm": Program(
        writes=Writes(
            operands=True, recursive_with=frozenset({"-r"}), pathspec_operands=True
        )
    ),
    "mv": Program(writes=Writes(operands=True, recursive=True, into_last_operand=True)),
    "clean": Program(
        options_with_values=frozenset({"-e", "--exclude"}),
        writes=Writes(
            operands=True,
            recursive=True,
            tree_without_operand=True,
            pathspec_operands=True,
        ),
    ),
    "stash": Program(
        options_with_values=frozenset({"-m", "--message"}),
        subcommands={"list": _GIT_READERS, "show": _GIT_READERS},
        writes=_TREE,
    ),
    "worktree": Program(
        subcommands={"remove": Program(writes=Writes(operands=True, recursive=True))}
    ),
    # update and deinit check out or remove the submodules' trees.
    "submodule": Program(
        subcommands={
            "foreach": Program(runs_operands_from=0),
            "status": _GIT_READERS,
            "summary": _GIT_READERS,
        },
        writes=_TREE,
    ),
    # push runs the repository's pre-push hook, as commit runs pre-commit.
    # Its --receive-pack and --exec name, as shell text, the program it runs on the
    # other side of a local repository.
    "push": Program(
        options_with_values=frozenset({"-o", "--push-option", "--repo"}),
        command_options=frozenset({"--receive-pack", "--exec"}),
        options_past_operands=True,
        writes=Writes(runs_hooks=True),
    ),
    "sparse-checkout": Program(subcommands={"list": _GIT_READERS}, writes=_TREE),
}

_TARGET = frozenset({"-t", "--target-directory"})

_FIND_COMMANDS = frozenset({"-exec", "-execdir", "-ok", "-okdir"})
# -rm is bfs's name for -delete; a shell may run bfs as find.
_FIND_WRITING_UNDER_PATHS = _FIND_COMMANDS | {"-delete", "-rm"}
_FIND_WRITING_OPTIONS = _FIND_WRITING_UNDER_PATHS | {
    "-fprint",
    "-fprint0",
    "-fprintf",
    "-fls",
}

_WRITES_NOTHING = Writes(only_with=frozenset())
_READER = Program(writes=_WRITES_NOTHING)
_READING_PROGRAMS = [
    "ls", "cat", "head", "tail", "wc", "grep", "egrep", "fgrep", "echo", "printf",
    "pwd", "which", "type", "file", "stat", "du", "df", "diff", "cmp", "comm", "cut",
    "tr", "nl", "basename", "dirname", "realpath", "readlink", "date", "whoami",
    "uname", "id", "true", "false", ":", "test", "[", "export", "set",
    "sleep", "jq", "od", "hexdump", "shasum", "md5", "md5sum", "sha256sum",
]  # fmt: skip

PROGRAMS: dict[str, Program] = {
    **dict.fromkeys(_READING_PROGRAMS, _READER),
    "read": Program(sets_variables=("REPLY",)),
    "mapfile": Program(sets_variables=("MAPFILE",)),
    "readarray": Program(sets_variables=("MAPFILE",)),
    "getopts": Program(sets_variables=("OPTARG", "OPTIND")),
    "printf": replace(
        _READER, sets_variables=(), sets_variables_with=frozenset({"-v"})
    ),
    "rg": Program(
        options_with_values=frozenset({"--pre", "-e", "-g", "-t", "-T", "-m"}),
        runs_with=frozenset({"--pre"}),
        writes=Writes(only_with=frozenset({"--pre"})),
    ),
    "tree": Program(
        options_with_values=frozenset({"-o", "-L", "-P", "-I"}),
        writes=Writes(only_with=frozenset({"-o"})),
    ),
    "sort": Program(
        options_with_values=frozenset({"-o", "--output", "-k", "-t", "-T", "-S"}),
        command_options=frozenset({"--compress-program"}),
        options_past_operands=True,
        writes=Writes(only_with=frozenset({"-o", "--output"})),
    ),
    "rm": Program(
        writes=Writes(
            operands=True, recursive_with=frozenset({"-r", "-R", "--recursive"})
        )
    ),
    "mv": Program(
        writes=Writes(
            operands=True,
            recursive=True,
            into_last_operand=True,
            target_options=_TARGET,
        )
    ),
    "cp": Program(
        writes=Writes(
            into_last_operand=True,
            target_options=_TARGET,
            recursive_with=frozenset({"-r", "-R", "-a", "--recursive", "--archive"}),
        )
    ),
    # --rsync-path is a command rsync runs on the remote host, not a path.
    "rsync": Program(
        command_options=frozenset({"-e", "--rsh", "--rsync-path"}),
        options_past_operands=True,
        writes=Writes(into_last_operand=True, recursive=True),
    ),
    **dict.fromkeys(["mkdir", "touch", "tee"], Program(writes=Writes(operands=True))),
    "install": Program(writes=Writes(into_last_operand=True, target_options=_TARGET)),
    "ln": Program(writes=Writes(into_last_operand=True, target_options=_TARGET)),
    # find writes the file an -fprint action names, read as one of its operands.
    "find": Program(
        runs_with=_FIND_COMMANDS,
        run_ends=frozenset({(";",), ("{}", "+")}),
        writes=Writes(
            only_with=_FIND_WRITING_OPTIONS,
            operands=True,
            recursive_with=_FIND_WRITING_UNDER_PATHS,
        ),
    ),
    **dict.fromkeys(
        ["bash", "sh", "zsh", "dash", "ksh", "mksh", "csh", "tcsh"], _SHELL
    ),
    "fish": replace(
        _SHELL, command_options=frozenset({"-C", "--init-command", "--command"})
    ),
    # A word of unset may name a variable only as the line runs, as `unset "$v"`.
    "unset": Program(sets_any_variable=True, writes=_WRITES_NOTHING),
    "source": Program(input_operands=_SHELL.input_operands, sets_any_variable=True),
    ".": Program(input_operands=_SHELL.input_operands, sets_any_variable=True),
    "eval": Program(
        runs_operands_from=0,
        only_runs_operands=True,
        sets_any_variable=True,
        writes=_WRITES_NOTHING,
    ),
    "trap": Program(
        runs_first_operand=True, sets_any_variable=True, writes=_WRITES_NOTHING
    ),
    "watch": Program(
        options_with_values=frozenset({"-n", "--interval"}), runs_operands_from=0
    ),
    # An option -o, as ProxyCommand, or the file -F names may run a local command.
    "ssh": Program(
        options_with_values=_SSH_VALUES,
        runs_operands_from=1,
        runs_with=frozenset({"-o", "-F"}),
        input_without_operand=True,
    ),
    "flock": Program(
        options_with_values=frozenset(
            {"-w", "--wait", "--timeout", "-E", "--conflict-exit-code"}
        ),
        command_options=frozenset({"-c", "--command"}),
        options_past_operands=True,
        wrapped_operand=1,
    ),
    "script": Program(
        options_with_values=_SCRIPT_VALUES,
        command_options=frozenset({"-c", "--command"}),
        options_past_operands=True,
        wrapped_operand=1,
    ),
    "su": Program(
        options_with_values=frozenset({"-s", "--shell", "-g", "--group"}),
        command_options=frozenset({"-c", "--command"}),
        options_past_operands=True,
        input_without_operand=True,
    ),
    "env": Program(
        options_with_values=frozenset({"-u", "--unset"}),
        directory_options=frozenset({"-C", "--chdir"}),
        command_options=frozenset({"-S", "--split-string"}),
        wrapped_operand=0,
        sets_variables_before_run=True,
        writes=_WRITES_NOTHING,
    ),
    "sudo": Program(
        options_with_values=_SUDO_VALUES,
        directory_options=frozenset({"-D", "--chdir"}),
        wrapped_operand=0,
        sets_variables_before_run=True,
        input_without_operand=True,
    ),
    "timeout": Program(
        options_with_values=frozenset({"-s", "--signal", "-k", "--kill-after"}),
        wrapped_operand=1,
        writes=_WRITES_NOTHING,
    ),
    "nice": Program(
        options_with_values=frozenset({"-n", "--adjustment"}),
        wrapped_operand=0,
        writes=_WRITES_NOTHING,
    ),
    # nohup writes nohup.out when its output is a terminal.
    "nohup": Program(wrapped_operand=0),
    **dict.fromkeys(
        ["time", "command", "builtin"],
        Program(wrapped_operand=0, writes=_WRITES_NOTHING),
    ),
    "exec": Program(
        options_with_values=frozenset({"-a"}),
        wrapped_operand=0,
        writes=_WRITES_NOTHING,
    ),
    "stdbuf": Program(
        options_with_values=frozenset(
            {"-i", "--input", "-o", "--output", "-e", "--error"}
        ),
        wrapped_operand=0,
        writes=_WRITES_NOTHING,
    ),
    "xargs": Program(
        options_with_values=_XARGS_VALUES,
        adds_input_words=True,
        replace_options=frozenset({"-I", "-J"}),
        unsupported_options=frozenset({"-i", "--replace"}),
    ),
    "cd": Program(enters_operand=True, writes=_WRITES_NOTHING),
    "pushd": Program(enters_operand=True, writes=_WRITES_NOTHING),
    "make": Program(
        options_with_values=frozenset({"-f", "--file", "-I", "-o", "-W"}),
        directory_options=_DIRECTORY,
    ),
    "tar": Program(
        options_with_values=frozenset({"-f", "--file", "--checkpoint-action"}),
        directory_options=_DIRECTORY,
        keeps_start_directory=True,
        command_options=_TAR_COMMAND_OPTIONS,
        options_without_dash=True,
        options_past_operands=True,
        runs_with=frozenset({"--checkpoint-action"}),
    ),
    "git": Program(
        options_with_values=frozenset(
            {"--super-prefix", "--attr-source", "--shallow-file"}
        ),
        directory_options=frozenset({"-C"}),
        subcommands=_GIT_SUBCOMMANDS,
        builtin_subcommands=_GIT_BUILTINS,
        aliases="git",
        config_options=frozenset(
            {
                "-C",
                "-c",
                "--git-dir",
                "--work-tree",
                "--config-env",
                "--namespace",
                "--exec-path",
            }
        ),
        config_variables=frozenset(
            {
                "GIT_DIR",
                "GIT_WORK_TREE",
                "GIT_COMMON_DIR",
                "GIT_CONFIG_GLOBAL",
                "GIT_CONFIG_SYSTEM",
                "GIT_CONFIG_NOSYSTEM",
                "GIT_CONFIG_PARAMETERS",
                "HOME",
                "XDG_CONFIG_HOME",
            }
        ),
        setting_options=frozenset({"-c", "--config-env", "--exec-path"}),
        setting_variables=_GIT_SETTING_VARIABLES,
        unknown_subcommand_rewrites_tree=True,
    ),
    "gh": Program(
        options_with_values=frozenset({"-R", "--repo"}),
        subcommands={
            **dict.fromkeys(_GH_NAMING_GROUPS, Program()),
            "api": Program(options_with_values=_GH_API_VALUE_OPTIONS),
            # gh reads the options of a pr subcommand before it too, as -b in
            # `gh pr -b x merge`; -m and -r are left out, which merge reads as
            # flags.
            "pr": replace(
                _gh_group(_GH_PR_NAMING), options_with_values=_GH_PR_VALUE_OPTIONS
            ),
            "repo": _gh_group(_GH_REPO_NAMING),
            "issue": _gh_group(_GH_ISSUE_NAMING),
            "run": _gh_group(["view", "list", "watch", "rerun", "cancel", "delete"]),
            "release": _gh_group(_GH_RELEASE_NAMING),
            "gist": _gh_group(
                ["view", "list", "create", "edit", "delete", "rename", "clone"]
            ),
            "attestation": _gh_group(["verify", "trusted-root"]),
        },
        passes_options_down=True,
        short_value_after_equals=True,
        builtin_subcommands=_GH_BUILTINS,
        aliases="unsupported",
        unknown_subcommand_rewrites_tree=True,
    ),
}
