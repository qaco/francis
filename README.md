# francis

Guards that hold an AI coding agent's tool calls to its user's rules, named after Claude's friend and neighbour in *La Soupe aux choux*. They run as hooks of the agent's harness, the program that runs the agent, through an [adapter](#adapters) for that harness.

- `command-guard`: denies, asks before, or allows the shell commands a [command policy](#command-policy) names, however the line reaches them (paths, wrappers, git aliases, nested shells).
- `text-guard`: denies an edit that adds text breaking a [text rule](#text-rules). An edit francis does not handle, such as an edit of a Jupyter notebook, is decided as the key `unsupported` of the [command policy](#command-policy) says.
- `bash-write-check`: after a shell command, reports the text it wrote in a git working tree that breaks a text rule, and the files it could not judge, as a notebook.
- `emacs-lock-guard`: denies touching a file whose Emacs buffer is not saved; on a command whose writes it cannot tell, it decides as the stricter of the keys `unknown` and `unsupported` of the command policy.

francis reads a command line as bash will run it. With a policy that denies `git push`, `command-guard` also denies `git -C repo push`, `bash -c 'git push'`, `x=push; git $x` and `git -c alias.p=push p`. A line whose effect it cannot tell, as `git $(echo push)`, is never taken for safe: the policy says whether to deny it, ask before it, or leave it to the harness.

## Quick start

With Claude Code:

1. [Install](#install) francis.
2. Write a [command policy](#command-policy), say `~/.claude/francis/policy.toml`, with the commands to deny or ask before, and check it with `francis check policy ~/.claude/francis/policy.toml`.
3. Register `command-guard` in `~/.claude/settings.json`, as the first entry of the configuration under [Claude Code](#claude-code) does, and check the registration with `francis claude check-settings ~/.claude/settings.json`.

The other hooks register the same way; `text-guard` and `bash-write-check` also take [text rules](#text-rules).

## Install

From a checkout, with uv:

```sh
uv tool install .
```

francis needs Python 3.11 or later. The guards run git, which must be 2.42 or later: `bash-write-check` reads files through `git cat-file --batch -Z`. francis is developed on macOS and its CI runs on Linux; it is not tested on Windows.

## Run

`francis` alone prints every command and the configuration it takes.

## Command policy

A command policy holds `deny`, `ask` and `allow` tables of rules per program, with examples of the decision expected on whole command lines:

```toml
[ls.allow]
"*" = {}

[git.deny]
push = {}
stash = { all_but = ["list", "show"] }

[git.ask]
branch = { with_args = ["-D", "--delete"] }

[git.allow]
status = {}
log = { without_args = ["--output"] }

[git.examples]
deny = ["git push origin main", "git stash drop"]
ask = ["git branch -D topic"]
allow = ["git status && ls -la"]
silent = ["git log --output=log.txt", "make"]
```

### How the guard decides

1. It finds the commands of the line that a deny or an ask rule applies to, and those it cannot judge, which count as a top-level key says:
   - `unknown`, for a command it cannot judge for certain: one whose program, subcommand, or an argument a rule reads, is known only as it runs, as `$1` or a command substitution, or one whose subcommand it cannot tell (see [below](#rules)); `ls "$1"`, which no rule reads past `ls`, is judged as `ls`;
   - `unsupported`, for a command that holds what francis does not handle, as text tree-sitter-bash does not parse, an alias of gh, whose aliases francis does not read, or a git alias under a configuration the line selects through a variable, as `GIT_DIR=x git co`.

   Each key takes `"silent"` (the default), `"ask"`, or `"deny"`. Any word of a command that names a program the policy names counts as a run of it, as a program francis does not describe may run its arguments: `echo git push` is judged as `git push`.
2. If one of them is denied, it denies; otherwise, if one needs approval, it asks; otherwise, if it found any, it says nothing.
3. If allow rules cover every command of the line, including those it runs through `bash -c`, `eval` or an alias, it allows. An allow rule does not cover:
   - a command that redirects its output to a file, as `ls > f`; what a program writes through its own arguments, as `sort -o out f` or `git rm a`, is left to the allow rule;
   - a run given an option with which the program runs a command of its own, as `find -exec`, `rg --pre` or `git grep -O`, or given a word known only as it runs, which may be such an option: what that command runs is judged by no rule;
   - a run of a program that runs another, as `sudo` or `timeout`: `francis check policy` fails on a policy that allows one, and the guard decides on such a run as the key `unsupported` says.
4. Otherwise it says nothing, and the agent's harness decides as usual. The harness's own permission rules apply in every case.

### Rules

Each rule names a subcommand, or `"*"` for any run of the program. The rule `{}` applies to every run; a key restricts it:

- `only = [...]`: to a run whose first word past the options is listed. `pr = { only = ["merge"] }` applies to `gh pr merge 3`, not to `gh pr view 3`.
- `all_but = [...]`: to a run whose next word is not listed. `stash = { all_but = ["list"] }` applies to `git stash drop`, not to `git stash list`.
- `with_args = [...]`: to a run given one of these arguments. `branch = { with_args = ["-D"] }` applies to `git branch -D topic`, not to `git branch topic`.
- `without_args = [...]`: to a run given none of these arguments. `log = { without_args = ["--output"] }` applies to `git log`, not to `git log --output=f`.
- `with_operands = true`: to a run given an operand. `tag = { with_operands = true }` applies to `git tag v1`, not to `git tag`.
- `with_values = { option = [...] }`: to a run given one of these options, each time with a listed value. `api = { with_values = { "-X" = ["GET"] } }` applies to `gh api -X GET x` and `gh api -XGET x`, not to `gh api -X POST x` nor to `gh api x`.
- `without_values = { option = [...] }`: to a run unless it gives one of these options, each time with a listed value. `api = { with_args = ["-X"], without_values = { "-X" = ["GET"] } }` applies to `gh api -X POST x`, not to `gh api -X GET x`.

The guard reads the options of a program as the table of programs, `src/francis/command_line/programs/table.py`, describes them: an option that takes a value takes the next word, which is then not the subcommand nor the word a rule reads. A rule on values reads only the options that the table says take a value; the policy fails to load otherwise.

A subcommand may take a list of rules instead of one: a deny or an ask rule applies when one of them does, and an allow rule lets a run through when one of them does.

```toml
[gh.allow]
api = [
  { with_values = { "-X" = ["GET"] } },
  { without_args = ["-X", "--method", "-f", "-F", "--input"] },
]
```

When the guard cannot tell whether a deny or an ask rule applies, because a word known only as the command runs, or a word that may be the value of an option the table of programs does not describe, may decide it, the command counts as one it cannot judge, which the key `unknown` decides on. In such doubt, an allow rule does not apply. In `kubectl -n prod delete pod x`, for instance, `prod` may be the value of `-n` or the subcommand, as the table does not describe kubectl.

## Text rules

Text rules live in a directory that holds:

- `languages.toml`: the file suffixes of each language, as `python = [".py"]`;
- `comments.yml`: how ast-grep finds the comments of each language it parses; another language is read as Markdown prose;
- `rules/`: one rule per YAML file, a message and either a Python regex or an ast-grep rule, with examples of texts it must report and texts it must not.

A rule that reports a TODO in a comment of any language:

```yaml
language: comment
message: 'a TODO in a comment'
regex: '\bTODO\b'
invalid: [{file: a.py, text: '# TODO'}]
valid: [{file: a.py, text: 'x = "TODO"'}]
```

A rule's language may also be `any`, whose regex reads every line, or a language of `languages.toml`.

## Check a configuration

Each command prints every failure and exits with 1 if there is one:

```sh
francis check policy POLICY  # the policy's examples get the decision they expect, and francis applies each allow rule
francis check rules RULES    # each rule reports its invalid examples and no valid one
```

`tests/data` holds an example of each configuration.

## Adapters

### Claude Code

`francis claude HOOK` reads a hook event of Claude Code on its input and answers in Claude Code's format. Register each hook in `settings.json`, under `"hooks"`, for each of its events and with a matcher naming each of its tools:

- `command-guard`: on `PreToolUse`, for `Bash` and `Monitor`;
- `emacs-lock-guard`: on `PreToolUse`, for `Bash`, `Monitor`, `Write`, `Edit`, `MultiEdit` and `NotebookEdit`;
- `text-guard`: on `PreToolUse`, for `Write`, `Edit`, `MultiEdit` and `NotebookEdit`;
- `bash-write-check`: on `PreToolUse`, `PostToolUse` and `PostToolUseFailure`, for `Bash`.

A guard ends with `|| exit 2`, so that a guard that cannot start blocks the call. francis puts no bound on how long a hook runs, nor on the git it runs: give each hook a `timeout`, in seconds, and a guard `"onFailure": "block"`, so that a guard that runs out of time blocks the call too, where Claude Code would otherwise leave it to its permissions. `bash-write-check`, which only reports, takes a `timeout` alone, and is registered once for each event, as two registrations on one call would share its state. The four hooks, with the policy and the text rules under `~/.claude/francis`:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash|Monitor",
        "hooks": [
          {
            "type": "command",
            "command": "francis claude command-guard ~/.claude/francis/policy.toml || exit 2",
            "timeout": 5,
            "onFailure": "block"
          }
        ]
      },
      {
        "matcher": "Bash|Monitor|Write|Edit|MultiEdit|NotebookEdit",
        "hooks": [
          {
            "type": "command",
            "command": "francis claude emacs-lock-guard ~/.claude/francis/policy.toml || exit 2",
            "timeout": 5,
            "onFailure": "block"
          }
        ]
      },
      {
        "matcher": "Write|Edit|MultiEdit|NotebookEdit",
        "hooks": [
          {
            "type": "command",
            "command": "francis claude text-guard ~/.claude/francis/text-rules ~/.claude/francis/policy.toml || exit 2",
            "timeout": 5,
            "onFailure": "block"
          }
        ]
      },
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "francis claude bash-write-check ~/.claude/francis/text-rules",
            "timeout": 10
          }
        ]
      }
    ],
    "PostToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "francis claude bash-write-check ~/.claude/francis/text-rules",
            "timeout": 10
          }
        ]
      }
    ],
    "PostToolUseFailure": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "francis claude bash-write-check ~/.claude/francis/text-rules",
            "timeout": 10
          }
        ]
      }
    ]
  }
}
```

`command-guard` and `emacs-lock-guard` judge the command line of Monitor as that of Bash, as both run it in the same shell. `francis claude check-settings SETTINGS` checks these requirements, and that no setting (`disableAllHooks`, `async`, `if`) keeps a hook from some of its calls.

### Any harness

`francis generic command-guard POLICY` and `francis generic text-guard RULES POLICY` read one JSON request on their input and answer with one JSON object, `{"decision": "deny", "reason": "..."}`, the decision `"silent"` leaving the call to the harness. The harness must block the call when the command exits with a status other than 0, and bound how long it runs, as francis does not.

```sh
echo '{"command": "git push", "cwd": "/repo"}' | francis generic command-guard policy.toml
echo '{"path": "notes.md", "cwd": "/repo", "edit": {"kind": "text", "text": "..."}}' | francis generic text-guard text-rules policy.toml
```

An edit is the whole text of the file (`"kind": "text"`), or replacements made one after another (`"kind": "replacements"`, each `{"old": ..., "new": ..., "all_occurrences": false}`).

## Limits

The guards are a safety net for an agent that follows its instructions, not a sandbox. They read a command line as bash would through tree-sitter-bash, and, when in doubt, decide as [How the guard decides](#how-the-guard-decides) says.

- A word the guards do not expand, as a brace sequence `{1..3}`, a tilde prefix as `~+` or `~user`, or a `$'...'` string that holds an escape, counts as unsupported and is read as a word known only as the line runs.
- A line that runs more than 10 000 commands or reads more than 1 000 000 characters stops the reading there: what the reading had not reached is decided by `unsupported` alone, so with `"silent"` it reaches the agent's harness, and with `"ask"` a command a rule denies is only asked about.
- A script or a makefile a command runs is not read, nor a command given as one word to a program the table of programs does not describe, as `tmux new 'git push'`.
- A run that gives one option under two spellings, as `gh api -X GET --method POST`, is read by the spelling a rule names.
- The command `trap` runs is read where, and with the variables, the line sets the trap, not where it runs.
- `export`, `declare`, `local`, `readonly` and `typeset` are read for the variables they set, not as commands: a rule on them never applies.
- What the guards learn from git, such as aliases, depends on the git installed.
- `text-guard` may let through a breach on a line an edit keeps when the edit leaves the file unparsable, as one that deletes the end of a string.
- `bash-write-check` does not see the changes to a file the index marks assume-unchanged or skip-worktree, as git does not: when a command changed another file of the working tree, it reports those files as ones it could not judge.
- `emacs-lock-guard` cannot tell the writes of a program the table of programs does not describe, as a script or `make`, run where a buffer under its directory is not saved, nor those in a directory the command may rewrite that it cannot look through. It does not look for an unsaved buffer in a directory git ignores, as a build: `rm -rf build` passes even while a file under it has one.

The misreadings known so far are kept as tests marked `xfail` in `tests/test_shell.py` and `tests/test_command_guard.py`.

## Development

```sh
make setup   # once per clone: .venv and a pre-commit hook that runs `make check`
make         # tests with coverage, pyright, ruff
```

## License

francis is free software: you can redistribute it and/or modify it under the terms of the GNU General Public License as published by the Free Software Foundation, either version 2 of the License, or (at your option) any later version. See `LICENSE`.
