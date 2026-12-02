# `wab` commands

Run all commands from the project root (the directory containing `.webai/`). CLI commands also
work without running `wab init` first, using default settings.

The `-s/--session NAME` option selects a session (chat), defaulting to `default`, and applies to
`build`, `refresh`, `remind`, `apply`, and `repair`. `wab session new [NAME]` takes the session
name as a positional argument; `init`, `undo`, and `history` are project-wide. Session names may
contain letters, digits, `.`, `_`, and `-`.

| Command | Description |
|---|---|
| `wab init` | Creates `.webai/config.toml` (does not overwrite an existing config) |
| `wab build "task" [files...]` | Builds the prompt and copies it to the clipboard; prints a table of included and skipped files |
| `wab apply [-f file]` | Reads the reply from clipboard (or a file), shows diffs, and asks for confirmation |
| `wab repair` | Copies a prompt asking the AI to fix failed blocks from the last apply |
| `wab undo` | Reverts the newest non-undone apply |
| `wab history` | Table of all applies: backup id, time, files, and state |
| `wab remind` | Copies a short reply-format reminder |
| `wab refresh [files...]` | Resends current versions of known files (plus any given files) without a task |
| `wab session new [NAME]` | Resets the session so the next `build` sends the full context |

## What `apply` prompts for

1. If there are `soft` blocks, shows their diffs and asks whether to apply them (defaults to No).
2. If there are file deletions, asks separately: `Delete a.py, b.py?` (defaults to No; declining
   deletions still lets remaining changes apply and marks declined files as `NOT-APPLIED`).
3. Finally asks: `Apply N file change(s)?` (defaults to Yes).

AI notes (`WAB:note`) and text outside blocks are printed to stdout; block errors go to stderr.

## Examples

```bash
wab build "Add tests for parser" src/parser.py tests/test_parser.py
wab apply
wab apply -f reply.txt          # reply saved to a file
wab build "..." -s refactor     # separate chat for refactoring
wab session new refactor
```
