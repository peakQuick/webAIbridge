import subprocess

import pytest

from webai_bridge.core import context, contract
from webai_bridge.core.config import Config, ContextConfig, SafetyConfig
from webai_bridge.core.selectors import git_changed, select_files
from webai_bridge.core.session import Session, load_session, save_session


@pytest.fixture
def root(tmp_path):
    project = tmp_path / "project"
    (project / "src").mkdir(parents=True)
    (project / "src" / "a.py").write_text("a = 1\n")
    (project / "src" / "b.py").write_text("b = 2\n")
    (project / "README.md").write_text("# hi\n")
    return project


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def build(root, session, manual=(), config=None):
    return context.build_context(root, config or Config(), session, list(manual))


def sent(ctx):
    return {f.path: f.hash for f in ctx.files}


def test_selector_manual_normalizes_paths(root):
    paths = select_files(("manual",), root, ["./src/a.py", str(root / "src" / "b.py"), "src/a.py"])
    assert paths == ["src/a.py", "src/b.py"]


def test_selector_git_changed_without_git_is_empty(root):
    assert git_changed.select(root) == []
    assert select_files(("manual", "git_changed"), root, ["README.md"]) == ["README.md"]


def test_selector_git_changed_lists_modified_and_untracked(root):
    git(root, "init")
    git(root, "add", ".")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "init")
    (root / "src" / "a.py").write_text("a = 2\n")
    (root / "new.py").write_text("n\n")
    (root / "src" / "b.py").unlink()
    assert sorted(git_changed.select(root)) == ["new.py", "src/a.py"]


def test_selector_git_changed_follows_renames(root):
    git(root, "init")
    git(root, "add", ".")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-m", "init")
    git(root, "mv", "README.md", "DOCS.md")
    assert git_changed.select(root) == ["DOCS.md"]


def test_first_turn_is_full(root):
    ctx = build(root, Session(), ["src/a.py"])
    assert ctx.full
    assert [f.path for f in ctx.files] == ["src/a.py"]
    assert ctx.tree == "README.md\nsrc/\n  a.py\n  b.py"


def test_prompt_first_turn_has_contract_tree_files_and_task(root):
    session = Session(name="chat1")
    ctx = build(root, session, ["src/a.py"])
    prompt = context.build_prompt(ctx, session, "do the thing")
    assert prompt.startswith("[WAB session: chat1, turn 1]")
    assert "OUTPUT RULES" in prompt
    assert "PROJECT TREE\nREADME.md" in prompt
    assert "--- FILE: src/a.py ---\na = 1\n--- END FILE ---" in prompt
    assert prompt.endswith("TASK\ndo the thing")


def test_second_turn_sends_only_the_delta(root):
    session = Session()
    first = build(root, session, ["src/a.py"])
    session.record_turn(sent(first), 100)

    second = build(root, session)
    assert not second.full
    assert second.files == ()
    assert second.tree == ""
    prompt = context.build_prompt(second, session, "next")
    assert "OUTPUT RULES" not in prompt
    assert "REMINDER" in prompt
    assert "CONTEXT FILES" not in prompt
    assert "[WAB session: default, turn 2]" in prompt


def test_manual_files_are_always_resent_fresh(root):
    session = Session()
    session.record_turn(sent(build(root, session, ["src/a.py"])), 1)
    second = build(root, session, ["src/a.py"])
    assert [f.path for f in second.files] == ["src/a.py"]
    assert second.files[0].label == ""


def test_changed_known_file_is_resent_and_marked(root):
    session = Session()
    session.record_turn(sent(build(root, session, ["src/a.py", "src/b.py"])), 1)
    (root / "src" / "a.py").write_text("a = 99\n")

    second = build(root, session)
    assert [(f.path, f.label) for f in second.files] == [("src/a.py", context.MANUAL_LABEL)]
    prompt = context.build_prompt(second, session, "t")
    assert "--- FILE: src/a.py [MANUAL CHANGES IN THIS FILE] ---\na = 99" in prompt


def test_not_applied_mark_wins_and_is_cleared_after_sending(root):
    session = Session()
    session.record_turn(sent(build(root, session, ["src/a.py"])), 1)
    session.not_applied["src/a.py"] = "SEARCH not found"
    (root / "src" / "a.py").write_text("a = 5\n")

    second = build(root, session)
    assert second.files[0].label == "NOT-APPLIED: SEARCH not found"
    session.record_turn(sent(second), 1)
    assert session.not_applied == {}
    assert build(root, session).files == ()


def test_new_selected_file_joins_the_delta(root):
    git(root, "init")
    session = Session()
    session.record_turn(sent(build(root, session)), 1)
    (root / "new.py").write_text("n\n")
    ctx = build(root, session)
    assert [f.path for f in ctx.files] == ["new.py"]


def test_token_budget_skips_files_but_keeps_priority_order(root):
    big = "word " * 500
    (root / "big.txt").write_text(big)
    config = Config(context=ContextConfig(max_tokens=100))
    ctx = build(root, Session(), ["src/a.py", "big.txt"], config)
    assert [f.path for f in ctx.files] == ["src/a.py"]
    assert ctx.skipped[0][0] == "big.txt"
    assert "token budget" in ctx.skipped[0][1]


