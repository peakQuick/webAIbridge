import ast
import asyncio
from pathlib import Path

import pyperclip
import pytest

pytest.importorskip("textual")

from textual.content import Content  # noqa: E402
from textual.widgets import Input, OptionList, SelectionList, TextArea  # noqa: E402

from webai_bridge.core.session import Session, load_session, save_session  # noqa: E402
from webai_bridge.tui.app import (  # noqa: E402
    AddFileScreen,
    ConfirmScreen,
    HelpScreen,
    HistoryScreen,
    MainScreen,
    ReplyScreen,
    SessionsScreen,
    WabApp,
)

TUI_DIR = Path(__file__).parents[1] / "src" / "webai_bridge" / "tui"


@pytest.fixture
def project(tmp_path):
    (tmp_path / ".webai").mkdir()
    (tmp_path / ".webai" / "config.toml").write_text("[context]\nmax_tokens = 1000\n")
    (tmp_path / "a.py").write_text("a = 1\n")
    (tmp_path / "b.py").write_text("b = 2\n")
    save_session(tmp_path, Session(turn=3, tokens=420))
    return tmp_path


@pytest.fixture
def clipboard(monkeypatch):
    copied = []
    monkeypatch.setattr(pyperclip, "copy", copied.append)
    return copied


def run(app: WabApp, flow) -> None:
    async def go():
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            await flow(pilot)

    asyncio.run(go())


def text(app: WabApp, widget_id: str) -> str:
    return str(app.screen.query_one(f"#{widget_id}").render())


def test_status_shows_session_and_ctrl_c_twice_quits(project):
    app = WabApp(project)

    async def flow(pilot):
        status = text(app, "status")
        assert "session: default" in status
        assert "turn 3" in status
        assert "/1.0k" in status
        await pilot.press("ctrl+c")
        assert app.is_running
        await pilot.press("ctrl+c")

    run(app, flow)
    assert app.return_code == 0


def test_main_screen_fits_80x24(project):
    app = WabApp(project)

    async def flow(pilot):
        assert app.theme == "tokyo-night"
        for widget_id in ("status", "steps", "side", "task-card", "prompt", "hint"):
            assert app.screen.query_one(f"#{widget_id}").region.height > 0, widget_id
        assert "Context · 0/0 files" in app.screen.query_one("#side").border_title

    run(app, flow)


def test_help_opens_and_escape_closes(project):
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "question_mark")
        assert isinstance(app.screen, HelpScreen)
        help_text = text(app, "help")
        assert "Ctrl+C" in help_text
        assert "Show diff" in help_text
        assert "Undo" in help_text
        await pilot.press("escape")
        assert not isinstance(app.screen, HelpScreen)

    run(app, flow)


def test_uninitialized_folder_offers_init(tmp_path):
    app = WabApp(tmp_path)

    async def flow(pilot):
        assert "Press i" in text(app, "empty")
        await pilot.press("i")
        assert isinstance(app.screen, ConfirmScreen)
        await pilot.press("enter")
        await pilot.pause()
        assert app.screen.query_one("#task")

    run(app, flow)
    assert (tmp_path / ".webai" / "config.toml").exists()


def test_empty_task_is_not_built(project, clipboard):
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "b")
        assert "Task is empty" in text(app, "hint")

    run(app, flow)
    assert clipboard == []


def test_add_file_and_build_copies_prompt(project, clipboard):
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press(*"fix a")
        await pilot.press("escape", "o")
        assert isinstance(app.screen, AddFileScreen)
        await pilot.press(*"a.py", "enter")
        files = app.screen.query_one("#files", SelectionList)
        assert files.selected == ["a.py"]
        assert "Not built yet" in text(app, "prompt")
        await pilot.press("b")
        assert "Prompt copied: 1 file(s)" in text(app, "hint")
        assert "✓ Copied" in text(app, "prompt")
        assert "● 2 Reply" in text(app, "steps")

    run(app, flow)
    assert "a = 1" in clipboard[0]
    assert "TASK\nfix a" in clipboard[0]
    assert load_session(project).turn == 4


def test_excluded_file_is_not_sent(project, clipboard):
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press(*"go", "escape", "o", *"a.py", "enter")
        files = app.screen.query_one("#files", SelectionList)
        files.deselect("a.py")
        await pilot.press("b")

    run(app, flow)
    assert "a = 1" not in clipboard[0]


def test_template_fills_empty_task(project):
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "t", "enter", "down", "enter")
        await pilot.pause()
        assert app.screen.query_one("#task", TextArea).text.startswith("Fix a bug.")

    run(app, flow)


FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def reply(monkeypatch):
    def use(text):
        monkeypatch.setattr(pyperclip, "paste", lambda: text)

    return use


