import time
from dataclasses import dataclass, replace
from pathlib import Path

from textual import events
from textual.actions import SkipAction
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.markup import escape
from textual.screen import ModalScreen, Screen
from textual.widgets import (
    Footer,
    Input,
    Markdown,
    OptionList,
    Select,
    SelectionList,
    Static,
    TextArea,
)
from textual.widgets.selection_list import Selection

from webai_bridge.core import clipboard, context, history, repair, workflow
from webai_bridge.core.actions import FileEdit, Note
from webai_bridge.core.applier import FileChange, Plan, apply_plan
from webai_bridge.core.config import CONFIG_PATH, init_config, load_config
from webai_bridge.core.selectors import select_files
from webai_bridge.core.session import (
    DEFAULT_SESSION,
    Session,
    list_sessions,
    load_session,
    save_session,
)
from webai_bridge.core.templates import load_templates
from webai_bridge.core.validator import PathError, resolve_path

STEPS = ("Task", "Reply", "Apply")
QUIT_WINDOW = 2.0
THEME = "tokyo-night"
SEP = " [$text-muted]│[/] "
GAUGE = 6
NOT_BUILT = (
    "Not built yet. Press [b $secondary]Ctrl+B[/] "
    "(or [b $secondary]Esc[/], [b $secondary]b[/]) to build."
)
KEYS = (
    (
        "Everywhere",
        (
            ("Ctrl+C", "Quit (press twice)"),
            ("Esc", "Back / cancel / leave the field"),
            ("Enter", "Confirm"),
            ("Tab", "Next field"),
            ("?", "Help"),
            ("Ctrl+Shift+V", "Paste the clipboard into a field"),
        ),
    ),
    (
        "1 Task",
        (
            ("Ctrl+B / b", "Build: copy the prompt"),
            ("o", "Add a file to the context"),
            ("t", "Pick a task template"),
            ("Space", "Include / exclude the file"),
            ("u", "Undo the last apply"),
        ),
    ),
    (
        "2 Reply",
        (
            ("Ctrl+P / p", "Paste the reply from the clipboard"),
            ("v", "Type or paste the reply by hand (Ctrl+S to parse)"),
            ("m", "Remind: copy the format reminder"),
        ),
    ),
    (
        "3 Apply",
        (
            ("Space", "Select / unselect the block"),
            ("a", "Apply the selected blocks"),
            ("PgUp/PgDn", "Scroll the diff or the notes"),
            ("Tab", "Notes: open full size, Tab again goes back"),
            ("↓", "On the last block: open the notes"),
            ("r", "Repair: copy a prompt to fix bad blocks"),
        ),
    ),
    (
        "History and sessions",
        (
            ("h", "History of applies"),
            ("d", "Show diff for the selected file (on History)"),
            ("u", "Undo the newest active apply (on History)"),
            ("s", "Sessions: switch, new, refresh"),
            ("n", "New session (on Sessions)"),
            ("f", "Refresh: resend known files (on Sessions)"),
        ),
    ),
)
STATUS_STYLE = {
    "ok": ("✓", "$success"),
    "same": ("=", "$text-muted"),
    "error": ("✗", "$error"),
    "stale": ("!", "$warning"),
    "soft": ("!", "$warning"),
}


@dataclass(frozen=True)
class Row:
    status: str  # ok | same | error | stale | soft
    line: str
    detail: str | Content
    change: FileChange | None = None
    target: str = ""


def short_tokens(tokens: int) -> str:
    return f"{tokens / 1000:.1f}k" if tokens >= 1000 else str(tokens)


def key(name: str) -> str:
    return f"[b $secondary]{escape(name)}[/]"


def gauge(used: int, limit: int) -> str:
    filled = min(GAUGE, round(used / limit * GAUGE)) if limit else GAUGE
    return "▰" * filled + "▱" * (GAUGE - filled)


def status_label(status: str) -> str:
    symbol, color = STATUS_STYLE[status]
    return f"[{color}]{symbol} {status}[/]"


def steps_bar(step: int) -> str:
    parts = []
    for i, name in enumerate(STEPS):
        if i < step:
            parts.append(f"[$text-muted]✓ {i + 1} {name}[/]")
        elif i == step:
            parts.append(f"[b reverse $secondary] ● {i + 1} {name} [/]")
        else:
            parts.append(f"[$text-muted]○ {i + 1} {name}[/]")
    return " [$text-muted]──[/] ".join(parts)


def change_kind(change: FileChange) -> str:
    return "new" if change.before is None else "delete" if change.after is None else "edit"


def change_counts(change: FileChange) -> tuple[int, int]:
    diff = change.diff.splitlines()
    added = sum(1 for line in diff if line.startswith("+") and not line.startswith("+++"))
    removed = sum(1 for line in diff if line.startswith("-") and not line.startswith("---"))
    return added, removed


def diff_title(change: FileChange) -> str:
    added, removed = change_counts(change)
    return (
        f"{change_kind(change)} {escape(change.path)}  [$success]+{added}[/] [$error]-{removed}[/]"
    )


def diff_view(change: FileChange) -> Content:
    lines = []
    for line in change.diff.splitlines():
        if line.startswith(("+++", "---")):
            continue
        if line.startswith("+"):
            lines.append(Content.styled(line, "$success"))
        elif line.startswith("-"):
            lines.append(Content.styled(line, "$error"))
        elif line.startswith("@@"):
            lines.append(Content.styled(line, "$text-muted"))
        else:
            lines.append(Content(line))
    if not change.diff:
        lines.append(Content("(empty file)"))
    return Content("\n").join(lines)


