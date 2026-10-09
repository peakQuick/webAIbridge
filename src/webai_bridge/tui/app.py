from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.screen import ModalScreen, Screen
from textual.widgets import Footer, Static

from webai_bridge.core.config import CONFIG_PATH, load_config
from webai_bridge.core.session import DEFAULT_SESSION, load_session

STEPS = ("Task", "Reply", "Apply")
KEYS = (
    ("q", "Quit"),
    ("Esc", "Back / cancel"),
    ("Enter", "Confirm"),
    ("?", "Help"),
)


class HelpScreen(ModalScreen):
    BINDINGS = [Binding("escape", "dismiss", "Back")]

    def compose(self) -> ComposeResult:
        lines = [f"{key:<7}{label}" for key, label in KEYS]
        cycle = "Cycle: 1 Task (build prompt) > 2 Reply (paste answer) > 3 Apply"
        yield Static("\n".join(["Keys", "", *lines, "", cycle]), id="help")
        yield Footer()


class MainScreen(Screen):
    def __init__(self, root: Path, session_name: str) -> None:
        super().__init__()
        self.root = root
        self.session_name = session_name
        self.step = 0

    def compose(self) -> ComposeResult:
        yield Static(self._status(), id="status")
        yield Static(self._steps(), id="steps")
        if (self.root / CONFIG_PATH).exists():
            with Horizontal(id="body"):
                yield Static("Context files\n\nNo files yet.", id="files")
                yield Static("Task\n\nTask input arrives in the next version.", id="panel")
            hint = "Ready. Press ? for keys."
        else:
            yield Static(
                f"No {CONFIG_PATH} in {self.root}.\n"
                "This folder is not a WebAI Bridge project yet.\n"
                "Run `wab init` here, then start wab-tui again.",
                id="empty",
            )
            hint = "Not initialized. Press q to quit."
        yield Static(f"> {hint}", id="hint")
        yield Footer()

    def _status(self) -> str:
        session = load_session(self.root, self.session_name)
        limit = load_config(self.root).context.max_tokens
        return (
            f"WebAI Bridge  session: {session.name}  turn {session.turn}  "
            f"tokens ~{session.tokens}/{limit}"
        )

    def _steps(self) -> str:
        parts = [
            f"[reverse] {i + 1} {name} [/]" if i == self.step else f" {i + 1} {name} "
            for i, name in enumerate(STEPS)
        ]
        return " > ".join(parts)


class WabApp(App):
    CSS_PATH = "app.tcss"
    TITLE = "WebAI Bridge"
    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("question_mark", "help", "Help"),
    ]

    def __init__(self, root: Path, session_name: str = DEFAULT_SESSION) -> None:
        super().__init__()
        self.root = root
        self.session_name = session_name

    def on_mount(self) -> None:
        self.push_screen(MainScreen(self.root, self.session_name))

    def action_help(self) -> None:
        if not isinstance(self.screen, HelpScreen):
            self.push_screen(HelpScreen())


def main() -> None:
    WabApp(Path.cwd()).run()
