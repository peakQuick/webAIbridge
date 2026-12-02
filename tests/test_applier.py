import pytest

from webai_bridge.core import history
from webai_bridge.core.actions import FileDelete, FileEdit, FileWrite, Note, SearchReplace
from webai_bridge.core.applier import apply_plan, build_plan


@pytest.fixture
def root(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    return project


def edit(path, search, replace):
    return FileEdit(path, (SearchReplace(search, replace),))


def snapshot(root):
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in root.rglob("*")
        if p.is_file() and ".webai" not in p.parts
    }


def test_plan_writes_nothing(root):
    (root / "a.py").write_text("x = 1\n")
    plan = build_plan([edit("a.py", "x = 1", "x = 2"), FileWrite("b.py", "y\n")], root)
    assert [c.path for c in plan.changes] == ["a.py", "b.py"]
    assert snapshot(root) == {"a.py": b"x = 1\n"}
    assert not (root / ".webai").exists()


def test_write_edit_delete(root):
    (root / "a.py").write_text("x = 1\n")
    (root / "gone.py").write_text("bye\n")
    actions = [
        edit("a.py", "x = 1", "x = 2"),
        FileWrite("pkg/new.py", "n\n"),
        FileDelete("gone.py"),
        Note("hi"),
    ]
    plan = build_plan(actions, root)
    assert plan.errors == ()
    apply_plan(plan, root)
    assert snapshot(root) == {"a.py": b"x = 2\n", "pkg/new.py": b"n\n"}


def test_diff_of_edit(root):
    (root / "a.py").write_text("x = 1\n")
    plan = build_plan([edit("a.py", "x = 1", "x = 2")], root)
    assert "-x = 1" in plan.changes[0].diff
    assert "+x = 2" in plan.changes[0].diff


def test_search_not_found(root):
    (root / "a.py").write_text("x = 1\n")
    plan = build_plan([edit("a.py", "zzz", "q")], root)
    assert plan.changes == ()
    assert [e.kind for e in plan.errors] == ["not_found"]


def test_search_ambiguous(root):
    (root / "a.py").write_text("x = 1\nx = 1\n")
    plan = build_plan([edit("a.py", "x = 1", "x = 2")], root)
    assert [e.kind for e in plan.errors] == ["ambiguous"]


def test_failed_edit_leaves_whole_file_untouched(root):
    (root / "a.py").write_text("a\nb\n")
    action = FileEdit("a.py", (SearchReplace("a", "A"), SearchReplace("zzz", "Z")))
    plan = build_plan([action], root)
    assert plan.changes == ()
    assert [e.kind for e in plan.errors] == ["not_found"]


def test_other_files_survive_a_failed_one(root):
    (root / "a.py").write_text("a\n")
    (root / "b.py").write_text("b\n")
    plan = build_plan([edit("a.py", "zzz", "q"), edit("b.py", "b", "B")], root)
    assert [c.path for c in plan.changes] == ["b.py"]
    assert len(plan.errors) == 1


def test_edits_to_same_file_chain(root):
    (root / "a.py").write_text("a\nb\n")
    plan = build_plan([edit("a.py", "a", "A"), edit("a.py", "b", "B")], root)
    assert plan.changes[0].after == "A\nB\n"


def test_edit_of_missing_file(root):
    plan = build_plan([edit("nope.py", "a", "b"), FileDelete("nope.py")], root)
    assert [e.kind for e in plan.errors] == ["missing_file", "missing_file"]


def test_soft_match_needs_confirmation(root):
    (root / "a.py").write_text("x = 1   \ny = 2\n")
    action = edit("a.py", "x = 1\ny = 2", "x = 9\ny = 2")
    assert [e.kind for e in build_plan([action], root).errors] == ["soft_match"]

    plan = build_plan([action], root, allow_soft=True)
    assert plan.errors == ()
    assert plan.changes[0].soft
    assert plan.changes[0].after == "x = 9\ny = 2\n"


def test_soft_match_keeps_trailing_newline(root):
    (root / "a.py").write_text("x = 1  \ny = 2\nz\n")
    plan = build_plan([edit("a.py", "x = 1\ny = 2\n", "x = 9\ny = 2\n")], root, allow_soft=True)
    assert plan.changes[0].after == "x = 9\ny = 2\nz\n"


def test_crlf_file_stays_crlf(root):
    (root / "a.py").write_bytes(b"a\r\nb\r\n")
    plan = build_plan([edit("a.py", "a\nb", "a\nB")], root)
    apply_plan(plan, root)
    assert (root / "a.py").read_bytes() == b"a\r\nB\r\n"