def search_view(path: str, actions: list, root: Path) -> list[Content]:
    """Each SEARCH of the failed edit, every line marked by whether the file has it."""
    edits = [e for a in actions if isinstance(a, FileEdit) and a.path == path for e in a.edits]
    try:
        text = resolve_path(root, path).read_text(encoding="utf-8")
    except (PathError, OSError, UnicodeDecodeError):
        return []
    known = {line.rstrip() for line in text.splitlines()}
    found = []
    for number, edit in enumerate(edits, start=1):
        lines = edit.search.splitlines()
        missing = sum(1 for line in lines if line.strip() and line.rstrip() not in known)
        found.append((number, lines, missing))
    out = []
    for number, lines, missing in [f for f in found if f[2]] or found:
        state = f"{missing} line(s) not in the file" if missing else "every line is in the file"
        out.append(
            Content.from_markup(f"[b]SEARCH {number} of {len(edits)}[/] [$text-muted]· {state}[/]")
        )
        for line in lines:
            if not line.strip():
                out.append(Content())
            elif line.rstrip() in known:
                out.append(Content.styled(f"✓ {line}", "$text-muted"))
            else:
                out.append(Content.styled(f"✗ {line}", "$error"))
        out.append(Content())
    return out


def repair_view(item: repair.RepairItem, actions: list, root: Path) -> Content:
    todo = {
        repair.STALE: (
            "The file changed on disk after the chat saw it. "
            f"{key('r')} sends the chat its current version and asks to redo the block."
        ),
        repair.PARSE_ERROR: f"The block is malformed. {key('r')} asks the chat to resend it.",
        repair.APPLY_ERROR: f"{key('r')} sends the chat the current file and asks for a fix.",
    }
    lines = [Content.from_markup("[b]What went wrong[/]"), Content(item.message), Content()]
    if item.kind == repair.APPLY_ERROR and item.action == "file_edit" and item.path:
        lines += search_view(item.path, actions, root)
    lines += [
        Content.from_markup("[b]What to do[/]"),
        Content.from_markup(todo[item.kind]),
        Content.from_markup(
            f"Paste it into the chat, copy the reply, {key('Esc')} and press {key('p')}."
        ),
    ]
    return Content("\n").join(lines)


def block_rows(
    prepared: workflow.Prepared, soft_prepared: workflow.Prepared | None, root: Path
) -> list[Row]:
    soft = {e.action.path for e in prepared.plan.errors if e.kind == "soft_match"}
    soft_changes = {c.path: c for c in soft_prepared.plan.changes} if soft_prepared else {}
    rows = []
    for change in prepared.plan.changes:
        kind = change_kind(change)
        rows.append(
            Row("ok", f"{status_label('ok')}     {kind:<7}{escape(change.path)}", "", change)
        )
    listed = {c.path for c in prepared.plan.changes} | {i.path for i in prepared.errors}
    blocked = any(i.path is None and i.kind != repair.PARSE_ERROR for i in prepared.errors)
    for action in [] if blocked else prepared.parsed.actions:
        if not isinstance(action, Note) and action.path not in listed:
            detail = f"{escape(action.path)}\nThe file already has this content. Nothing to apply."
            line = f"{status_label('same')}   -      {escape(action.path)}"
            rows.append(Row("same", line, detail, target=escape(action.path)))
    for item in prepared.errors:
        if item.kind == repair.STALE:
            status = "stale"
        elif item.path in soft:
            status = "soft"
        else:
            status = "error"
        action = (item.action or "").removeprefix("file_") or "-"
        path = item.path or "(reply)"
        change = soft_changes.get(path) if status == "soft" else None
        if change:
            detail = (
                "soft: matches only when trailing whitespace is ignored.\n"
                "Check the diff, Space selects it, or r asks the chat to fix it."
            )
            detail = f"{action} {escape(path)}\n{detail}"
        else:
            detail = repair_view(item, prepared.parsed.actions, root)
        pad = " " * (7 - len(status))
        line = f"{status_label(status)}{pad}{action:<7}{escape(path)}"
        rows.append(Row(status, line, detail, change, f"{action} {escape(path)}"))
    return rows


class WabScreen(Screen):
    def hint(self, text: str, error: bool = False) -> None:
        widget = self.query_one("#hint", Static)
        widget.update(f"{'✗' if error else '>'} {text}")
        widget.set_class(error, "error")

    def copy(self, text: str, key: str) -> bool:
        try:
            clipboard.copy(text)
        except clipboard.ClipboardError as e:
            self.hint(f"{e}. Install wl-clipboard or xclip and press {key} again.", error=True)
            return False
        return True


class HelpScreen(ModalScreen):
    BINDINGS = [Binding("escape", "dismiss", "Back")]

    def compose(self) -> ComposeResult:
        lines = []
        for group, keys in KEYS:
            lines += [f"[b]{group}[/]", *(f"  {key(f'{k:<14}')}{label}" for k, label in keys), ""]
        cycle = "Cycle: 1 Task (build prompt) ── 2 Reply (paste answer) ── 3 Apply"
        scroll = VerticalScroll(id="help-scroll", classes="card")
        scroll.border_title = "Keys"
        scroll.border_subtitle = f"{key('Esc')} back"
        with scroll:
            yield Static("\n".join([*lines, f"[$text-muted]{cycle}[/]"]), id="help")
        yield Footer()


class ConfirmScreen(ModalScreen[bool]):
    BINDINGS = [
        Binding("enter", "answer(True)", "Confirm"),
        Binding("escape", "answer(False)", "Cancel"),
    ]

    def __init__(self, question: str, details: str, danger: bool = False) -> None:
        super().__init__()
        self.question = question
        self.details = details
        self.danger = danger

    def compose(self) -> ComposeResult:
        dialog = Vertical(id="dialog", classes="card")
        dialog.border_title = "! Confirm" if self.danger else "Confirm"
        dialog.set_class(self.danger, "danger")
        with dialog:
            yield Static(f"[b]{escape(self.question)}[/]\n\n{escape(self.details)}", id="confirm")
            with Horizontal(id="choices"):
                yield Static("[b]Enter[/]  Yes", id="yes")
                yield Static("[b]Esc[/]  No", id="no")
        yield Footer()

    def on_click(self, event: events.Click) -> None:
        if event.widget is not None and event.widget.id in ("yes", "no"):
            self.dismiss(event.widget.id == "yes")

    def action_answer(self, answer: bool) -> None:
        self.dismiss(answer)