def rows(app: WabApp) -> list[str]:
    blocks = app.screen.query_one("#blocks", OptionList)
    return [str(blocks.get_option_at_index(i).prompt) for i in range(blocks.option_count)]


def test_paste_shows_blocks_and_chatter(project, reply):
    reply((FIXTURES / "chatter.txt").read_text())
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "p")
        assert isinstance(app.screen, ReplyScreen)
        lines = rows(app)
        assert any(line.startswith("✓ ok") and "a.py" in line for line in lines)
        assert any(line.startswith("✗ error") and "old.py" in line for line in lines)
        assert "Thinking out loud" in text(app, "other-text")
        assert not app.screen.query("#banner")
        await pilot.press("escape")
        assert isinstance(app.screen, MainScreen)

    run(app, flow)


def test_truncated_reply_shows_banner_and_repair(project, reply, clipboard):
    reply((FIXTURES / "truncated.txt").read_text())
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "p")
        assert "cut off" in text(app, "banner")
        await pilot.press("r")
        assert "Repair prompt copied" in text(app, "hint")

    run(app, flow)
    assert "PROBLEM 1" in clipboard[0]


def test_broken_blocks_get_error_status(project, reply):
    reply((FIXTURES / "broken_blocks.txt").read_text())
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "p")
        lines = rows(app)
        assert sum(line.startswith("✗ error") for line in lines) == 2
        assert any(line.startswith("✓ ok") and "ok.py" in line for line in lines)

    run(app, flow)


def test_unchanged_file_is_listed(project, reply):
    reply("=== WAB:file_write path=a.py ===\na = 1\n=== WAB:end ===\n=== WAB:done ===\n")
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "p")
        assert rows(app)[0].startswith("= same")

    run(app, flow)


def test_stale_file_is_marked(project, reply):
    save_session(project, Session(files={"a.py": "old-hash"}))
    reply("=== WAB:file_write path=a.py ===\na = 2\n=== WAB:end ===\n=== WAB:done ===\n")
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "p")
        assert rows(app)[0].startswith("! stale")

    run(app, flow)


def test_reply_without_blocks_offers_reminder(project, reply, clipboard):
    reply("Sure! Here is the code you asked for.")
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "p")
        assert "No blocks found" in text(app, "detail")
        await pilot.press("m")

    run(app, flow)
    assert "WAB" in clipboard[0]


def test_empty_clipboard_says_what_to_do(project, reply):
    reply("  ")
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "p")
        assert "Clipboard is empty" in text(app, "hint")

    run(app, flow)


TWO_WRITES = (
    "=== WAB:file_write path=a.py ===\na = 10\n=== WAB:end ===\n"
    "=== WAB:file_write path=b.py ===\nb = 20\n=== WAB:end ===\n"
    "=== WAB:done ===\n"
)


def test_diff_shows_counts_and_lines(project, reply):
    reply(TWO_WRITES)
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "p")
        diff = app.screen.query_one("#diff")
        assert "1/2" in str(diff.border_subtitle)
        assert "a.py  +1 -1" in Content.from_markup(diff.border_title).plain
        detail = text(app, "detail")
        assert "-a = 1" in detail
        assert "+a = 10" in detail
        assert not app.screen.query_one("#info").display

    run(app, flow)


def test_problem_block_shows_status_card(project, reply):
    (project / "a.py").write_text("a = 1   \n")
    reply(
        "=== WAB:file_edit path=a.py ===\n<<<<<<< SEARCH\na = 1\n=======\na = 3\n"
        ">>>>>>> REPLACE\n=== WAB:end ===\n=== WAB:done ===\n"
    )
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "p")
        info = app.screen.query_one("#info")
        assert info.display
        assert info.has_class("soft")
        assert "! soft" in Content.from_markup(info.border_title).plain
        assert "trailing whitespace" in text(app, "info")

    run(app, flow)


def test_unclosed_brackets_do_not_break_views(project, reply):
    reply(
        '=== WAB:file_write path=a.py ===\nx = " x[/"\nre = r"[/a-z"\n=== WAB:end ===\n'
        "=== WAB:file_edit path=b.py ===\n<<<<<<< SEARCH\ny = '[/'\n=======\ny = 1\n"
        ">>>>>>> REPLACE\n=== WAB:end ===\n=== WAB:done ===\nNote with [/ inside.\n"
    )
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "p")
        assert '+x = " x[/"' in text(app, "detail")
        await pilot.press("down")
        assert "✗ y = '[/'" in text(app, "detail")
        assert "[/ inside" in text(app, "other-text")
        await pilot.press("up", "a", "enter", "escape", "h", "tab", "d")
        assert 're = r"[/a-z"' in text(app, "diff-text")

    run(app, flow)


