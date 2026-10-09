import pyperclip
import pytest
from typer.testing import CliRunner

from webai_bridge.cli.main import app
from webai_bridge.core.session import load_session

runner = CliRunner()


@pytest.fixture
def project(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("a = 1\n")
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def clipboard(monkeypatch):
    copied = []
    monkeypatch.setattr(pyperclip, "copy", copied.append)
    return copied


def test_init_creates_config(project):
    assert runner.invoke(app, ["init"]).exit_code == 0
    assert "max_tokens = 24000" in (project / ".webai" / "config.toml").read_text()
    assert "already exists" in runner.invoke(app, ["init"]).output


def test_build_copies_prompt_and_updates_session(project, clipboard):
    result = runner.invoke(app, ["build", "fix it", "a.py"])
    assert result.exit_code == 0
    assert "a.py" in result.output
    assert "tokens" in result.output
    assert "OUTPUT RULES" in clipboard[0]
    assert "a = 1" in clipboard[0]
    session = load_session(project)
    assert session.turn == 1
    assert list(session.files) == ["a.py"]


def test_second_build_sends_the_delta_only(project, clipboard):
    runner.invoke(app, ["build", "one", "a.py"])
    (project / "b.py").write_text("b = 1\n")
    runner.invoke(app, ["build", "two"])
    assert "OUTPUT RULES" not in clipboard[1]
    assert "a = 1" not in clipboard[1]
    assert "TASK\ntwo" in clipboard[1]


def test_session_new_makes_next_build_full(project, clipboard):
    runner.invoke(app, ["build", "one", "a.py"])
    assert runner.invoke(app, ["session", "new"]).exit_code == 0
    runner.invoke(app, ["build", "two", "a.py"])
    assert "OUTPUT RULES" in clipboard[1]


def test_sessions_are_independent(project, clipboard):
    runner.invoke(app, ["build", "one", "a.py"])
    runner.invoke(app, ["build", "two", "a.py", "-s", "other"])
    assert "OUTPUT RULES" in clipboard[1]
    assert "[WAB session: other, turn 1]" in clipboard[1]


def test_remind_copies_short_contract(project, clipboard):
    assert runner.invoke(app, ["remind"]).exit_code == 0
    assert "=== WAB:done ===" in clipboard[0]


def test_refresh_copies_known_files(project, clipboard):
    runner.invoke(app, ["build", "one", "a.py"])
    (project / "a.py").write_text("a = 7\n")
    assert runner.invoke(app, ["refresh"]).exit_code == 0
    assert "a = 7" in clipboard[1]
    assert "THIS MESSAGE HAS NO TASK" in clipboard[1]
    assert "TASK\n" not in clipboard[1]


def test_invalid_session_name_fails(project, clipboard):
    result = runner.invoke(app, ["build", "t", "-s", "../x"])
    assert result.exit_code == 1
    assert clipboard == []


def reply(project, text):
    path = project / "reply.txt"
    path.write_text(text, encoding="utf-8")
    return str(path)


EDIT_A = (
    "=== WAB:file_edit path=a.py ===\n<<<<<<< SEARCH\na = 1\n=======\na = 2\n"
    ">>>>>>> REPLACE\n=== WAB:end ===\n"
)
DONE = "=== WAB:done ===\n"


def test_apply_from_file_then_undo(project, clipboard):
    runner.invoke(app, ["build", "t", "a.py"])
    result = runner.invoke(app, ["apply", "--file", reply(project, EDIT_A + DONE)], input="y\n")
    assert result.exit_code == 0, result.output
    assert "Applied 1 file(s)" in result.output
    assert (project / "a.py").read_text() == "a = 2\n"

    history = runner.invoke(app, ["history"])
    assert "a.py" in history.output
    assert runner.invoke(app, ["undo"]).exit_code == 0
    assert (project / "a.py").read_text() == "a = 1\n"
    assert "undone" in runner.invoke(app, ["history"]).output
    assert "Nothing to undo" in runner.invoke(app, ["undo"]).output


def test_apply_reads_the_clipboard_by_default(project, monkeypatch):
    monkeypatch.setattr(pyperclip, "paste", lambda: EDIT_A + DONE)
    assert runner.invoke(app, ["apply"], input="y\n").exit_code == 0
    assert (project / "a.py").read_text() == "a = 2\n"


def test_declined_apply_changes_nothing_and_is_marked(project, clipboard):
    runner.invoke(app, ["build", "t", "a.py"])
    runner.invoke(app, ["apply", "-f", reply(project, EDIT_A + DONE)], input="n\n")
    assert (project / "a.py").read_text() == "a = 1\n"
    assert load_session(project).not_applied == {"a.py": "rejected by user"}

    runner.invoke(app, ["build", "again"])
    assert "[NOT-APPLIED: rejected by user]" in clipboard[-1]


def test_applied_edit_is_not_resent_next_turn(project, clipboard):
    runner.invoke(app, ["build", "t", "a.py"])
    runner.invoke(app, ["apply", "-f", reply(project, EDIT_A + DONE)], input="y\n")
    runner.invoke(app, ["build", "next"])
    assert "a = 2" not in clipboard[-1]


def test_delete_needs_its_own_confirmation(project, clipboard):
    text = "=== WAB:file_delete path=a.py ===\n=== WAB:end ===\n" + DONE
    runner.invoke(app, ["apply", "-f", reply(project, text)], input="n\n")
    assert (project / "a.py").exists()
    runner.invoke(app, ["apply", "-f", reply(project, text)], input="y\ny\n")
    assert not (project / "a.py").exists()


def test_soft_match_asks_and_can_be_declined(project, clipboard):
    (project / "a.py").write_text("a = 1   \nb = 1\n")
    text = (
        "=== WAB:file_edit path=a.py ===\n<<<<<<< SEARCH\na = 1\nb = 1\n=======\na = 2\nb = 1\n"
        ">>>>>>> REPLACE\n=== WAB:end ===\n" + DONE
    )
    declined = runner.invoke(app, ["apply", "-f", reply(project, text)], input="n\n")
    assert "soft match" in declined.output
    assert (project / "a.py").read_text() == "a = 1   \nb = 1\n"
    assert "Run `wab repair`" in declined.output

    runner.invoke(app, ["apply", "-f", reply(project, text)], input="y\ny\n")
    assert (project / "a.py").read_text() == "a = 2\nb = 1\n"


def test_repair_cycle(project, clipboard):
    bad = EDIT_A.replace("a = 1", "zzz")
    runner.invoke(app, ["build", "t", "a.py"])
    result = runner.invoke(app, ["apply", "-f", reply(project, bad + DONE)])
    assert "Run `wab repair`" in result.output

    assert runner.invoke(app, ["repair"]).exit_code == 0
    prompt = clipboard[-1]
    assert "SEARCH block not found" in prompt
    assert "OUTPUT RULES" not in prompt
    assert "--- FILE: a.py ---\na = 1" in prompt


def test_refresh_reports_outcome_of_earlier_edits_once(project, clipboard):
    (project / "b.py").write_text("b = 1\n")
    runner.invoke(app, ["build", "t", "a.py", "b.py"])
    both = EDIT_A + EDIT_A.replace("a.py", "b.py").replace("a = 1", "b = 1")
    runner.invoke(app, ["apply", "-f", reply(project, both + DONE)], input="n\n")
    runner.invoke(app, ["apply", "-f", reply(project, EDIT_A + DONE)], input="y\n")

    runner.invoke(app, ["refresh"])
    prompt = clipboard[-1]
    assert "- a.py: applied" in prompt
    assert "- b.py: not applied: rejected by user" in prompt
    assert "b = 1" in prompt
    assert "--- FILE: b.py [NOT-APPLIED: rejected by user] ---\nb = 1" in prompt
    assert "--- FILE: a.py ---\na = 2" in prompt

    runner.invoke(app, ["refresh"])
    assert "WAB CHANGES" not in clipboard[-1]


def test_repair_without_problems(project, clipboard):
    assert "Nothing to repair" in runner.invoke(app, ["repair"]).output
    assert clipboard == []


def test_note_and_chatter_are_shown(project, clipboard):
    text = "Sure thing!\n=== WAB:note ===\nCheck callers\n=== WAB:end ===\n" + DONE
    result = runner.invoke(app, ["apply", "-f", reply(project, text)])
    assert "Sure thing!" in result.output
    assert "Note: Check callers" in result.output
    assert "Nothing was applied" in result.output


def test_clipboard_failure_does_not_touch_the_session(project, monkeypatch):
    def broken(_):
        raise pyperclip.PyperclipException("no clipboard")

    monkeypatch.setattr(pyperclip, "copy", broken)
    result = runner.invoke(app, ["build", "t", "a.py"])
    assert result.exit_code == 1
    assert load_session(project).turn == 0