class AddFileScreen(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]
    LIMIT = 200

    def __init__(self, paths: list[str]) -> None:
        super().__init__()
        self.paths = paths

    def compose(self) -> ComposeResult:
        picker = Vertical(id="picker", classes="card")
        picker.border_title = "Add file"
        picker.border_subtitle = f"{key('Enter')} add · {key('↓')} list · {key('Esc')} cancel"
        with picker:
            yield Static("Type to filter, Enter to add, Down to the list.")
            yield Input(placeholder="path", id="filter")
            yield OptionList(id="matches")
            yield Static("", id="count")
        yield Footer()

    def on_mount(self) -> None:
        self._show("")

    def on_input_changed(self, event: Input.Changed) -> None:
        self._show(event.value)

    def on_input_submitted(self) -> None:
        matches = self.query_one("#matches", OptionList)
        if matches.option_count:
            index = matches.highlighted or 0
            self.dismiss(str(matches.get_option_at_index(index).prompt))

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(str(event.option.prompt))

    def on_key(self, event) -> None:
        if event.key == "down" and self.focused is self.query_one("#filter"):
            self.query_one("#matches").focus()
            event.stop()

    def _show(self, query: str) -> None:
        found = [p for p in self.paths if query.lower() in p.lower()]
        matches = self.query_one("#matches", OptionList)
        matches.clear_options()
        matches.add_options(found[: self.LIMIT])
        if found:
            matches.highlighted = 0
        shown = min(len(found), self.LIMIT)
        if found:
            text = f"{shown}/{len(found)} files"
        elif self.paths:
            text = "No files match. Change the filter or press Esc."
        else:
            text = "All project files are already in the context. Esc to go back."
        self.query_one("#count", Static).update(text)


