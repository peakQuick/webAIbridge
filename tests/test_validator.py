import pytest

from webai_bridge.core.actions import FileDelete, FileEdit, FileWrite, Note, SearchReplace
from webai_bridge.core.config import SafetyConfig
from webai_bridge.core.validator import validate


@pytest.fixture
def root(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    return project


def check(action, root, safety=None):
    valid, errors = validate([action], root, safety or SafetyConfig())
    return valid, [e.message for e in errors]


def test_normal_paths_are_valid(root):
    actions = [FileWrite("src/new.py", "x = 1\n"), FileDelete("old.py"), Note("hi")]
    valid, errors = validate(actions, root, SafetyConfig())
    assert valid == actions
    assert errors == []


def test_parent_traversal_is_rejected(root):
    assert check(FileWrite("../evil.py", "x"), root)[1] == ["'..' is not allowed in paths"]


def test_nested_parent_traversal_is_rejected(root):
    assert check(FileWrite("src/../../evil.py", "x"), root)[1] == ["'..' is not allowed in paths"]


def test_backslash_parent_traversal_is_rejected(root):
    assert check(FileWrite("src\\..\\..\\evil.py", "x"), root)[1] == [
        "'..' is not allowed in paths"
    ]


@pytest.mark.parametrize("path", ["/etc/passwd", "\\windows\\x", "C:\\x.py", "c:/x.py"])
def test_absolute_paths_are_rejected(root, path):
    assert check(FileWrite(path, "x"), root)[1] == ["absolute paths are not allowed"]


@pytest.mark.parametrize("path", ["", "   ", "a\0b.py"])
def test_empty_or_invalid_paths_are_rejected(root, path):
    assert check(FileWrite(path, "x"), root)[1] == ["empty or invalid path"]


def test_project_root_is_rejected(root):
    assert check(FileDelete("."), root)[1] == ["path points to the project root"]


def test_symlinked_directory_pointing_outside_is_rejected(root, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "link").symlink_to(outside, target_is_directory=True)
    valid, errors = check(FileWrite("link/x.py", "x"), root)
    assert valid == []
    assert errors == ["path escapes the project root (symlink?)"]


def test_symlinked_file_pointing_outside_is_rejected(root, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("s")
    (root / "link.txt").symlink_to(secret)
    message = "path escapes the project root (symlink?)"
    assert check(FileWrite("link.txt", "x"), root)[1] == [message]


def test_symlink_to_protected_file_inside_project_is_rejected(root):
    (root / ".env").write_text("KEY=1")
    (root / "innocent.txt").symlink_to(root / ".env")
    assert check(FileWrite("innocent.txt", "x"), root)[1] == ["path is protected"]


@pytest.mark.parametrize(
    "path",
    [
        ".git/config",
        ".git/hooks/pre-commit",
        ".git",
        ".env",
        ".env.local",
        "sub/.env",
        "certs/server.pem",
        "deploy.key",
        "id_rsa",
        "id_rsa.pub",
        ".webai/config.toml",
        ".webai/backups/x/manifest.json",
        "./.env",
        "sub/.git/config",
        ".ENV",
    ],
)
def test_protected_paths_are_rejected(root, path):
    assert check(FileWrite(path, "x"), root)[1] == ["path is protected"]


def test_protected_applies_to_edit_and_delete(root):
    edit = FileEdit(".env", (SearchReplace("a", "b"),))
    assert check(edit, root)[1] == ["path is protected"]
    assert check(FileDelete(".git/HEAD"), root)[1] == ["path is protected"]


def test_protected_patterns_from_config_extend_builtin(root):
    safety = SafetyConfig(protected=("secrets/**",))
    assert check(FileWrite("secrets/a.txt", "x"), root, safety)[1] == ["path is protected"]
    assert check(FileWrite(".env", "x"), root, safety)[1] == ["path is protected"]


def test_similar_names_are_not_protected(root):
    for path in ["environment.py", "src/gitignore.txt", "keys.py", ".github/ci.yml"]:
        assert check(FileWrite(path, "x"), root)[1] == []


def test_content_over_max_file_kb_is_rejected(root):
    safety = SafetyConfig(max_file_kb=1)
    assert check(FileWrite("a.txt", "x" * 1024), root, safety)[1] == []
    message = "content is larger than max_file_kb=1"
    assert check(FileWrite("a.txt", "x" * 1025), root, safety)[1] == [message]


def test_size_limit_counts_bytes_not_characters(root):
    safety = SafetyConfig(max_file_kb=1)
    assert check(FileWrite("a.txt", "я" * 600), root, safety)[1] == [
        "content is larger than max_file_kb=1"
    ]


def test_editing_file_over_limit_is_rejected(root):
    (root / "big.txt").write_text("x" * 2048)
    safety = SafetyConfig(max_file_kb=1)
    edit = FileEdit("big.txt", (SearchReplace("x", "y"),))
    assert check(edit, root, safety)[1] == ["file is larger than max_file_kb=1"]


def test_binary_content_is_rejected(root):
    assert check(FileWrite("a.bin", "ab\0cd"), root)[1] == ["binary content is not allowed"]


def test_overwriting_binary_file_is_rejected(root):
    (root / "img.png").write_bytes(b"\x89PNG\0\0data")
    assert check(FileWrite("img.png", "text"), root)[1] == ["target is a binary file"]


def test_editing_binary_file_is_rejected(root):
    (root / "img.png").write_bytes(b"\x89PNG\0\0data")
    edit = FileEdit("img.png", (SearchReplace("a", "b"),))
    assert check(edit, root)[1] == ["target is a binary file"]


def test_marker_line_in_write_content_is_rejected(root):
    content = "a = 1\n=== WAB:file_write path=x ===\nb = 2\n"
    assert check(FileWrite("a.py", content), root)[1] == ["content contains a WAB marker line"]


def test_marker_line_in_edit_is_rejected(root):
    edit = FileEdit("a.py", (SearchReplace("x\n", "  === WAB:done ===\n"),))
    assert check(edit, root)[1] == ["content contains a WAB marker line"]


def test_marker_text_inside_a_line_is_allowed(root):
    assert check(FileWrite("a.py", 'print("=== WAB: x")\n'), root)[1] == []


def test_too_many_actions_rejects_everything(root):
    safety = SafetyConfig(max_actions=2)
    actions = [FileWrite(f"f{i}.py", "x") for i in range(3)] + [Note("n")]
    valid, errors = validate(actions, root, safety)
    assert valid == []
    assert [e.message for e in errors] == ["too many actions: 3 > max_actions=2"]


def test_notes_do_not_count_toward_max_actions(root):
    safety = SafetyConfig(max_actions=1)
    actions = [FileWrite("a.py", "x"), Note("1"), Note("2")]
    valid, errors = validate(actions, root, safety)
    assert valid == actions
    assert errors == []


def test_invalid_action_does_not_block_others(root):
    good = FileWrite("ok.py", "x")
    bad = FileWrite("../bad.py", "x")
    valid, errors = validate([bad, good], root, SafetyConfig())
    assert valid == [good]
    assert [e.action for e in errors] == [bad]
