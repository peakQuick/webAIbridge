# `wab-tui`

Interactive terminal UI for the **Task → Reply → Apply** workflow. Run it from the project root.
If `.webai/` does not exist yet, the TUI offers to initialize it with `i`. (`wab-tui` does not
take a `-s` CLI flag; switch sessions inside the app with `s`.)

The top status bar shows the active session, turn count, and context budget gauge. Below it is
the step indicator `✓ 1 Task ── ● 2 Reply ── ○ 3 Apply`. At the bottom are a contextual hint and
keybinding footer. Press `?` at any time for the full key list.

## 1 Task

- Left card **Context**: files that will go into the prompt. `Space` toggles a file on or off,
  `o` opens a filterable picker to add a file.
- Right card **Task**: task templates (`t`: `bugfix`, `feature`, `refactor`) and the task text
  area. Templates only fill an empty task field (or replace an unmodified template). Press `Esc`
  to leave the field.
- Card **Prompt**: shows whether the prompt is built (timestamp, file count, tokens, skipped count).
- `Ctrl+B` builds the prompt directly from the task field (or `Esc`, then `b`), copying it to the
  clipboard. Editing the task after building returns the step indicator to `1 Task`.
- `u` opens a confirmation dialog to undo the last apply.

## 2 Reply

- `Ctrl+P` (or `p` outside text fields) pastes the reply from the clipboard.
- `v` opens a text box to paste or type the reply manually (`Ctrl+S` parses it).
- `m` copies the format reminder if the AI replied outside the protocol.

## 3 Apply

Left pane lists parsed blocks with statuses (`✓ ok`, `= same`, `! soft`, `! stale`, `✗ error`);
right pane shows the selected block's diff.

- `Space` selects or deselects a block, `a` applies selected blocks. Deletions show a red
  confirmation dialog.
- `PgUp/PgDn` scrolls the diff (or notes when open).
- For problem blocks, instead of a diff, a status card explains what went wrong and shows which
  `SEARCH` lines matched (`✓`) or missed (`✗`). `r` copies a repair prompt.
- `Tab` or `↓` on the last block opens AI notes full-size. `Tab` or `Esc` closes them.
- After applying, the list remains inspectable: `↑↓` browse diffs, while block selection is
  locked (`Esc` clears the task field and returns to `1 Task`, ready for `u` to undo or a new task).

## Other screens

- `h`: **History**. Left pane lists applies (`✓ active` / `↺ undone`), right pane lists files.
  `Tab` moves to the file list, `d` opens the diff for the selected file (`↑↓` switch files,
  `PgUp/PgDn` scroll), `d` or `Esc` closes it, and `u` undoes the newest active apply. For old
  backups that lack an `after` snapshot, diffs compare against the current file on disk.
- `s`: **Sessions**. `Enter` switches sessions, `n` creates a new session (entering an existing
  name prompts to reset it), and `f` sends a refresh for the current session (if it has already
  seen files).

## Everywhere

| Key | Action |
|---|---|
| `Ctrl+C` twice | Quit |
| `Esc` | Back / cancel / leave field |
| `Enter` | Confirm |
| `Tab` | Next field |
| `?` | Help |
| `Ctrl+Shift+V` | Paste clipboard into focused field |