class MainScreen(WabScreen):
    BINDINGS = [
        Binding("ctrl+b", "build", "Build", priority=True, show=False),
        Binding("ctrl+p", "paste", "Paste", priority=True, show=False),
        Binding("b", "build", "Build"),
        Binding("p", "paste", "Paste"),
        Binding("v", "type_reply", "By hand", show=False),
        Binding("m", "remind", "Remind", show=False),
        Binding("o", "add_file", "Add file", show=False),
        Binding("t", "template", "Template", show=False),
        Binding("u", "undo", "Undo"),
        Binding("h", "history", "History"),
        Binding("s", "sessions", "Sessions"),
        Binding("escape", "leave_field", "Leave field", show=False),
        Binding("i", "init", "Init"),
    ]

    def __init__(self, root: Path, session_name: str) -> None:
        super().__init__()
        self.root = root
        self.session_name = session_name
        self.step = 0
        self.tokens: dict[str, int] = {}
        self.added: list[str] = []
        self.templates = load_templates()

    @property
    def ready(self) -> bool:
        return (self.root / CONFIG_PATH).exists()

    def compose(self) -> ComposeResult:
        yield Static(id="status")
        yield Static(self._steps(), id="steps")
        if self.ready:
            with Horizontal(id="body"):
                side = Vertical(id="side", classes="card")
                side.border_title = "Context"
                side.border_subtitle = f"{key('o')} add · {key('space')} toggle"
                with side:
                    yield SelectionList(id="files")
                with Vertical(id="panel"):
                    task = Vertical(id="task-card", classes="card")
                    task.border_title = "Task"
                    task.border_subtitle = (
                        f"{key('Ctrl+B')} build · {key('t')} template · {key('Esc')} leave"
                    )
                    with task:
                        yield Select(
                            [(name, name) for name in self.templates],
                            prompt="Template (t)",
                            id="template",
                            compact=True,
                        )
                        yield TextArea(
                            id="task",
                            compact=True,
                            placeholder="What should the AI do? Describe the task here.",
                        )
                    prompt = Static(NOT_BUILT, id="prompt", classes="card")
                    prompt.border_title = "Prompt"
                    prompt.border_subtitle = (
                        f"{key('Ctrl+P')}/{key('p')} paste · {key('v')} by hand · {key('m')} remind"
                    )
                    yield prompt
        else:
            with Vertical(id="empty-wrap"):
                empty = Static(
                    f"No {escape(str(CONFIG_PATH))} in {escape(str(self.root))}.\n"
                    "This folder is not a WebAI Bridge project yet.\n"
                    f"Press {key('i')} to initialize it here.",
                    id="empty",
                    classes="card",
                )
                empty.border_title = "! Not initialized"
                yield empty
        yield Static(id="hint")
        yield Footer()

    def on_mount(self) -> None:
        if not self.ready:
            self.hint(f"Not initialized. Press {key('i')} to initialize, {key('Ctrl+C')} to quit.")
            self._update_status()
            return
        self._load_files()
        self.query_one("#task").focus()
        self.hint(
            f"Type the task, then {key('Ctrl+B')} builds the prompt "
            f"(or {key('Esc')}, {key('b')})."
        )

    def check_action(self, action: str, parameters: tuple) -> bool:
        if action == "init":
            return not self.ready
        if action in (
            "build",
            "add_file",
            "template",
            "paste",
            "type_reply",
            "remind",
            "undo",
            "history",
            "sessions",
        ):
            return self.ready
        return True

    def action_paste(self) -> None:
        try:
            text = clipboard.paste()
        except clipboard.ClipboardError as e:
            self._ask_reply(f"{e}.")
            return
        if not text.strip():
            self.hint("Clipboard is empty. Copy the reply in the chat, then press p.", error=True)
            return
        self._open_reply(text)

    def action_type_reply(self) -> None:
        self._ask_reply("Reply by hand.")

    def action_remind(self) -> None:
        session = load_session(self.root, self.session_name)
        if self.copy(context.build_reminder(session), "m"):
            self.hint("Format reminder copied. Paste it into the chat.")

    def _ask_reply(self, reason: str) -> None:
        def done(text: str | None) -> None:
            if text and text.strip():
                self._open_reply(text)

        self.app.push_screen(PasteScreen(reason), done)

    def _open_reply(self, text: str) -> None:
        self.step = 1
        self.query_one("#steps", Static).update(self._steps())
        self.hint(f"Reply parsed. {key('p')} pastes a new one.")

        def done(applied: bool | None) -> None:
            if applied:
                self._reset(f"Applied. Type the next task, or {key('u')} to undo.", clear_task=True)

        self.app.push_screen(ReplyScreen(self.root, self.session_name, text), done)

    def action_undo(self) -> None:
        entry = history.last_apply(self.root)
        if entry is None:
            self.hint("Nothing to undo.")
            return
        files = "\n".join(f"  {path}" for path in entry["paths"])
        details = f"Applied {entry['time']}. Restores these files:\n{files}"

        def done(yes: bool | None) -> None:
            if yes:
                paths = history.undo(self.root) or []
                self._reset(f"Restored {len(paths)} file(s).")

        self.app.push_screen(ConfirmScreen("Undo the last apply?", details, danger=True), done)

    def action_history(self) -> None:
        def done(undo: bool | None) -> None:
            if undo:
                self.action_undo()

        self.app.push_screen(HistoryScreen(self.root), done)

    def action_sessions(self) -> None:
        def done(name: str | None) -> None:
            if name:
                self.session_name = name
                self.app.session_name = name
                self._update_status()
                self.hint(f"Session '{name}'. Its next prompt goes to that chat.")
            else:
                self._update_status()

        self.app.push_screen(SessionsScreen(self.root, self.session_name), done)

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        if event.text_area.id == "task" and self.step != 0:
            self.step = 0
            self.query_one("#steps", Static).update(self._steps())
            self.query_one("#prompt", Static).update(NOT_BUILT)

    def _reset(self, message: str, clear_task: bool = False) -> None:
        self.step = 0
        self.query_one("#steps", Static).update(self._steps())
        self.query_one("#prompt", Static).update(NOT_BUILT)
        if clear_task:
            self.query_one("#task", TextArea).text = ""
        files = self.query_one("#files", SelectionList)
        files.clear_options()
        self.tokens.clear()
        added, self.added = self.added, []
        self._load_files()
        for path in added:
            if (self.root / path).is_file():
                self._add(path, manual=True)
        self.set_focus(None)
        self.hint(message)

    def action_init(self) -> None:
        def done(yes: bool | None) -> None:
            if yes:
                init_config(self.root)
                self.app.switch_screen(MainScreen(self.root, self.session_name))

        details = f"Creates {CONFIG_PATH} in {self.root}."
        self.app.push_screen(ConfirmScreen("Initialize this project?", details), done)

    def action_leave_field(self) -> None:
        self.set_focus(None)
        self.hint(
            f"{key('b')} build  {key('o')} add file  {key('t')} template  "
            f"{key('v')} reply by hand  {key('m')} format reminder"
        )

    def action_template(self) -> None:
        self.query_one("#template", Select).focus()
        self.hint(f"{key('Up/Down')} to pick a template, {key('Enter')} to use it.")

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.value is Select.BLANK:
            return
        task = self.query_one("#task", TextArea)
        if task.text.strip() and task.text not in self.templates.values():
            self.hint("Task is not empty: clear it to use a template.", error=True)
            return
        task.text = self.templates[str(event.value)]
        task.focus()
        task.move_cursor(task.document.end)
        self.hint(
            f"Fill in the template. {key('Esc')} leaves the field, "
            f"then {key('b')} builds the prompt."
        )

    def action_add_file(self) -> None:
        known = set(self.tokens)
        paths = [
            p for p in context.project_files(self.root, self._config().safety) if p not in known
        ]

        def done(path: str | None) -> None:
            if path and self._add(path, manual=True):
                self.hint(f"Added {path}.")

        self.app.push_screen(AddFileScreen(paths), done)

    def on_selection_list_selected_changed(self) -> None:
        self._update_status()

    def action_build(self) -> None:
        task = self.query_one("#task", TextArea).text.strip()
        if not task:
            self.hint("Task is empty. Type what the AI should do, then press Ctrl+B.", error=True)
            self.query_one("#task").focus()
            return
        files = self.query_one("#files", SelectionList)
        excluded = set(self.tokens) - set(files.selected)
        manual = [p for p in self.added if p not in excluded]
        session = load_session(self.root, self.session_name)
        ctx = context.build_context(self.root, self._config(), session, manual)
        ctx = replace(ctx, files=tuple(f for f in ctx.files if f.path not in excluded))
        prompt = context.build_prompt(ctx, session, task)
        try:
            clipboard.copy(prompt)
        except clipboard.ClipboardError as e:
            self.hint(f"{e}. Install wl-clipboard or xclip and press b again.", error=True)
            return
        tokens = context.record_prompt(self.root, session, ctx, prompt)
        self.step = 1
        self.query_one("#steps", Static).update(self._steps())
        self.set_focus(None)
        self._update_status()
        skipped = f" Skipped {len(ctx.skipped)} file(s)." if ctx.skipped else ""
        self.hint(
            f"Prompt copied: {len(ctx.files)} file(s), {short_tokens(tokens)} tokens.{skipped} "
            f"Paste it into the chat, copy the reply, press {key('p')}."
        )
        skipped = f" · skipped {len(ctx.skipped)}" if ctx.skipped else ""
        self.query_one("#prompt", Static).update(
            f"[$success]✓ Copied[/] {time.strftime('%H:%M')} · {len(ctx.files)} file(s) · "
            f"{short_tokens(tokens)} tokens{skipped}\n"
            f"Paste it into the chat, copy the reply, press {key('p')}."
        )

    def _config(self):
        return load_config(self.root)

    def _load_files(self) -> None:
        config = self._config()
        options = []
        for path in select_files(config.context.selectors, self.root, []):
            option = self._option(path, config.safety)
            if option:
                options.append(option)
        self.query_one("#files", SelectionList).add_options(options)
        self._update_status()

    def _add(self, path: str, manual: bool) -> bool:
        option = self._option(path, self._config().safety)
        if not option:
            return False
        if manual:
            self.added.append(path)
        self.query_one("#files", SelectionList).add_option(option)
        self._update_status()
        return True

    def _option(self, path: str, safety) -> Selection | None:
        try:
            file = context.load_file(self.root, path, safety)
        except ValueError as e:
            self.hint(f"Cannot add {path}: {e}.", error=True)
            return None
        self.tokens[path] = file.tokens
        prompt = Content.from_markup(f"{escape(path)}  [$text-muted]{short_tokens(file.tokens)}[/]")
        return Selection(prompt, path, True)

    def _update_status(self) -> None:
        session = load_session(self.root, self.session_name)
        limit = self._config().context.max_tokens
        parts = ["[b $secondary]WebAI Bridge[/]", f"session: {escape(session.name)}"]
        parts.append(f"turn {session.turn}")
        if self.ready:
            selected = self.query_one("#files", SelectionList).selected
            used = sum(self.tokens[p] for p in selected)
            context_text = (
                f"context ~{short_tokens(used)}/{short_tokens(limit)} {gauge(used, limit)}"
            )
            if used > limit:
                context_text = f"[b $error]{context_text} over limit[/]"
            parts.append(context_text)
            self.query_one(
                "#side"
            ).border_title = f"Context · {len(selected)}/{len(self.tokens)} files"
        self.query_one("#status", Static).update(SEP.join(parts))

    def _steps(self) -> str:
        return steps_bar(self.step)