def test_write_over_crlf_file_keeps_crlf(root):
    (root / "a.py").write_bytes(b"a\r\n")
    apply_plan(build_plan([FileWrite("a.py", "x\ny\n")], root), root)
    assert (root / "a.py").read_bytes() == b"x\r\ny\r\n"


def test_lf_file_stays_lf(root):
    (root / "a.py").write_bytes(b"a\nb\n")
    apply_plan(build_plan([edit("a.py", "b", "B")], root), root)
    assert (root / "a.py").read_bytes() == b"a\nB\n"


def test_non_utf8_file_is_an_error(root):
    (root / "a.py").write_bytes(b"\xff\xfe")
    plan = build_plan([edit("a.py", "a", "b")], root)
    assert [e.kind for e in plan.errors] == ["not_utf8"]


def test_utf8_content(root):
    (root / "a.py").write_text("привет\n", encoding="utf-8")
    apply_plan(build_plan([edit("a.py", "привет", "мир")], root), root)
    assert (root / "a.py").read_text(encoding="utf-8") == "мир\n"


def test_backup_and_manifest(root):
    (root / "a.py").write_text("old\n")
    actions = [edit("a.py", "old", "new"), FileWrite("n.py", "n")]
    backup_id = apply_plan(build_plan(actions, root), root)
    backup_dir = root / history.BACKUPS_DIR / backup_id
    assert (backup_dir / "files" / "a.py").read_text() == "old\n"
    assert not (backup_dir / "files" / "n.py").exists()
    assert '"existed": false' in (backup_dir / "manifest.json").read_text()


def test_empty_plan_writes_nothing(root):
    assert apply_plan(build_plan([Note("hi")], root), root) is None
    assert not (root / ".webai").exists()


def test_undo_restores_exact_state(root):
    (root / "a.py").write_bytes(b"a\r\nb\r\n")
    (root / "gone.py").write_text("bye\n")
    (root / "keep.py").write_text("keep\n")
    before = snapshot(root)
    actions = [
        edit("a.py", "a\nb", "A\nB"),
        FileDelete("gone.py"),
        FileWrite("deep/er/new.py", "n\n"),
        FileWrite("keep.py", "overwritten\n"),
    ]
    apply_plan(build_plan(actions, root), root)
    assert snapshot(root) != before

    assert sorted(history.undo(root) or []) == ["a.py", "deep/er/new.py", "gone.py", "keep.py"]
    assert snapshot(root) == before
    assert not (root / "deep").exists()


def test_undo_goes_back_one_apply_at_a_time(root):
    (root / "a.py").write_text("1\n")
    apply_plan(build_plan([edit("a.py", "1", "2")], root), root)
    apply_plan(build_plan([edit("a.py", "2", "3")], root), root)
    history.undo(root)
    assert (root / "a.py").read_text() == "2\n"
    history.undo(root)
    assert (root / "a.py").read_text() == "1\n"
    assert history.undo(root) is None


def test_undo_without_history(root):
    assert history.undo(root) is None


def test_history_records_apply_and_undo(root):
    apply_plan(build_plan([FileWrite("a.py", "x")], root), root)
    history.undo(root)
    assert [e["type"] for e in history.read_history(root)] == ["apply", "undo"]


def test_path_escape_is_a_plan_error(root):
    plan = build_plan([FileWrite("../evil.py", "x")], root)
    assert [e.kind for e in plan.errors] == ["path"]


def test_recorded_changes_survive_later_edits(root):
    (root / "a.py").write_text("1\n")
    (root / "gone.py").write_text("bye\n")
    backup_id = apply_plan(build_plan([edit("a.py", "1", "2"), FileDelete("gone.py")], root), root)
    (root / "a.py").write_text("3\n")
    changes, exact = history.recorded_changes(root, backup_id)
    assert exact
    assert changes == [("a.py", "1\n", "2\n"), ("gone.py", "bye\n", None)]


def test_old_backup_compares_with_current_file(root):
    (root / "a.py").write_text("1\n")
    backup_id = apply_plan(build_plan([edit("a.py", "1", "2")], root), root)
    manifest = root / history.BACKUPS_DIR / backup_id / history.MANIFEST_NAME
    manifest.write_text('{"files": [{"path": "a.py", "existed": true}]}')
    (root / "a.py").write_text("3\n")
    assert history.recorded_changes(root, backup_id) == ([("a.py", "1\n", "3\n")], False)
