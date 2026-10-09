import re
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath

from webai_bridge.core import protocol
from webai_bridge.core.actions import Action, FileEdit, FileWrite, Note
from webai_bridge.core.config import SafetyConfig

BUILTIN_PROTECTED = (".git/**", ".env*", "*.pem", "*.key", "id_rsa*", ".webai/**")

_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_BINARY_PROBE_BYTES = 8192


class PathError(ValueError):
    pass


@dataclass(frozen=True)
class ValidationError:
    message: str
    action: Action | None = None


def resolve_path(root: Path, path: str) -> Path:
    """Absolute path of `path` inside `root`, or PathError if it escapes the sandbox."""
    if not path.strip() or "\0" in path:
        raise PathError("empty or invalid path")
    if path.startswith(("/", "\\")) or _DRIVE_RE.match(path):
        raise PathError("absolute paths are not allowed")
    if ".." in re.split(r"[\\/]", path):
        raise PathError("'..' is not allowed in paths")
    root = root.resolve()
    resolved = (root / path).resolve()
    if resolved == root:
        raise PathError("path points to the project root")
    if not resolved.is_relative_to(root):
        raise PathError("path escapes the project root (symlink?)")
    return resolved


def validate(
    actions: list[Action], root: Path, safety: SafetyConfig
) -> tuple[list[Action], list[ValidationError]]:
    """Split actions into those safe to apply and the errors for the rest."""
    file_actions = [a for a in actions if not isinstance(a, Note)]
    if len(file_actions) > safety.max_actions:
        message = f"too many actions: {len(file_actions)} > max_actions={safety.max_actions}"
        return [], [ValidationError(message)]

    valid: list[Action] = []
    errors: list[ValidationError] = []
    for action in actions:
        message = None if isinstance(action, Note) else _check(action, root, safety)
        if message is None:
            valid.append(action)
        else:
            errors.append(ValidationError(message, action))
    return valid, errors


def _check(action: Action, root: Path, safety: SafetyConfig) -> str | None:
    try:
        resolved = resolve_path(root, action.path)
    except PathError as e:
        return str(e)

    patterns = BUILTIN_PROTECTED + safety.protected
    lexical = PurePosixPath(action.path.replace("\\", "/")).as_posix()
    real = resolved.relative_to(root.resolve()).as_posix()
    if _is_protected(lexical, patterns) or _is_protected(real, patterns):
        return "path is protected"

    limit = safety.max_file_kb * 1024
    if isinstance(action, FileWrite):
        if "\0" in action.content:
            return "binary content is not allowed"
        if len(action.content.encode()) > limit:
            return f"content is larger than max_file_kb={safety.max_file_kb}"
        if resolved.is_file() and _is_binary(resolved):
            return "target is a binary file"
        if _has_marker_line(action.content):
            return "content contains a WAB marker line"
    elif isinstance(action, FileEdit):
        if resolved.is_file():
            if resolved.stat().st_size > limit:
                return f"file is larger than max_file_kb={safety.max_file_kb}"
            if _is_binary(resolved):
                return "target is a binary file"
        if any(_has_marker_line(e.search + e.replace) for e in action.edits):
            return "content contains a WAB marker line"
    return None


def is_protected_path(rel: str, safety: SafetyConfig) -> bool:
    return _is_protected(PurePosixPath(rel).as_posix(), BUILTIN_PROTECTED + safety.protected)


def _is_protected(rel: str, patterns: tuple[str, ...]) -> bool:
    parts = rel.lower().split("/")
    for i in range(len(parts)):
        suffix = "/".join(parts[i:])
        for pattern in map(str.lower, patterns):
            if fnmatchcase(suffix, pattern):
                return True
            if pattern.endswith("/**") and suffix == pattern[:-3]:
                return True
    return False


def _is_binary(path: Path) -> bool:
    with path.open("rb") as f:
        return b"\0" in f.read(_BINARY_PROBE_BYTES)


def _has_marker_line(text: str) -> bool:
    return any(line.strip().startswith(protocol.MARKER_PREFIX) for line in text.splitlines())