class PasteScreen(ModalScreen[str | None]):
    BINDINGS = [
        Binding("ctrl+s", "submit", "Parse"),
        Binding("escape", "dismiss(None)", "Cancel"),
    ]

    def __init__(self, reason: str) -> None:
        super().__init__()
        self.reason = reason

    def compose(self) -> ComposeResult:
        picker = Vertical(id="picker", classes="card")
        picker.border_title = "Reply by hand"
        picker.border_subtitle = f"{key('Ctrl+S')} parse · {key('Esc')} cancel"
        with picker:
            yield Static(
                f"{escape(self.reason)}\nPaste the reply below "
                f"({key('Ctrl+Shift+V')}), then {key('Ctrl+S')}."
            )
            yield TextArea(id="reply", compact=True)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#reply").focus()

    def action_submit(self) -> None:
        self.dismiss(self.query_one("#reply", TextArea).text)


class ReplyScreen(WabScreen):
    BINDINGS = [
        Binding("escape", "back", "Back"),
        Binding("a", "apply", "Apply"),
        Binding("r", "repair", "Repair"),
        Binding("m", "remind", "Remind"),
        Binding("tab", "notes", "Notes"),
        Binding("down", "down", "Down", show=False, priority=True),
        Binding("pagedown", "scroll_diff(1)", "Diff down", show=False),
        Binding("pageup", "scroll_diff(-1)", "Diff up", show=False),
    ]

    def __init__(self, root: Path, session_name: str, text: str) -> None:
        super().__init__()
        self.root = root
        self.session_name = session_name
        config = load_config(root)
        session = load_session(root, session_name)
        self.prepared = workflow.prepare(text, root, config, session)
        self.soft_prepared = None
        if any(e.kind == "soft_match" for e in self.prepared.plan.errors):
            self.soft_prepared = workflow.prepare(text, root, config, session, allow_soft=True)
        parsed = self.prepared.parsed
        self.empty = not parsed.actions and not parsed.errors
        self.rows = [] if self.empty else block_rows(self.prepared, self.soft_prepared, root)
        self.other = [t for t in [*self.prepared.notes, parsed.rest_text.strip()] if t]
        self.applied = False

    def compose(self) -> ComposeResult:
        parsed = self.prepared.parsed
        yield Static(self._summary(), id="status")
        yield Static(steps_bar(2), id="steps")
        if not parsed.complete and not self.empty:
            yield Static(
                "! Reply is cut off: the last block may be incomplete. "
                f"Press {key('r')} to ask for the rest.",
                id="banner",
            )
        with Horizontal(id="body"):
            with Vertical(id="left"):
                blocks = SelectionList(
                    *[
                        Selection(Content.from_markup(row.line), i, row.status == "ok")
                        for i, row in enumerate(self.rows)
                    ],
                    id="blocks",
                    classes="card",
                )
                blocks.border_title = f"Blocks · {len(self.rows)}"
                blocks.border_subtitle = (
                    f"{key('space')} select · {key('a')} apply · {key('r')} repair"
                )
                yield blocks
                notes = Vertical(id="other", classes="card")
                notes.border_title = f"Notes · {len(self.other)}"
                notes.border_subtitle = f"{key('Tab')} open"
                notes.set_class(not self.other, "empty")
                with notes:
                    yield Static(
                        "\n\n".join(self.other) or "Nothing outside the blocks.",
                        id="other-text",
                        markup=False,
                    )
            diff = VerticalScroll(id="diff", classes="card")
            diff.border_title = "No blocks" if self.empty else "Diff"
            with diff:
                yield Static("[b]r[/]  Copy repair prompt", id="repair")
                yield Static(id="info", classes="card")
                yield Static(id="detail")
            viewer = VerticalScroll(id="notes-view", classes="card")
            viewer.border_title = f"Notes and other text · {len(self.other)}"
            viewer.border_subtitle = f"{key('↑↓ PgUp/PgDn')} scroll · {key('Tab')} back"
            with viewer:
                yield Markdown(
                    "\n\n---\n\n".join(self.other) or "_Nothing outside the blocks._",
                    id="notes-md",
                )
        yield Static(id="hint")
        yield Footer()

    def on_mount(self) -> None:
        blocks = self.query_one("#blocks", SelectionList)
        for widget_id in ("#info", "#repair", "#notes-view"):
            self.query_one(widget_id).display = False
        if self.empty:
            self.query_one("#detail", Static).update(
                "No blocks found.\nThe chat may have forgotten the format:\n"
                f"press {key('m')} to copy a reminder, paste it into the chat and ask again.\n\n"
                f"{key('Tab')} shows the whole reply."
            )
        else:
            blocks.highlighted = 0
            blocks.focus()
        self._block_hint()

    def _block_hint(self) -> None:
        if self.empty:
            self.hint(f"No blocks found. {key('m')} copies a format reminder.", error=True)
        elif self.prepared.errors:
            self.hint(
                f"{key('Space')} selects, {key('a')} applies. "
                f"Problems: {key('r')} copies a repair prompt."
            )
        else:
            self.hint(
                f"{key('Up/Down')} to review, {key('Space')} selects, "
                f"{key('a')} applies the selected blocks."
            )

    def check_action(self, action: str, parameters: tuple) -> bool:
        if action == "repair":
            return bool(self.prepared.errors) and not self.empty
        if action == "apply":
            return not self.applied and any(row.change for row in self.rows)
        return True

    def on_selection_list_selection_highlighted(
        self, event: SelectionList.SelectionHighlighted
    ) -> None:
        row = self.rows[event.selection_index]
        position = f"{event.selection_index + 1}/{len(self.rows)}"
        repairable = row.change is None and row.status != "same"
        info = self.query_one("#info", Static)
        info.display = bool(row.detail) and not repairable
        info.set_classes(["card", row.status])
        info.border_title = status_label(row.status)
        info.update(row.detail)
        self.query_one("#repair").display = repairable
        diff = self.query_one("#diff", VerticalScroll)
        diff.set_class(repairable, "problem")
        if row.change:
            diff.border_title = diff_title(row.change)
            diff.border_subtitle = f"{position} · {key('PgUp/PgDn')} scroll"
            body = diff_view(row.change)
        else:
            diff.border_title = f"{status_label(row.status)} · {row.target}"
            diff.border_subtitle = position
            body = row.detail if repairable else ""
        self.query_one("#detail", Static).update(body)
        diff.scroll_home(animate=False)

    def on_selection_list_selection_toggled(self, event: SelectionList.SelectionToggled) -> None:
        row = self.rows[event.selection_index]
        if self.applied:
            blocks = event.selection_list
            if event.selection.value in blocks.selected:
                blocks.deselect(event.selection)
            else:
                blocks.select(event.selection)
            self.hint(f"Already applied. {key('Esc')} goes back to a new task.")
        elif row.change is None:
            event.selection_list.deselect(event.selection)
            if row.status == "same":
                self.hint("Nothing to apply: the file already has this content.")
            else:
                self.hint(
                    f"This block cannot be applied. {key('r')} copies a repair prompt.",
                    error=True,
                )

    @property
    def notes_open(self) -> bool:
        return self.query_one("#notes-view").display

    def action_notes(self) -> None:
        self._show_notes(not self.notes_open)

    def action_down(self) -> None:
        blocks = self.query_one("#blocks", SelectionList)
        last = blocks.highlighted is None or blocks.highlighted >= blocks.option_count - 1
        if self.focused is not blocks or not last:
            raise SkipAction()
        self._show_notes(True)

    def _show_notes(self, show: bool) -> None:
        viewer = self.query_one("#notes-view", VerticalScroll)
        viewer.display = show
        self.query_one("#diff").display = not show
        self.query_one("#other").set_class(show, "open")
        if show:
            viewer.scroll_home(animate=False)
            viewer.focus()
            self.hint(
                f"{key('↑↓')} or {key('PgUp/PgDn')} scroll the notes. "
                f"{key('Tab')} goes back to the blocks."
            )
        else:
            self.query_one("#blocks").focus()
            self._block_hint()

    def on_descendant_focus(self, event: events.DescendantFocus) -> None:
        if event.widget.id == "blocks" and self.notes_open:
            self._show_notes(False)

    def on_click(self, event: events.Click) -> None:
        if event.widget is None:
            return
        if event.widget.id == "repair":
            self.action_repair()
        elif self.query_one("#other") in (event.widget, *event.widget.ancestors):
            self._show_notes(True)

    def action_back(self) -> None:
        if self.notes_open:
            self._show_notes(False)
        else:
            self.dismiss(self.applied)

    def action_scroll_diff(self, direction: int) -> None:
        target = "#notes-view" if self.notes_open else "#diff"
        diff = self.query_one(target, VerticalScroll)
        if direction > 0:
            diff.scroll_page_down(animate=False)
        else:
            diff.scroll_page_up(animate=False)

    def action_apply(self) -> None:
        blocks = self.query_one("#blocks", SelectionList)
        chosen = [self.rows[i] for i in sorted(blocks.selected)]
        if not chosen:
            self.hint("Nothing selected. Space selects a block, then a applies.", error=True)
            return
        lines = []
        for row in chosen:
            change = row.change
            added, removed = change_counts(change)
            kind = change_kind(change)
            label = "DELETE" if kind == "delete" else kind
            soft = "  (soft match)" if row.status == "soft" else ""
            lines.append(f"  {label:<7}{change.path}  +{added} -{removed}{soft}")
        details = "\n".join([*lines, "", "A backup is made first."])
        deletes = any(change_kind(row.change) == "delete" for row in chosen)

        def done(yes: bool | None) -> None:
            if yes:
                self._apply(chosen)

        question = f"Apply {len(chosen)} change(s)?"
        self.app.push_screen(ConfirmScreen(question, details, danger=deletes), done)

    def _apply(self, chosen: list[Row]) -> None:
        by_path = {row.change.path: row.change for row in chosen if row.status == "ok"}
        # a soft change already contains every edit of its file, so it replaces the ok one
        by_path |= {row.change.path: row.change for row in chosen if row.status == "soft"}
        changes = tuple(by_path.values())
        soft = self.soft_prepared and any(row.status == "soft" for row in chosen)
        prepared = self.soft_prepared if soft else self.prepared
        declined = {
            row.change.path: "rejected by user"
            for row in self.rows
            if row.change and row not in chosen
        }
        backup_id = apply_plan(Plan(changes, ()), self.root)
        session = load_session(self.root, self.session_name)
        workflow.finish(self.root, session, prepared, changes, declined)
        self.applied = True
        problems = sum(1 for row in self.rows if row.change is None and row.status != "same")
        summary = f"Applied {len(changes)}, skipped {len(declined)}, problems {problems}"
        self.query_one("#status", Static).update(f"[b $secondary]Reply[/]{SEP}{summary}")
        backup = f" Backup {backup_id}." if backup_id else ""
        self.hint(
            f"{summary}.{backup} {key('Up/Down')} reviews diffs, {key('Esc')} goes to a new task."
        )
        self.refresh_bindings()

    def action_repair(self) -> None:
        session = load_session(self.root, self.session_name)
        items = self.prepared.errors
        prompt, files = repair.build_repair_prompt(
            items, self.root, load_config(self.root), session
        )
        if self.copy(prompt, "r"):
            session.record_turn({f.path: f.hash for f in files}, context.count_tokens(prompt))
            save_session(self.root, session)
            self.hint(
                f"Repair prompt copied: {len(items)} problem(s). "
                f"Paste it into the chat, copy the reply, {key('Esc')} and press {key('p')}."
            )

    def action_remind(self) -> None:
        session = load_session(self.root, self.session_name)
        if self.copy(context.build_reminder(session), "m"):
            self.hint("Format reminder copied. Paste it into the chat and ask again.")

    def _summary(self) -> str:
        ok = sum(1 for row in self.rows if row.status in ("ok", "same"))
        problems = len(self.rows) - ok
        attention = f"[$warning]{problems} need attention[/]" if problems else "0 need attention"
        return SEP.join(
            ["[b $secondary]Reply[/]", f"{len(self.rows)} block(s)", f"{ok} ok", attention]
        )


