# Reply protocol

WAB automatically includes the full protocol rules in the first prompt of a session and a short
reminder in follow-up prompts. This page explains the format so you can read AI replies and
diagnose why a block failed to apply.

The entire reply should be wrapped in a single code block. Inside it, use only WAB blocks, with
each marker on its own line:

````
```
=== WAB:file_write path=src/new.py ===
full file contents
=== WAB:end ===
=== WAB:file_edit path=src/calc.py ===
<<<<<<< SEARCH
    return a / b
=======
    if b == 0:
        return None
    return a / b
>>>>>>> REPLACE
=== WAB:end ===
=== WAB:file_delete path=old.py ===
=== WAB:end ===
=== WAB:note ===
Message for the user.
=== WAB:end ===
=== WAB:done ===
```
````

| Block | Purpose |
|---|---|
| `file_write` | Creates a new file or overwrites an existing one completely |
| `file_edit` | One or more `SEARCH`/`REPLACE` pairs. `SEARCH` must match existing text uniquely |
| `file_delete` | Deletes a file (must have an empty body; requires separate confirmation) |
| `note` | Message for you, displayed in the Notes panel / stdout |
| `done` | End-of-reply marker. Without it, the reply is treated as truncated |

Paths are relative to the project root. If file contents contain triple backticks (```` ``` ````),
the outer code fence uses four backticks. File bodies in `file_write` and `file_edit` cannot
contain lines starting with `=== WAB:`. Original CRLF/LF line endings are preserved on disk.

## Common issues

- **SEARCH not found.** The AI edited against an outdated version of the file. Press `r` / run
  `wab repair`, or run `wab refresh` if it keeps happening.
- **Missing `WAB:done`.** The reply hit the chat's output limit. Ask the AI to continue or split
  the task.
- **AI replied in plain prose.** Send `wab remind` (or press `m` in the TUI).