def test_apply_selected_blocks_only(project, reply):
    reply(TWO_WRITES)
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "p", "down", "space", "a")
        assert isinstance(app.screen, ConfirmScreen)
        assert not app.screen.query_one("#dialog").has_class("danger")
        assert "a.py" in text(app, "confirm")
        assert "b.py" not in text(app, "confirm")
        await pilot.press("enter")
        await pilot.pause()
        assert "Applied 1, skipped 1" in text(app, "hint")
        await pilot.press("up")
        assert "a.py" in Content.from_markup(app.screen.query_one("#diff").border_title).plain
        await pilot.press("space")
        assert "Already applied" in text(app, "hint")
        assert app.screen.query_one("#blocks", SelectionList).selected == [0]

    run(app, flow)
    assert (project / "a.py").read_text() == "a = 10\n"
    assert (project / "b.py").read_text() == "b = 2\n"
    assert list((project / ".webai" / "backups").iterdir())
    assert load_session(project).not_applied["b.py"] == "rejected by user"


def test_cancel_apply_writes_nothing(project, reply):
    reply(TWO_WRITES)
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "p", "a", "escape")
        assert isinstance(app.screen, ReplyScreen)
        await pilot.press("a")
        await pilot.click("#no")
        assert isinstance(app.screen, ReplyScreen)

    run(app, flow)
    assert (project / "a.py").read_text() == "a = 1\n"


def test_yes_chip_click_confirms(tmp_path):
    app = WabApp(tmp_path)

    async def flow(pilot):
        await pilot.press("i")
        await pilot.click("#yes")
        await pilot.pause()
        assert isinstance(app.screen, MainScreen)

    run(app, flow)
    assert (tmp_path / ".webai" / "config.toml").exists()


def test_delete_is_named_in_confirmation(project, reply):
    reply("=== WAB:file_delete path=b.py ===\n=== WAB:end ===\n=== WAB:done ===\n")
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "p", "a")
        assert "DELETE b.py" in text(app, "confirm")
        assert app.screen.query_one("#dialog").has_class("danger")
        await pilot.press("enter")

    run(app, flow)
    assert not (project / "b.py").exists()


def test_soft_match_is_offered_unselected(project, reply):
    (project / "a.py").write_text("a = 1   \n")
    reply(
        "=== WAB:file_edit path=a.py ===\n<<<<<<< SEARCH\na = 1\n=======\na = 3\n"
        ">>>>>>> REPLACE\n=== WAB:end ===\n=== WAB:done ===\n"
    )
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "p")
        assert rows(app)[0].startswith("! soft")
        await pilot.press("a")
        assert "Nothing selected" in text(app, "hint")
        await pilot.press("space", "a")
        assert "(soft match)" in text(app, "confirm")
        await pilot.press("enter")

    run(app, flow)
    assert (project / "a.py").read_text() == "a = 3\n"


def test_ctrl_shift_v_pastes_into_task(project, reply):
    reply("from clipboard")
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("ctrl+shift+v")
        assert app.screen.query_one("#task", TextArea).text == "from clipboard"

    run(app, flow)


def test_reply_by_hand(project):
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "v")
        app.screen.query_one("#reply", TextArea).text = TWO_WRITES
        await pilot.press("ctrl+s")
        await pilot.pause()
        assert isinstance(app.screen, ReplyScreen)

    run(app, flow)


def test_apply_then_back_resets_main_and_undo_restores(project, reply):
    reply(TWO_WRITES)
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press(*"fix it", "escape", "p", "a", "enter", "escape")
        await pilot.pause()
        assert isinstance(app.screen, MainScreen)
        assert app.screen.query_one("#task", TextArea).text == ""
        assert "Applied" in text(app, "hint")
        assert "● 1 Task" in text(app, "steps")
        assert "Not built yet" in text(app, "prompt")
        await pilot.press("u")
        assert isinstance(app.screen, ConfirmScreen)
        assert app.screen.query_one("#dialog").has_class("danger")
        assert "a.py" in text(app, "confirm")
        await pilot.press("enter")
        assert "Restored 2 file(s)" in text(app, "hint")
        await pilot.press("u")
        assert "Nothing to undo" in text(app, "hint")

    run(app, flow)
    assert (project / "a.py").read_text() == "a = 1\n"


def test_history_lists_applies(project, reply):
    reply(TWO_WRITES)
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "h")
        assert "No applies yet" in text(app, "detail")
        await pilot.press("escape", "p", "a", "enter", "escape", "h")
        assert isinstance(app.screen, HistoryScreen)
        assert "active" in str(
            app.screen.query_one("#entries", OptionList).get_option_at_index(0).prompt
        )
        files = app.screen.query_one("#files", OptionList)
        assert "a.py" in str(files.get_option_at_index(0).prompt)
        assert not app.screen.query_one("#diff").display
        await pilot.press("tab", "d")
        assert app.screen.query_one("#diff").display
        assert "+a = 10" in text(app, "diff-text")
        await pilot.press("down")
        assert "+b = 20" in text(app, "diff-text")
        await pilot.press("d")
        assert not app.screen.query_one("#diff").display
        await pilot.press("d", "escape")
        assert isinstance(app.screen, HistoryScreen)
        assert not app.screen.query_one("#diff").display
        await pilot.press("u")
        assert isinstance(app.screen, ConfirmScreen)

    run(app, flow)


