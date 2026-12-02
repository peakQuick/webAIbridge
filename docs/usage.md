# Workflow

Each turn consists of three steps: **Task → Reply → Apply**.

1. **Task.** You write a task description and pick files. `wab build` (or `b` in the TUI)
   assembles the prompt and copies it to the clipboard. (Task templates `bugfix`, `feature`, and
   `refactor` are available in `wab-tui`.)
2. **Reply.** Paste the prompt into the AI chat. The AI responds with WAB protocol blocks
   (see [protocol.md](protocol.md)). Copy the full reply.
3. **Apply.** `wab apply` (or `p` in the TUI) parses the reply, validates every block, shows
   the diff, and writes the files after confirmation. A backup is saved before writing, and
   original CRLF/LF line endings are preserved on disk.

## Which files go into the prompt

- Files you specify explicitly (`wab build "..." a.py b.py`, or `o` in the TUI).
- Files modified according to `git status`, when the `git_changed` selector is enabled in config
  (enabled by default).
- Files listed under `skills` in config, included in a separate `SKILLS` section on the first
  turn of a session.

Protected paths, binary files, non-UTF-8 files, and files larger than `max_file_kb` are skipped.
If the prompt exceeds `max_tokens`, extra files are dropped as well. Every skipped file is
reported with the reason.

## Sessions

A session corresponds to one chat. WAB tracks which files and which versions the chat has
already seen.

- The first `build` in a session sends the full prompt: protocol rules, project tree, skills,
  and files.
- Later turns send a short format reminder and only new or changed files.
- If an edit was not applied (declined or failed), the file is resent with
  `[NOT-APPLIED: reason]`. If you edited a file manually, it is resent with
  `[MANUAL CHANGES IN THIS FILE]`.

The default session is `default`. For another chat, use `-s name` in the CLI or the `s` screen
in the TUI.

- **New chat:** `wab session new name`. The next `build` will be full again.
- **Chat lost track of file versions:** `wab refresh`. Resends the current contents of all
  known files without a task; the AI should reply with `Context received.`.
- **AI forgot the reply format:** `wab remind` copies a short reminder.

## When a block fails to apply

Each block is checked independently. Statuses:

| Status | Meaning |
|---|---|
| `✓ ok` | ready to apply |
| `= same` | no changes |
| `! soft` | `SEARCH` matched only ignoring trailing whitespace; applies after confirmation |
| `! stale` | file changed on disk after the chat last saw it; block is not applied |
| `✗ error` | protected path, missing file, `SEARCH` not found, truncated block, etc. |

Bad blocks do not prevent good blocks from applying. After apply, `wab repair` (or `r` in the
TUI) copies a prompt listing the problems along with the current contents of those files. Paste
it into the same chat.

If the reply was cut off (missing `=== WAB:done ===`), WAB warns you. Ask the AI to continue or
resend the missing blocks.

## Undo and history

- `wab undo` (or `u` on the main or History screen in the TUI) restores files from the newest
  non-undone apply using its backup. Files created by that apply are deleted, along with any
  empty directories left behind. You can run `wab undo` repeatedly to step back one apply at a
  time.
- `wab history` (or `h`) lists all applies and marks undone ones.

Backups are stored in `.webai/backups/`.
