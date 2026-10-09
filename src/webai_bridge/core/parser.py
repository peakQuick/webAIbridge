from dataclasses import dataclass, field

from webai_bridge.core import protocol
from webai_bridge.core.actions import (
    Action,
    FileDelete,
    FileEdit,
    FileWrite,
    Note,
    SearchReplace,
)


@dataclass(frozen=True)
class ParseError:
    message: str
    line: int
    action: str | None = None
    path: str | None = None
    truncated: bool = False


@dataclass
class ParseResult:
    actions: list[Action] = field(default_factory=list)
    rest_text: str = ""
    errors: list[ParseError] = field(default_factory=list)
    complete: bool = False


@dataclass
class _Block:
    name: str
    path: str | None
    line: int
    body: list[str] = field(default_factory=list)


def parse(text: str) -> ParseResult:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    skipped = _wrapper_lines(lines)
    result = ParseResult()
    rest: list[str] = []
    block: _Block | None = None

    def close_unterminated(block: _Block) -> None:
        result.errors.append(
            ParseError(
                "block has no WAB:end (response possibly truncated)",
                block.line,
                block.name,
                block.path,
                truncated=True,
            )
        )

    for number, line in enumerate(lines, start=1):
        if number - 1 in skipped:
            continue
        marker = protocol.MARKER_RE.match(line.strip())
        if block is not None:
            if marker is None:
                block.body.append(line)
                continue
            if marker["name"] == protocol.END:
                _build(block, result)
                block = None
                continue
            close_unterminated(block)
            block = None
        if marker is None:
            if line.strip().startswith(protocol.MARKER_PREFIX):
                result.errors.append(ParseError(f"malformed marker: {line.strip()}", number))
            else:
                rest.append(line)
        elif marker["name"] == protocol.DONE:
            result.complete = True
        elif marker["name"] == protocol.END:
            result.errors.append(ParseError("WAB:end without an open block", number))
        else:
            block = _Block(marker["name"], marker["path"], number)

    if block is not None:
        close_unterminated(block)
    result.rest_text = "\n".join(rest).strip()
    return result


def _wrapper_lines(lines: list[str]) -> set[int]:
    """Indexes of the opening/closing ``` lines wrapping the WAB blocks."""
    markers = [i for i, line in enumerate(lines) if protocol.MARKER_RE.match(line.strip())]
    if not markers:
        return set()
    opener = next((i for i in range(markers[0] - 1, -1, -1) if lines[i].strip()), None)
    opening = opener is not None and protocol.FENCE_RE.match(lines[opener].strip())
    if not opening:
        return set()
    skipped = {opener}
    ticks = len(opening["ticks"])
    for i in range(markers[-1] + 1, len(lines)):
        stripped = lines[i].strip()
        if len(stripped) >= ticks and not stripped.strip("`"):
            skipped.add(i)
            break
    return skipped


def _build(block: _Block, result: ParseResult) -> None:
    def fail(message: str) -> None:
        result.errors.append(ParseError(message, block.line, block.name, block.path))

    if block.name not in protocol.ACTIONS:
        fail(f"unknown action: {block.name}")
        return
    if block.name in protocol.PATH_ACTIONS and not block.path:
        fail("missing path")
        return

    body = block.body
    if block.name == protocol.FILE_WRITE:
        result.actions.append(FileWrite(block.path, _join(body)))
    elif block.name == protocol.FILE_DELETE:
        if any(line.strip() for line in body):
            fail("file_delete must have an empty body")
            return
        result.actions.append(FileDelete(block.path))
    elif block.name == protocol.NOTE:
        result.actions.append(Note("\n".join(body).strip()))
    else:
        edits, error = _parse_edits(body)
        if error:
            fail(error)
        else:
            result.actions.append(FileEdit(block.path, edits))


def _parse_edits(body: list[str]) -> tuple[tuple[SearchReplace, ...], str | None]:
    edits: list[SearchReplace] = []
    state = "outside"
    search: list[str] = []
    replace: list[str] = []
    for line in body:
        stripped = line.rstrip()
        if state == "outside":
            if stripped == protocol.SEARCH_MARKER:
                state = "search"
                search, replace = [], []
            elif stripped:
                return (), f"unexpected text outside SEARCH/REPLACE: {stripped}"
        elif state == "search":
            if stripped == protocol.DIVIDER_MARKER:
                state = "replace"
            else:
                search.append(line)
        elif stripped == protocol.REPLACE_MARKER:
            if not search:
                return (), "empty SEARCH"
            edits.append(SearchReplace(_join(search), _join(replace)))
            state = "outside"
        else:
            replace.append(line)
    if state != "outside":
        return (), "unterminated SEARCH/REPLACE pair"
    if not edits:
        return (), "file_edit has no SEARCH/REPLACE pairs"
    return tuple(edits), None


def _join(lines: list[str]) -> str:
    return "".join(f"{line}\n" for line in lines)
