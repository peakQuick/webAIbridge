# Configuration `.webai/config.toml`

Created by `wab init`:

```toml
[context]
selectors = ["manual", "git_changed"]
max_tokens = 24000
skills = []

[safety]
protected = []
max_file_kb = 512
max_actions = 30
```

## `[context]`

| Key | Description |
|---|---|
| `selectors` | Where context files come from. `manual`: explicitly passed files. `git_changed`: modified and untracked files from `git status` |
| `max_tokens` | Token budget for context files in `build`; files beyond this limit are skipped. Protocol rules, project tree, `skills`, and task text do not count toward this budget, and `wab refresh` does not enforce `max_tokens` |
| `skills` | Paths to instruction files for the AI (code style, project rules). Sent in a `SKILLS` section on every full prompt (first turn of a session); still subject to `[safety]` checks (`protected`, `max_file_kb`, UTF-8) |

## `[safety]`

| Key | Description |
|---|---|
| `protected` | Glob patterns of paths that must neither be read into context nor modified. Example: `["secrets/**", "*.lock"]` |
| `max_file_kb` | Maximum allowed file size (in KiB) when reading context or applying edits |
| `max_actions` | Maximum number of file blocks (`file_write`, `file_edit`, `file_delete`) allowed in one reply. Exceeding this rejects the entire reply |

Always protected: `.git/**`, `.env*`, `*.pem`, `*.key`, `id_rsa*`, `.webai/**`.
WAB also rejects absolute paths, `..`, symlink escapes outside the project root, binary files
(null bytes), non-UTF-8 files, and edits or writes containing a line starting with `=== WAB:`.

## What lives in `.webai/`

| Path | Purpose |
|---|---|
| `config.toml` | Project configuration (safe to commit) |
| `sessions/` | Per-chat session state (which file hashes the chat has seen) |
| `backups/` | File snapshots created before each apply (used by `undo` and `history`) |
| `history.jsonl` | Append-only log of apply and undo operations |
| `last_apply.json` | Failed/stale blocks from the last apply (used by `repair`) |

Keep everything except `config.toml` in `.gitignore`.