class HistoryScreen(WabScreen):
    BINDINGS = [
        Binding("escape", "back", "Back"),
        Binding("d", "diff", "Diff"),
        Binding("u", "dismiss(True)", "Undo last"),
        Binding("pagedown", "scroll_diff(1)", "Diff down", show=False),
        Binding("pageup", "scroll_diff(-1)", "Diff up", show=False),
    ]

    def __init__(self, root: Path) -> None:
        super().__init__()
        self.root = root
        entries = history.read_history(root)
        undone = {e["id"] for e in entries if e["type"] == "undo"}
        self.entries = [e for e in reversed(entries) if e["type"] == "apply"]
        self.states = ["undone" if e["id"] in undone else "active" for e in self.entries]
        self.changes: list[FileChange] = []
        self.exact = True

    def compose(self) -> ComposeResult:
        yield Static(
            SEP.join(["[b $secondary]History[/]", f"{len(self.entries)} apply(s)", "newest first"]),
            id="status",
        )
        lines = [
            f"{e['time']}  {'✓' if state == 'active' else '↺'} {state:<7}{len(e['paths'])} file(s)"
            for e, state in zip(self.entries, self.states, strict=True)
        ]
        with Horizontal(id="body"):
            entries = OptionList(*lines, id="entries", classes="card")
            entries.border_title = "Applies"
            entries.border_subtitle = f"{key('u')} undo last · {key('Esc')} back"
            yield entries
            with Vertical(id="right"):
                yield Static(id="detail")
                files = OptionList(id="files", classes="card")
                files.border_title = "Files"
                files.border_subtitle = f"{key('d')} diff"
                yield files
                diff = VerticalScroll(id="diff", classes="card")
                with diff:
                    yield Static(id="diff-text")
        yield Static(id="hint")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#diff").display = False
        if not self.entries:
            self.query_one("#files").display = False
            self.query_one("#detail", Static).update("No applies yet.\nApply a reply first.")
            self.hint(f"{key('Esc')} goes back.")
            return
        entries = self.query_one("#entries", OptionList)
        entries.highlighted = 0
        entries.focus()
        self._list_hint()

    def _list_hint(self) -> None:
        self.hint(
            f"{key('Up/Down')} to review, {key('Tab')} to the files, {key('d')} shows a diff. "
            f"{key('u')} undoes the newest active apply."
        )

    @property
    def diff_open(self) -> bool:
        return self.query_one("#diff").display

    def check_action(self, action: str, parameters: tuple) -> bool:
        if action == "dismiss" and parameters == (True,):
            return history.last_apply(self.root) is not None
        if action == "diff":
            return bool(self.changes)
        return True

    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        if event.option_list.id == "files":
            if self.diff_open:
                self._show_diff(True)
            return
        entry = self.entries[event.option_index]
        state = self.states[event.option_index]
        files, self.exact = history.recorded_changes(self.root, entry["id"])
        self.changes = [
            FileChange(path, self.root / path, before, after) for path, before, after in files
        ]
        approx = (
            "" if self.exact else "\n[$warning]old backup: diffs compare with the current files[/]"
        )
        self.query_one(
            "#entries"
        ).border_subtitle = f"{event.option_index + 1}/{len(self.entries)} · {key('u')} undo last"
        self.query_one("#detail", Static).update(
            f"{entry['time']}  {state}  [$text-muted]backup {entry['id']}[/]{approx}"
        )
        file_list = self.query_one("#files", OptionList)
        file_list.set_options(Content.from_markup(diff_title(c)) for c in self.changes)
        file_list.highlighted = 0
        self._show_diff(False)
        self.refresh_bindings()

    def action_diff(self) -> None:
        self._show_diff(not self.diff_open)

    def _show_diff(self, show: bool) -> None:
        diff = self.query_one("#diff", VerticalScroll)
        diff.display = show
        files = self.query_one("#files", OptionList)
        if not show:
            self._list_hint()
            return
        index = files.highlighted or 0
        change = self.changes[index]
        diff.border_title = diff_title(change)
        approx = "" if self.exact else " · vs current file"
        diff.border_subtitle = (
            f"{index + 1}/{len(self.changes)}{approx} · {key('PgUp/PgDn')} scroll · "
            f"{key('d')} close"
        )
        self.query_one("#diff-text", Static).update(diff_view(change))
        diff.scroll_home(animate=False)
        self.hint(
            f"{key('Up/Down')} next file, {key('PgUp/PgDn')} scroll, "
            f"{key('d')} or {key('Esc')} closes."
        )

    def action_scroll_diff(self, direction: int) -> None:
        diff = self.query_one("#diff", VerticalScroll)
        if direction > 0:
            diff.scroll_page_down(animate=False)
        else:
            diff.scroll_page_up(animate=False)

    def action_back(self) -> None:
        if self.diff_open:
            self._show_diff(False)
        else:
            self.dismiss(False)


