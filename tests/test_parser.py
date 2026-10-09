from pathlib import Path

from webai_bridge.core.actions import FileDelete, FileEdit, FileWrite, Note, SearchReplace
from webai_bridge.core.parser import parse

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> str:
    return (FIXTURES / name).read_bytes().decode()


def test_fenced_response_with_chatter_outside():
    result = parse(load("fenced.txt"))
    assert result.actions == [
        FileWrite("src/main.py", 'def main():\n    print("hi")\n'),
        Note("Done it."),
    ]
    assert result.errors == []
    assert result.complete
    assert result.rest_text == "Sure! Here is the change:\n\nHope that helps!"


def test_chatter_between_blocks_goes_to_rest_text():
    result = parse(load("chatter.txt"))
    assert result.actions == [FileWrite("a.py", "x = 1\n"), FileDelete("old.py")]
    assert result.rest_text == "Thinking out loud first.\n\nSome chatter between blocks."
    assert result.complete


def test_four_backtick_wrapper_keeps_inner_fences_in_content():
    result = parse(load("nested_fence.txt"))
    assert result.actions == [
        FileWrite("README.md", "# Title\n```python\nprint(1)\n```\n"),
    ]
    assert result.rest_text == ""
    assert result.complete


def test_truncated_response():
    result = parse(load("truncated.txt"))
    assert result.actions == [FileWrite("a.py", "x = 1\n")]
    assert not result.complete
    assert len(result.errors) == 1
    error = result.errors[0]
    assert error.truncated
    assert (error.action, error.path, error.line) == ("file_write", "b.py", 5)


def test_crlf_is_normalized_to_lf():
    result = parse(load("crlf.txt"))
    assert result.actions == [FileWrite("win.py", "line1\nline2\n")]
    assert result.complete


def test_empty_blocks():
    result = parse(load("empty_blocks.txt"))
    assert result.actions == [FileWrite("empty.txt", ""), Note(""), FileDelete("x.py")]
    assert result.errors == []


def test_unknown_action_and_missing_path_do_not_stop_other_blocks():
    result = parse(load("broken_blocks.txt"))
    assert result.actions == [FileWrite("ok.py", "ok = True\n")]
    assert [(e.message, e.action, e.line) for e in result.errors] == [
        ("unknown action: file_move", "file_move", 1),
        ("missing path", "file_write", 4),
    ]
    assert result.rest_text == ""


def test_multiple_search_replace_pairs():
    result = parse(load("multi_pairs.txt"))
    assert result.actions == [
        FileEdit(
            "u.py",
            (
                SearchReplace("def a():\n    pass\n", "def a():\n    return 1\n"),
                SearchReplace("x = 1\n", ""),
            ),
        )
    ]
    assert result.errors == []


def test_block_without_end_is_closed_by_next_marker():
    result = parse(load("missing_end.txt"))
    assert result.actions == [FileWrite("b.py", "b = 2\n")]
    errors = [(e.action, e.path, e.truncated) for e in result.errors]
    assert errors == [("file_write", "a.py", True)]
    assert result.complete


def test_broken_edit_blocks_are_errors():
    result = parse(load("bad_edits.txt"))
    assert result.actions == []
    assert [(e.path, e.message) for e in result.errors] == [
        ("u.py", "unterminated SEARCH/REPLACE pair"),
        ("v.py", "unexpected text outside SEARCH/REPLACE: just prose"),
    ]


def test_plain_text_without_blocks():
    result = parse("I cannot do that.")
    assert result.actions == []
    assert result.rest_text == "I cannot do that."
    assert not result.complete


def test_malformed_marker_is_reported():
    result = parse("=== WAB:file_write path=a.py\nx\n=== WAB:end ===\n")
    assert result.actions == []
    assert [e.message for e in result.errors][0].startswith("malformed marker")
