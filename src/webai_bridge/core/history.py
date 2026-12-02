import json
import os
import shutil
from datetime import datetime
from pathlib import Path

from webai_bridge.core.validator import resolve_path

WEBAI_DIR = Path(".webai")
BACKUPS_DIR = WEBAI_DIR / "backups"
HISTORY_PATH = WEBAI_DIR / "history.jsonl"
MANIFEST_NAME = "manifest.json"
BACKUP_FILES_DIR = "files"
BACKUP_AFTER_DIR = "after"


def record(root: Path, backup_id: str, paths: list[str]) -> None:
    _append(root, {"type": "apply", "id": backup_id, "time": _now(), "paths": paths})


def read_history(root: Path) -> list[dict]:
    path = root / HISTORY_PATH
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def last_apply(root: Path) -> dict | None:
    """The apply entry `undo` would restore, or None."""
    entries = read_history(root)
    undone = {e["id"] for e in entries if e["type"] == "undo"}
    pending = [e for e in entries if e["type"] == "apply" and e["id"] not in undone]
    return pending[-1] if pending else None


def recorded_changes(
    root: Path, backup_id: str
) -> tuple[list[tuple[str, str | None, str | None]], bool]:
    """(path, before, after) of each file in an apply, and whether `after` was recorded.

    Backups made before `after` snapshots existed compare with the current file instead.
    """
    backup_dir = root / BACKUPS_DIR / backup_id
    manifest = json.loads((backup_dir / MANIFEST_NAME).read_text(encoding="utf-8"))
    exact = manifest.get("after", False)
    changes = []
    for item in manifest["files"]:
        before_file = backup_dir / BACKUP_FILES_DIR / item["path"]
        before = _read(before_file) if item["existed"] else None
        after_file = backup_dir / BACKUP_AFTER_DIR / item["path"] if exact else root / item["path"]
        changes.append((item["path"], before, _read(after_file)))
    return changes, exact


def _read(path: Path) -> str | None:
    if not path.is_file():
        return None
    return path.read_bytes().decode("utf-8", errors="replace").replace("\r\n", "\n")


def undo(root: Path) -> list[str] | None:
    """Restore the last not-yet-undone apply; returns restored paths, or None if nothing to undo."""
    entry = last_apply(root)
    if entry is None:
        return None
    backup_id = entry["id"]
    backup_dir = root / BACKUPS_DIR / backup_id
    manifest = json.loads((backup_dir / MANIFEST_NAME).read_text(encoding="utf-8"))

    restored = []
    for item in manifest["files"]:
        target = resolve_path(root, item["path"])
        if item["existed"]:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup_dir / BACKUP_FILES_DIR / item["path"], target)
        else:
            target.unlink(missing_ok=True)
            _remove_empty_parents(target.parent, root.resolve())
        restored.append(item["path"])
    _append(root, {"type": "undo", "id": backup_id, "time": _now()})
    return restored


def _remove_empty_parents(directory: Path, root: Path) -> None:
    while directory != root and directory.is_relative_to(root):
        try:
            os.rmdir(directory)
        except OSError:
            return
        directory = directory.parent


def _append(root: Path, entry: dict) -> None:
    path = root / HISTORY_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")