class SessionsScreen(WabScreen):
    BINDINGS = [
        Binding("escape", "back", "Back"),
        Binding("n", "new", "New"),
        Binding("f", "refresh", "Refresh"),
    ]

    HINT = (
        f"{key('Enter')} switches. {key('n')} new session, "
        f"{key('f')} resends the files this chat knows."
    )

    def __init__(self, root: Path, current: str) -> None:
        super().__init__()
        self.root = root
        self.current = current
        self.names = list(dict.fromkeys([current, *list_sessions(root)]))

    def compose(self) -> ComposeResult:
        yield Static(SEP.join(["[b $secondary]Sessions[/]", "one per open chat"]), id="status")
        sessions = OptionList(*[self._line(name) for name in self.names], id="sessions")
        sessions.add_class("card")
        sessions.border_title = f"Sessions · {len(self.names)}"
        sessions.border_subtitle = (
            f"{key('Enter')} switch · {key('n')} new · {key('f')} refresh · {key('Esc')} back"
        )
        yield sessions
        yield Input(placeholder="new session name, Enter to create", id="new-name")
        yield Static(id="hint")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#new-name").display = False
        sessions = self.query_one("#sessions", OptionList)
        sessions.highlighted = 0
        sessions.focus()
        self.hint(self.HINT)

    def _line(self, name: str) -> str:
        session = load_session(self.root, name)
        mark = "●" if name == self.current else " "
        current = "  (current)" if name == self.current else ""
        return f"{mark} {name:<16} turn {session.turn:<4} ~{short_tokens(session.tokens)}{current}"

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.names[event.option_index])

    def action_back(self) -> None:
        field = self.query_one("#new-name", Input)
        if field.display:
            field.display = False
            self.query_one("#sessions").focus()
            self.hint(self.HINT)
        else:
            self.dismiss(None)

    def action_new(self) -> None:
        field = self.query_one("#new-name", Input)
        field.display = True
        field.value = ""
        field.focus()
        self.hint(
            f"Type a name (letters, digits, . _ -), {key('Enter')} creates it, "
            f"{key('Esc')} cancels."
        )

    def on_input_submitted(self, event: Input.Submitted) -> None:
        name = event.value.strip()
        try:
            load_session(self.root, name)
        except ValueError:
            self.hint(f"'{name}' is not a valid name: use letters, digits, . _ -", error=True)
            return

        def create(yes: bool | None = True) -> None:
            if yes:
                save_session(self.root, Session(name=name))
                self.dismiss(name)

        if name in list_sessions(self.root):
            details = f"Session '{name}' exists. Its next prompt will send the full context."
            question = f"Reset session '{name}'?"
            self.app.push_screen(ConfirmScreen(question, details, danger=True), create)
        else:
            create()

    def action_refresh(self) -> None:
        session = load_session(self.root, self.current)
        if not session.files:
            self.hint("This chat has not seen any files yet. Nothing to refresh.", error=True)
            return
        config = load_config(self.root)
        ctx = context.refresh_context(self.root, config, session, [])
        prompt = context.build_refresh_prompt(ctx, session)
        if self.copy(prompt, "f"):
            session.changes.clear()
            tokens = context.record_prompt(self.root, session, ctx, prompt)
            self.hint(
                f"Refresh copied: {len(ctx.files)} file(s), {short_tokens(tokens)} tokens. "
                "Paste it into the chat."
            )


