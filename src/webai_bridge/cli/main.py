from pathlib import Path
from typing import Annotated

import pyperclip
import typer
from rich.console import Console
from rich.syntax import Syntax
from rich.table import Table

from webai_bridge.core import context, history, repair, workflow
from webai_bridge.core.applier import FileChange, Plan, apply_plan
from webai_bridge.core.config import CONFIG_PATH, load_config
from webai_bridge.core.session import DEFAULT_SESSION, Session, load_session, save_session

app = typer.Typer(help="WebAI Bridge")
session_app = typer.Typer(help="Chat sessions")
app.add_typer(session_app, name="session")

console = Console()
err_console = Console(stderr=True)

DEFAULT_CONFIG = """\
[context]
selectors = ["manual", "git_changed"]
max_tokens = 24000
skills = []

[safety]
protected = []
max_file_kb = 512
max_actions = 20
"""

SessionOption = Annotated[str, typer.Option("--session", "-s", help="Session (chat) name")]
FilesArgument = Annotated[list[Path] | None, typer.Argument(help="Files to include")]


@app.command()
def init() -> None:
    """Create .webai/ and config.toml."""
    config_path = Path.cwd() / CONFIG_PATH
    if config_path.exists():
        console.print(f"{CONFIG_PATH} already exists")
        return
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(DEFAULT_CONFIG, encoding="utf-8")
    console.print(f"Created {CONFIG_PATH}")


@app.command()
def build(
    task: Annotated[str, typer.Argument(help="What the AI should do")],
    files: FilesArgument = None,
    session_name: SessionOption = DEFAULT_SESSION,
) -> None:
    """Build the prompt and copy it to the clipboard."""
    root = Path.cwd()
    config = load_config(root)
    session = _session(root, session_name)
    ctx = context.build_context(root, config, session, _paths(files))
    prompt = context.build_prompt(ctx, session, task)
    _finish(root, session, ctx, prompt)


@app.command()
def refresh(
    files: FilesArgument = None,
    session_name: SessionOption = DEFAULT_SESSION,
) -> None:
    """Resend the files the chat knows, as the current state."""
    root = Path.cwd()
    config = load_config(root)
    session = _session(root, session_name)
    ctx = context.refresh_context(root, config, session, _paths(files))
    prompt = context.build_refresh_prompt(ctx, session)
    session.changes.clear()
    _finish(root, session, ctx, prompt)


@app.command()
def remind(session_name: SessionOption = DEFAULT_SESSION) -> None:
    """Copy a short reminder of the reply format."""
    session = _session(Path.cwd(), session_name)
    _copy(context.build_reminder(session))
    console.print("Reminder copied to the clipboard")


@app.command("apply")
def apply_cmd(
    file: Annotated[
        Path | None, typer.Option("--file", "-f", help="Read the reply from a file")
    ] = None,
    session_name: SessionOption = DEFAULT_SESSION,
) -> None:
    """Parse the AI reply (clipboard by default), show the diff and apply it."""
    root = Path.cwd()
    config = load_config(root)
    session = _session(root, session_name)
    text = file.read_text(encoding="utf-8") if file else _paste()

    prepared = workflow.prepare(text, root, config, session)
    if any(e.kind == "soft_match" for e in prepared.plan.errors):
        soft = workflow.prepare(text, root, config, session, allow_soft=True)
        for change in soft.plan.changes:
            if change.soft:
                _show_change(change)
        if typer.confirm("Apply the edits above that match only ignoring trailing whitespace?"):
            prepared = soft

    _say(prepared.parsed.rest_text.strip())
    for note in prepared.notes:
        _say(f"Note: {note}")
    for item in prepared.errors:
        err_console.print(f"{item.kind}: {item.path or ''} {item.message}", markup=False)

    changes = list(prepared.plan.changes)
    for change in changes:
        _show_change(change)
    declined: dict[str, str] = {}
    deletes = [c for c in changes if c.after is None]
    if deletes and not typer.confirm(f"Delete {', '.join(c.path for c in deletes)}?"):
        declined = {c.path: "deletion declined" for c in deletes}
        changes = [c for c in changes if c.after is not None]
    if changes and not typer.confirm(f"Apply {len(changes)} file change(s)?", default=True):
        declined |= {c.path: "rejected by user" for c in changes}
        changes = []

    backup_id = apply_plan(Plan(tuple(changes), ()), root)
    workflow.finish(root, session, prepared, tuple(changes), declined)

    if backup_id:
        console.print(f"Applied {len(changes)} file(s). Undo with `wab undo`.")
    else:
        console.print("Nothing was applied.")
    if prepared.errors:
        console.print(
            f"{len(prepared.errors)} problem(s). Run `wab repair` to ask the AI to fix them."
        )


