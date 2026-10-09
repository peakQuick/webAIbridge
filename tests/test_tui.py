import ast
import asyncio
from pathlib import Path

import pytest

pytest.importorskip("textual")

from webai_bridge.core.session import Session, save_session  # noqa: E402
from webai_bridge.tui.app import HelpScreen, WabApp  # noqa: E402

TUI_DIR = Path(__file__).parents[1] / "src" / "webai_bridge" / "tui"


@pytest.fixture
def project(tmp_path):
    (tmp_path / ".webai").mkdir()
    (tmp_path / ".webai" / "config.toml").write_text("[context]\nmax_tokens = 1000\n")
    save_session(tmp_path, Session(turn=3, tokens=420))
    return tmp_path


def run(app: WabApp, flow) -> None:
    async def go():
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            await flow(pilot)

    asyncio.run(go())


def text(app: WabApp, widget_id: str) -> str:
    return str(app.screen.query_one(f"#{widget_id}").render())


def test_status_shows_session_and_q_quits(project):
    app = WabApp(project)

    async def flow(pilot):
        status = text(app, "status")
        assert "session: default" in status
        assert "turn 3" in status
        assert "~420/1000" in status
        assert "Task" in text(app, "steps")
        await pilot.press("q")

    run(app, flow)
    assert app.return_code == 0


def test_help_opens_and_escape_closes(project):
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("question_mark")
        assert isinstance(app.screen, HelpScreen)
        assert "Esc" in text(app, "help")
        await pilot.press("escape")
        assert not isinstance(app.screen, HelpScreen)

    run(app, flow)


def test_uninitialized_folder_says_what_to_do(tmp_path):
    app = WabApp(tmp_path)

    async def flow(pilot):
        assert "wab init" in text(app, "empty")
        assert "Not initialized" in text(app, "hint")

    run(app, flow)


def test_tui_does_not_import_cli():
    for path in TUI_DIR.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith("webai_bridge.cli"), path
            if isinstance(node, ast.Import):
                assert not any(a.name.startswith("webai_bridge.cli") for a in node.names), path