@pytest.mark.parametrize(
    ("name", "content", "reason"),
    [
        (".env", b"SECRET=1", "protected"),
        ("bin.dat", b"\0\1\2", "binary"),
        ("latin.txt", b"\xff\xfe", "UTF-8"),
        ("huge.txt", b"x" * 2048, "max_file_kb"),
    ],
)
def test_files_that_must_not_be_sent_are_skipped(root, name, content, reason):
    (root / name).write_bytes(content)
    config = Config(safety=SafetyConfig(max_file_kb=1))
    ctx = build(root, Session(), [name], config)
    assert ctx.files == ()
    assert reason in ctx.skipped[0][1]


def test_path_outside_root_is_skipped(root):
    ctx = build(root, Session(), ["../x.py", "missing.py"])
    assert ctx.files == ()
    assert len(ctx.skipped) == 2


def test_protected_files_are_not_in_the_tree(root):
    (root / ".env").write_text("SECRET=1\n")
    assert ".env" not in context.project_tree(root, SafetyConfig())


def test_tree_skips_gitignored_files_in_git_projects(root):
    git(root, "init")
    (root / ".gitignore").write_text("src/b.py\n")
    assert "b.py" not in context.project_tree(root, SafetyConfig())


def test_tree_without_git_skips_cache_dirs(root):
    (root / "__pycache__").mkdir()
    (root / "__pycache__" / "x.pyc").write_bytes(b"x")
    assert "pycache" not in context.project_tree(root, SafetyConfig())


def test_skills_are_included_on_the_first_turn_only(root):
    (root / "skill.md").write_text("be nice\n")
    config = Config(context=ContextConfig(skills=("skill.md",)))
    session = Session()
    first = build(root, session, config=config)
    assert "SKILLS\n--- FILE: skill.md ---\nbe nice" in context.build_prompt(first, session, "t")
    session.record_turn({}, 1)
    assert build(root, session, config=config).skills == ()


def test_missing_skill_is_reported(root):
    config = Config(context=ContextConfig(skills=("nope.md",)))
    ctx = build(root, Session(), config=config)
    assert ctx.skills == ()
    assert ctx.skipped[0][0] == "nope.md"


def test_crlf_files_are_sent_with_lf(root):
    (root / "w.txt").write_bytes(b"a\r\nb\r\n")
    assert build(root, Session(), ["w.txt"]).files[0].content == "a\nb\n"


def test_refresh_resends_known_and_given_files(root):
    session = Session()
    session.record_turn(sent(build(root, session, ["src/a.py"])), 1)
    ctx = context.refresh_context(root, Config(), session, ["README.md"])
    assert [f.path for f in ctx.files] == ["README.md", "src/a.py"]
    prompt = context.build_refresh_prompt(ctx, session)
    assert contract.REFRESH_NOTE in prompt
    assert "OUTPUT RULES" not in prompt
    assert "WAB CHANGES" not in prompt


def test_refresh_labels_files_like_build(root):
    session = Session()
    session.record_turn(sent(build(root, session, ["src/a.py", "src/b.py", "README.md"])), 1)
    (root / "src" / "a.py").write_text("a = 99\n")
    (root / "src" / "b.py").write_text("b = 77\n")
    session.not_applied["src/b.py"] = "rejected by user"

    ctx = context.refresh_context(root, Config(), session, [])
    labels = {f.path: f.label for f in ctx.files}
    assert labels == {
        "README.md": "",
        "src/a.py": context.MANUAL_LABEL,
        "src/b.py": "NOT-APPLIED: rejected by user",
    }
    prompt = context.build_refresh_prompt(ctx, session)
    assert "--- FILE: src/b.py [NOT-APPLIED: rejected by user] ---\nb = 77" in prompt


def test_contract_explains_the_labels():
    for text in (contract.RULES, contract.REMINDER, contract.REFRESH_NOTE):
        assert "[NOT-APPLIED: reason]" in text
        assert f"[{context.MANUAL_LABEL}]" in text


def test_contract_and_reminder_state_the_source_of_truth_rules():
    for text in (contract.RULES, contract.REMINDER):
        assert "single source of truth" in text
        assert "not applied" in text
        assert "without a TASK" in text
    assert (
        "stateless about the history of edits, stateful about the input context" in contract.RULES
    )
    assert "Context received." in contract.REFRESH_NOTE


def test_reminder_has_format_rules_but_no_project_data(root):
    text = context.build_reminder(Session(name="x"))
    assert "=== WAB:done ===" in text
    assert "PROJECT TREE" not in text


def test_session_roundtrip_and_name_validation(root):
    session = Session(name="chat-2")
    session.record_turn({"a.py": "h"}, 42)
    session.not_applied["a.py"] = "why"
    save_session(root, session)
    assert load_session(root, "chat-2") == session
    assert load_session(root, "fresh") == Session(name="fresh")
    with pytest.raises(ValueError, match="invalid session name"):
        load_session(root, "../evil")


def test_count_tokens_falls_back_offline_and_caches(monkeypatch):
    import tiktoken

    calls = 0

    def fail(*args, **kwargs):
        nonlocal calls
        calls += 1
        raise OSError("offline")

    context._encoding.cache_clear()
    monkeypatch.setattr(tiktoken, "get_encoding", fail)

    assert context.count_tokens("") == 0
    assert context.count_tokens("hello world") == 3
    assert context.count_tokens("abcd") == 1
    assert calls == 1


def test_count_tokens_uses_tiktoken_when_available(monkeypatch):
    import tiktoken

    class FakeEncoding:
        def encode(self, text: str, disallowed_special=()):
            return text.split()

    context._encoding.cache_clear()
    monkeypatch.setattr(tiktoken, "get_encoding", lambda name: FakeEncoding())

    assert context.count_tokens("one two three") == 3