@app.command("repair")
def repair_cmd(session_name: SessionOption = DEFAULT_SESSION) -> None:
    """Copy a prompt asking the AI to fix the problems of the last apply."""
    root = Path.cwd()
    session = _session(root, session_name)
    items = repair.load_items(root)
    if not items:
        console.print("Nothing to repair")
        return
    prompt, files = repair.build_repair_prompt(items, root, load_config(root), session)
    _copy(prompt)
    session.record_turn({f.path: f.hash for f in files}, context.count_tokens(prompt))
    save_session(root, session)
    console.print(f"Repair prompt copied: {len(items)} problem(s), {len(files)} file(s)")


@app.command()
def undo() -> None:
    """Restore the files changed by the last apply."""
    paths = history.undo(Path.cwd())
    if paths is None:
        console.print("Nothing to undo")
        return
    console.print(f"Restored {len(paths)} file(s)")
    for path in paths:
        _say(f"  {path}")


@app.command("history")
def history_cmd() -> None:
    """List applied changes."""
    entries = history.read_history(Path.cwd())
    undone = {e["id"] for e in entries if e["type"] == "undo"}
    table = Table("Backup", "Time", "Files", "State")
    for entry in entries:
        if entry["type"] == "apply":
            state = "undone" if entry["id"] in undone else ""
            table.add_row(entry["id"], entry["time"], ", ".join(entry["paths"]), state)
    console.print(table)


@session_app.command("new")
def session_new(name: Annotated[str, typer.Argument()] = DEFAULT_SESSION) -> None:
    """Start a fresh session: the next build sends the full context."""
    root = Path.cwd()
    _session(root, name)
    save_session(root, Session(name=name))
    console.print(f"Session '{name}' reset")


def _session(root: Path, name: str) -> Session:
    try:
        return load_session(root, name)
    except ValueError as e:
        err_console.print(str(e))
        raise typer.Exit(1) from None


def _paths(files: list[Path] | None) -> list[str]:
    return [str(f) for f in files or []]


def _say(text: str) -> None:
    if text:
        console.print(text, markup=False, highlight=False)


def _show_change(change: FileChange) -> None:
    soft = " (soft match)" if change.soft else ""
    console.rule(f"{change.path}{soft}", characters="-")
    console.print(Syntax(change.diff or "(empty file)", "diff"))


def _paste() -> str:
    try:
        return pyperclip.paste()
    except pyperclip.PyperclipException as e:
        err_console.print(f"Cannot access the clipboard: {e}", markup=False)
        raise typer.Exit(1) from None


def _copy(text: str) -> None:
    try:
        pyperclip.copy(text)
    except pyperclip.PyperclipException as e:
        err_console.print(f"Cannot access the clipboard: {e}")
        raise typer.Exit(1) from None


def _finish(root: Path, session: Session, ctx: context.Context, prompt: str) -> None:
    tokens = context.count_tokens(prompt)
    table = Table("File", "Tokens", "Note")
    for file in [*ctx.files, *ctx.skills]:
        table.add_row(file.path, str(file.tokens), file.label)
    for path, reason in ctx.skipped:
        table.add_row(path, "", f"skipped: {reason}", style="yellow")
    console.print(table)

    _copy(prompt)
    session.record_turn({f.path: f.hash for f in ctx.files}, tokens)
    save_session(root, session)
    console.print(f"Prompt copied: {tokens} tokens (session '{session.name}', turn {session.turn})")
