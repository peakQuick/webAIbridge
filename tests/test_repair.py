import pytest

from webai_bridge.core import repair, workflow
from webai_bridge.core.config import Config
from webai_bridge.core.context import hash_bytes
from webai_bridge.core.repair import RepairItem
from webai_bridge.core.session import Session

DONE = "=== WAB:done ===\n"


def edit_block(path, search, replace):
    return (
        f"=== WAB:file_edit path={path} ===\n<<<<<<< SEARCH\n{search}\n=======\n{replace}\n"
        ">>>>>>> REPLACE\n=== WAB:end ===\n"
    )


@pytest.fixture
def root(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "a.py").write_text("x = 1\n")
    return project


def prepare(root, text, session=None):
    return workflow.prepare(text, root, Config(), session or Session())


def test_prepare_valid_reply(root):
    text = edit_block("a.py", "x = 1", "x = 2") + "=== WAB:note ===\nhi\n=== WAB:end ===\n" + DONE
    prepared = prepare(root, text)
    assert prepared.errors == []
    assert prepared.notes == ["hi"]
    assert [c.path for c in prepared.plan.changes] == ["a.py"]
    assert (root / "a.py").read_text() == "x = 1\n"


def test_parse_error_item(root):
    prepared = prepare(root, "=== WAB:file_move path=a.py ===\n=== WAB:end ===\n" + DONE)
    assert [e.kind for e in prepared.errors] == [repair.PARSE_ERROR]
    assert "file_move" in prepared.errors[0].message


def test_missing_done_is_a_parse_error(root):
    prepared = prepare(root, "=== WAB:file_write path=n.py ===\nx\n=== WAB:end ===\n")
    assert [e.kind for e in prepared.errors] == [repair.PARSE_ERROR]
    assert "WAB:done" in prepared.errors[0].message
    assert [c.path for c in prepared.plan.changes] == ["n.py"]


def test_truncated_block_has_one_error_only(root):
    prepared = prepare(root, "=== WAB:file_write path=n.py ===\nx\n")
    assert len(prepared.errors) == 1
    assert "truncated" in prepared.errors[0].message


def test_validation_and_search_failures_are_apply_errors(root):
    text = (
        "=== WAB:file_write path=../evil.py ===\nx\n=== WAB:end ===\n"
        + edit_block("a.py", "nope", "y")
        + DONE
    )
    errors = prepare(root, text).errors
    assert [(e.kind, e.path, e.action) for e in errors] == [
        (repair.APPLY_ERROR, "../evil.py", "file_write"),
        (repair.APPLY_ERROR, "a.py", "file_edit"),
    ]


def test_changed_file_is_stale_and_left_out_of_the_plan(root):
    session = Session(files={"a.py": hash_bytes(b"x = 0\n")})
    prepared = prepare(root, edit_block("a.py", "x = 1", "x = 2") + DONE, session)
    assert [e.kind for e in prepared.errors] == [repair.STALE]
    assert prepared.plan.changes == ()


def test_unchanged_known_file_is_not_stale(root):
    session = Session(files={"a.py": hash_bytes(b"x = 1\n")})
    prepared = prepare(root, edit_block("a.py", "x = 1", "x = 2") + DONE, session)
    assert prepared.errors == []


def test_finish_records_applied_hashes_and_marks_the_rest(root):
    (root / "b.py").write_text("b\n")
    session = Session(files={"b.py": hash_bytes(b"b\n")})
    text = (
        edit_block("a.py", "x = 1", "x = 2")
        + edit_block("b.py", "zzz", "q")
        + "=== WAB:file_write path=new.py ===\nn\n=== WAB:end ===\n"
        + DONE
    )
    prepared = prepare(root, text, session)
    applied = tuple(c for c in prepared.plan.changes if c.path == "a.py")
    (root / "a.py").write_text("x = 2\n")

    workflow.finish(root, session, prepared, applied, {"new.py": "rejected by user"})

    assert session.files["a.py"] == hash_bytes(b"x = 2\n")
    assert "a.py" not in session.not_applied
    assert "SEARCH" in session.not_applied["b.py"]
    assert "new.py" not in session.not_applied
    assert session.tokens == prepared.tokens
    assert [i.path for i in repair.load_items(root)] == ["b.py"]


def test_finish_marks_declined_existing_file(root):
    session = Session()
    prepared = prepare(root, edit_block("a.py", "x = 1", "x = 2") + DONE, session)
    workflow.finish(root, session, prepared, (), {"a.py": "rejected by user"})
    assert session.not_applied == {"a.py": "rejected by user"}


def test_finish_forgets_deleted_files(root):
    session = Session(files={"a.py": hash_bytes(b"x = 1\n")})
    prepared = prepare(root, "=== WAB:file_delete path=a.py ===\n=== WAB:end ===\n" + DONE, session)
    (root / "a.py").unlink()
    workflow.finish(root, session, prepared, prepared.plan.changes, {})
    assert session.files == {}


def build_prompt(root, items, session=None):
    prompt, _ = repair.build_repair_prompt(items, root, Config(), session or Session())
    return prompt


def test_parse_error_prompt_has_no_files(root):
    item = RepairItem(repair.PARSE_ERROR, "line 3: block has no WAB:end", "a.py", "file_edit")
    prompt = build_prompt(root, [item])
    assert "PROBLEM 1 (parse_error) file_edit a.py" in prompt
    assert "block has no WAB:end" in prompt
    assert "=== WAB:done ===" in prompt
    assert "CURRENT FILES" not in prompt
    assert "x = 1" not in prompt


def test_apply_error_prompt_has_reason_and_current_file(root):
    item = RepairItem(repair.APPLY_ERROR, "SEARCH block not found in file", "a.py", "file_edit")
    prompt = build_prompt(root, [item])
    assert "(apply_error) file_edit a.py" in prompt
    assert "SEARCH block not found in file" in prompt
    assert "CURRENT FILES\n--- FILE: a.py ---\nx = 1\n" in prompt


def test_stale_prompt_has_current_version(root):
    item = RepairItem(repair.STALE, "file changed on disk", "a.py", "file_edit")
    prompt = build_prompt(root, [item])
    assert "changed after you last saw it" in prompt
    assert "x = 1" in prompt


def test_repair_prompt_never_leaks_protected_files(root):
    (root / ".env").write_text("SECRET=1\n")
    item = RepairItem(repair.APPLY_ERROR, "path is protected", ".env", "file_write")
    assert "SECRET" not in build_prompt(root, [item])


def test_repair_prompt_lists_a_file_once(root):
    items = [
        RepairItem(repair.APPLY_ERROR, "one", "a.py", "file_edit"),
        RepairItem(repair.APPLY_ERROR, "two", "a.py", "file_edit"),
    ]
    assert build_prompt(root, items).count("--- FILE: a.py ---") == 1


def test_items_roundtrip(root):
    items = [
        RepairItem(repair.STALE, "m", "a.py", "file_edit"),
        RepairItem(repair.PARSE_ERROR, "p"),
    ]
    repair.save_items(root, items)
    assert repair.load_items(root) == items
    assert repair.load_items(root / "nowhere") == []
