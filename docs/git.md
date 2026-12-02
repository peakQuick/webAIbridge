# Git and automatic file selection

WAB works without git, but works best with it. WAB uses git for two things:

1. **Automatic file selection** (the `git_changed` selector): files you are currently working on
   are picked up for the prompt automatically.
2. **Project tree** in full prompts: the file list comes from git, so anything in `.gitignore`
   is excluded.

## How `git_changed` works

On `wab build` (and when opening the Task screen in the TUI), WAB runs:

```bash
git status --porcelain -uall
```

and collects every file that is:

| Git status | Included? |
|---|---|
| modified, unstaged (`M`) | yes |
| modified and staged (`git add`) | yes |
| new, untracked (`??`) | yes, including files inside new directories |
| renamed | yes, under the new path |
| deleted | no, the file no longer exists on disk |
| in `.gitignore` | no |
| unchanged since last commit | no |

In short: **auto-selection = everything you have not committed yet**. Git serves as a marker of
what you are actively working on.

Standard filters then apply: protected paths, binary files, `max_file_kb`, and `max_tokens`
(see [config.md](config.md)). Anything skipped is shown with its reason.

Without git (not installed or not a git repository), `git_changed` silently returns an empty
list. Files must then be added manually, and the project tree is built by walking directories
while skipping `.git`, `.webai`, `venv`, `.venv`, `node_modules`, and `__pycache__`.

## Where prompt files come from

In order:

1. **Manual files**: `wab build "task" a.py b.py` or `o` in the TUI. Always included.
2. **`git_changed`**: uncommitted files, if the selector is enabled.
3. **Previously seen files that changed or failed**: from turn 2 onward, files already in
   `session.files` that you edited manually or that failed/declined to apply (`NOT-APPLIED`) are
   resent automatically even without `git_changed`.
4. Duplicates are removed.

In the TUI, auto-selected files appear pre-checked in the **Context** card. Press `Space` to
exclude any you do not need.

From turn 2 onward in a session, WAB skips files the chat has already seen at the same hash. Even
if a file is still "modified" in git, it is only resent if it changed since the previous turn or
you passed it manually.

## Configuration

`.webai/config.toml`:

```toml
[context]
selectors = ["manual", "git_changed"]   # default
```

- Disable auto-selection: `selectors = ["manual"]`. Only manually specified files are included.
- Exclude specific files even when modified: add them to `.gitignore` (if they should not be in
  git) or to `[safety] protected` (if they belong in git, but the AI should never see them).

## Using git alongside WAB

### Golden rule: commit before a task

```bash
git status                 # clean?
git add -A && git commit -m "wip: before X"
wab build "task" file.py
```

Why:

- **Auto-selection stays focused.** After a commit, old work is cleared out so only files for the
  new task appear.
- **Git acts as a second undo.** `wab undo` reverts one apply at a time. Commits let you jump
  back to any checkpoint: `git diff` shows what the AI changed, and `git restore <file>` or
  `git stash` drops it.

### Single-task cycle

```bash
git commit -am "checkpoint"          # 1. clean checkpoint
wab build "task"                     # 2. build prompt
# paste into chat, copy reply
wab apply                            # 3. apply changes
ruff check && pytest -q              # 4. verify
git diff                             # 5. review changes
git commit -am "feat: X"             # 6. commit if everything looks good
```

If things went sideways: `wab undo` (one step) or `git restore .` and `git clean -fd`
(resets everything since the last commit; `clean` deletes untracked files, so check
`git clean -nd` first).

### Multi-turn tasks

While working within a single chat, **avoid committing between turns** if you want modified
files to stay auto-selected in context. The chat already knows what it saw, and WAB only sends
what changed.

Committed mid-task? No problem: auto-selection clears out, so just add any needed files manually.
The chat still remembers files it saw, and `wab refresh` can resend their current versions.

### Branches for larger tasks

```bash
git switch -c feature/x      # separate branch
# ... several WAB turns, incremental commits ...
git switch main && git merge feature/x
```

Don't like the result? `git switch main && git branch -D feature/x`, leaving `main` untouched.

### What to keep in `.gitignore`

```gitignore
.webai/backups/
.webai/sessions/
.webai/*.json
.webai/*.jsonl
```

Commit `.webai/config.toml` (project settings). Everything else under `.webai/` is local state:
backups, sessions, and history.

## FAQ

**Context is empty even though I edited files.** You likely already committed them, the folder
is not a git repo (`git status` will tell you), or the files are in `.gitignore`. Add them
manually.

**Extra files show up in Context.** Those are uncommitted changes from earlier work. Commit or
stash them (`git stash`), or uncheck them with `Space` in the TUI.

**A huge file (lockfile, generated code) gets picked up.** Add it to `[safety] protected`, for
example `protected = ["*.lock", "dist/**"]`.

**Does WAB commit automatically?** No. WAB only reads `git status` and `git ls-files`. Commits,
branches, and resets are always up to you.
