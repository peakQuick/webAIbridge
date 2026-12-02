# WebAI Bridge

A bridge between web AI chats (ChatGPT, Claude, Gemini, etc.) and a local project folder.
WAB builds a prompt with your project files and copies it to the clipboard. You paste it into
the chat, copy the reply, and WAB shows a diff and applies edits to your files with backups and undo.

```
wab build "task" → paste into chat → copy reply → wab apply
```

## Requirements

- Python 3.11+
- `git` (optional: without it, auto-selecting changed files is disabled)
- Clipboard access: on Linux, `wl-clipboard` (Wayland) or `xclip`/`xsel` (X11) is required
- Exact token counting uses `tiktoken` (downloads its vocabulary on first online run; falls back to an offline character-based estimate if unavailable)

## Installation

### For daily use: pipx

The `wab` and `wab-tui` commands are available from any folder without activating a venv.

```bash
sudo pacman -S python-pipx        # or: pip install --user pipx
pipx install -e "/path/to/WebAIBridge[tui]"
```

With `-e`, source changes take effect immediately. If `pyproject.toml` changes (dependencies,
entry points), run `pipx reinstall webai-bridge`. To uninstall: `pipx uninstall webai-bridge`.

### For development: venv

```bash
python -m venv venv
source venv/bin/activate
pip install -e ".[tui,dev]"
```

Checks:

```bash
ruff check
pytest -q
```

## Quick start

```bash
cd my-project
wab init                      # creates .webai/config.toml
wab-tui                       # interactive mode
```

Or from the command line:

```bash
wab build "Fix division by zero in calc" src/calc.py
# paste prompt into chat, copy the full reply
wab apply                     # shows diff and asks for confirmation
wab undo                      # if something goes wrong
```

## Documentation

- [docs/usage.md](docs/usage.md): workflow, sessions, repair, and undo
- [docs/cli.md](docs/cli.md): all `wab` commands
- [docs/tui.md](docs/tui.md): `wab-tui` screens and keybindings
- [docs/config.md](docs/config.md): `.webai/config.toml` and `.webai/` contents
- [docs/protocol.md](docs/protocol.md): AI reply format
- [docs/git.md](docs/git.md): git auto-selection and using git alongside WAB