class WabApp(App):
    CSS_PATH = "app.tcss"
    TITLE = "WebAI Bridge"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS = [
        Binding("ctrl+c", "request_quit", "Quit", priority=True),
        Binding("question_mark", "help", "Help"),
        Binding("ctrl+shift+v", "paste_into_field", "Paste", show=False, priority=True),
    ]

    def __init__(self, root: Path, session_name: str = DEFAULT_SESSION) -> None:
        super().__init__()
        self.root = root
        self.session_name = session_name
        self.quit_pressed = 0.0

    def on_mount(self) -> None:
        self.theme = THEME
        self.push_screen(MainScreen(self.root, self.session_name))

    def action_request_quit(self) -> None:
        now = time.monotonic()
        if now - self.quit_pressed < QUIT_WINDOW:
            self.exit()
            return
        self.quit_pressed = now
        self.notify("Press Ctrl+C again to quit.", timeout=QUIT_WINDOW)

    def action_paste_into_field(self) -> None:
        field = self.focused
        if not isinstance(field, (TextArea, Input)):
            return
        try:
            text = clipboard.paste()
        except clipboard.ClipboardError as e:
            self.notify(f"{e}. Install wl-clipboard or xclip.", severity="error")
            return
        if isinstance(field, TextArea):
            field.insert(text)
        else:
            field.insert_text_at_cursor(text)

    def action_help(self) -> None:
        if not isinstance(self.screen, HelpScreen):
            self.push_screen(HelpScreen())


def main() -> None:
    WabApp(Path.cwd()).run()
