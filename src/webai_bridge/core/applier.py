import difflib
import json
import os
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from webai_bridge.core import history
from webai_bridge.core.actions import Action, FileDelete, FileEdit, FileWrite, Note, SearchReplace
from webai_bridge.core.validator import PathError, resolve_path


@dataclass(frozen=True)
class ApplyError:
    kind: str  # not_found | ambiguous | soft_match | missing_file | not_utf8 | path
    message: str
    action: Action


class _PlanError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


@dataclass
class FileChange:
    path: str
    target: Path
    before: str | None
    after: str | None
    crlf: bool = False
    soft: bool = False

    @property
    def diff(self) -> str:
        lines = difflib.unified_diff(
            (self.before or "").splitlines(keepends=True),
            (self.after or "").splitlines(keepends=True),
            fromfile="/dev/null" if self.before is None else f"a/{self.path}",
            tofile="/dev/null" if self.after is None else f"b/{self.path}",
        )
        return "".join(lines)


@dataclass(frozen=True)
class Plan:
    changes: tuple[FileChange, ...]
    errors: tuple[ApplyError, ...]


def build_plan(actions: list[Action], root: Path, allow_soft: bool = False) -> Plan:
    """Compute the changes in memory; nothing is written."""
    pending: dict[str, FileChange] = {}
    errors: list[ApplyError] = []
    for action in actions:
        if isinstance(action, Note):
            continue
        try:
            _plan_action(action, root, pending, allow_soft)
        except PathError as e:
            errors.append(ApplyError("path", str(e), action))
        except _PlanError as e:
            errors.append(ApplyError(e.kind, str(e), action))
    changes = tuple(c for c in pending.values() if c.before != c.after)
    return Plan(changes, tuple(errors))


def apply_plan(plan: Plan, root: Path) -> str | None:
    """Back up, write and log the plan; returns the backup id (None for an empty plan)."""
    if not plan.changes:
        return None
    backup_id = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    _write_backup(plan, root, backup_id)
    for change in plan.changes:
        if change.after is None:
            change.target.unlink(missing_ok=True)
        else:
            text = change.after.replace("\n", "\r\n") if change.crlf else change.after
            _atomic_write(change.target, text.encode("utf-8"))
    history.record(root, backup_id, [c.path for c in plan.changes])
    return backup_id


def _plan_action(
    action: FileWrite | FileEdit | FileDelete,
    root: Path,
    pending: dict[str, FileChange],
    allow_soft: bool,
) -> None:
    change = pending.get(action.path)
    if change is None:
        change = _load(action.path, resolve_path(root, action.path))

    if isinstance(action, FileWrite):
        change.after = action.content.replace("\r\n", "\n")
    elif change.after is None:
        raise _PlanError("missing_file", f"file does not exist: {action.path}")
    elif isinstance(action, FileDelete):
        change.after = None
    elif isinstance(action, FileEdit):
        text = change.after
        soft = False
        for edit in action.edits:
            text, used_soft = _replace_once(text, edit, allow_soft)
            soft = soft or used_soft
        change.after = text
        change.soft = change.soft or soft
    pending[action.path] = change


def _load(path: str, target: Path) -> FileChange:
    if not target.is_file():
        return FileChange(path, target, None, None)
    try:
        raw = target.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise _PlanError("not_utf8", f"file is not valid UTF-8: {path}") from None
    text = raw.replace("\r\n", "\n")
    return FileChange(path, target, text, text, crlf="\r\n" in raw)


def _replace_once(text: str, edit: SearchReplace, allow_soft: bool) -> tuple[str, bool]:
    search = edit.search.replace("\r\n", "\n")
    replace = edit.replace.replace("\r\n", "\n")
    count = text.count(search) if search else 0
    if count == 1:
        return text.replace(search, replace, 1), False
    if count > 1:
        raise _PlanError("ambiguous", f"SEARCH matches {count} times; add more surrounding lines")

    spans = _soft_spans(text, search)
    if len(spans) == 1:
        if not allow_soft:
            raise _PlanError("soft_match", "SEARCH matches only ignoring trailing whitespace")
        start, end = spans[0]
        return text[:start] + replace + text[end:], True
    if len(spans) > 1:
        raise _PlanError("ambiguous", f"SEARCH matches {len(spans)} times ignoring whitespace")
    raise _PlanError("not_found", "SEARCH block not found in file")


def _soft_spans(text: str, search: str) -> list[tuple[int, int]]:
    wanted = [line.rstrip() for line in search.splitlines()]
    if not wanted:
        return []
    lines = text.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    spans = []
    for i in range(len(lines) - len(wanted) + 1):
        window = lines[i : i + len(wanted)]
        if [line.rstrip() for line in window] == wanted:
            end = offsets[i + len(wanted)]
            if not search.endswith("\n"):
                end -= len(window[-1]) - len(window[-1].rstrip("\n"))
            spans.append((offsets[i], end))
    return spans


def _write_backup(plan: Plan, root: Path, backup_id: str) -> None:
    backup_dir = root / history.BACKUPS_DIR / backup_id
    files = []
    for change in plan.changes:
        existed = change.before is not None
        if existed:
            copy = backup_dir / history.BACKUP_FILES_DIR / change.path
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(change.target, copy)
        if change.after is not None:
            after = backup_dir / history.BACKUP_AFTER_DIR / change.path
            after.parent.mkdir(parents=True, exist_ok=True)
            after.write_text(change.after, encoding="utf-8")
        files.append({"path": change.path, "existed": existed})
    manifest = backup_dir / history.MANIFEST_NAME
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(
        json.dumps({"files": files, "after": True}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _atomic_write(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        if target.exists():
            shutil.copymode(target, tmp)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