def test_sessions_new_switch_and_refresh(project, clipboard):
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "s")
        assert isinstance(app.screen, SessionsScreen)
        await pilot.press("f")
        assert "Nothing to refresh" in text(app, "hint")
        await pilot.press("n", *"bad name", "enter")
        assert "not a valid name" in text(app, "hint")
        app.screen.query_one("#new-name", Input).value = "chat2"
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, MainScreen)
        assert "session: chat2" in text(app, "status")

    run(app, flow)
    assert load_session(project, "chat2").turn == 0


def test_refresh_copies_known_files(project, clipboard):
    save_session(project, Session(turn=1, files={"a.py": "x"}))
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "s", "f")
        assert "Refresh copied: 1 file(s)" in text(app, "hint")

    run(app, flow)
    assert "a = 1" in clipboard[0]


NOT_FOUND = (
    "## Why\nRenamed the counter.\n\n- run the tests\n"
    "=== WAB:file_edit path=a.py ===\n<<<<<<< SEARCH\na = 1\nb = 5\n=======\nc = 3\n"
    ">>>>>>> REPLACE\n=== WAB:end ===\n=== WAB:done ===\n"
)


def test_error_block_shows_repair_card(project, reply, clipboard):
    reply(NOT_FOUND)
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "p")
        assert rows(app)[0].startswith("✗ error")
        assert app.screen.query_one("#repair").display
        assert app.screen.query_one("#diff").has_class("problem")
        assert not app.screen.query_one("#info").display
        detail = text(app, "detail")
        assert "SEARCH block not found" in detail
        assert "SEARCH 1 of 1" in detail
        assert "✓ a = 1" in detail
        assert "✗ b = 5" in detail
        await pilot.press("space")
        assert app.screen.query_one("#blocks", SelectionList).selected == []
        assert "cannot be applied" in text(app, "hint")
        await pilot.click("#repair")
        assert "Repair prompt copied" in text(app, "hint")

    run(app, flow)
    assert "PROBLEM 1" in clipboard[0]


def test_tab_opens_notes_viewer_and_tab_closes_it(project, reply):
    reply(NOT_FOUND)
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "p", "tab")
        viewer = app.screen.query_one("#notes-view")
        assert viewer.display
        assert app.focused is viewer
        assert not app.screen.query_one("#diff").display
        assert app.screen.query_one("#other").has_class("open")
        await pilot.press("tab")
        assert not viewer.display
        assert app.screen.query_one("#diff").display
        assert app.focused.id == "blocks"
        await pilot.press("down")
        assert viewer.display
        await pilot.press("escape")
        assert isinstance(app.screen, ReplyScreen)
        assert not viewer.display

    run(app, flow)


def test_down_moves_through_blocks_before_opening_notes(project, reply):
    reply(TWO_WRITES)
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press("escape", "p", "down")
        assert app.screen.query_one("#blocks", OptionList).highlighted == 1
        assert not app.screen.query_one("#notes-view").display
        await pilot.press("down")
        assert app.screen.query_one("#notes-view").display

    run(app, flow)


def test_ctrl_b_builds_directly_from_task_and_ctrl_p_pastes(project, clipboard, reply):
    reply(TWO_WRITES)
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press(*"fix a", "ctrl+b")
        assert "TASK\nfix a" in clipboard[0]
        assert "● 2 Reply" in text(app, "steps")
        assert app.focused is None
        app.screen.query_one("#task", TextArea).focus()
        await pilot.press("ctrl+p")
        assert isinstance(app.screen, ReplyScreen)

    run(app, flow)


def test_editing_task_after_build_resets_step_to_task(project, clipboard):
    app = WabApp(project)

    async def flow(pilot):
        await pilot.press(*"fix a", "ctrl+b")
        assert "● 2 Reply" in text(app, "steps")
        app.screen.query_one("#task", TextArea).focus()
        await pilot.press(*" more")
        assert "● 1 Task" in text(app, "steps")
        assert "Not built yet" in text(app, "prompt")

    run(app, flow)


def test_tui_does_not_import_cli():
    for path in TUI_DIR.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith("webai_bridge.cli"), path
            if isinstance(node, ast.Import):
                assert not any(a.name.startswith("webai_bridge.cli") for a in node.names), path
