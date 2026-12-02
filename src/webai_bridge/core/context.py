import hashlib
import os
from dataclasses import dataclass
from functools import cache
from pathlib import Path, PurePosixPath

import tiktoken

from webai_bridge.core import contract
from webai_bridge.core.config import Config, SafetyConfig
from webai_bridge.core.selectors import manual as manual_selector
from webai_bridge.core.selectors import select_files
from webai_bridge.core.selectors.git_changed import run_git
from webai_bridge.core.session import Session, save_session
from webai_bridge.core.validator import is_protected_path, resolve_path

MANUAL_LABEL = "MANUAL CHANGES IN THIS FILE"
_BINARY_PROBE_BYTES = 8192
_WALK_SKIP_DIRS = {".git", ".webai", "__pycache__", "node_modules", "venv", ".venv"}


@dataclass(frozen=True)
class ContextFile:
    path: str
    content: str
    tokens: int
    hash: str
    label: str = ""


@dataclass(frozen=True)
class Context:
    files: tuple[ContextFile, ...]
    skills: tuple[ContextFile, ...]
    skipped: tuple[tuple[str, str], ...]
    tree: str
    full: bool


@cache
def _encoding():
    try:
        return tiktoken.get_encoding("cl100k_base")
    except OSError:
        return None


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def count_tokens(text: str) -> int:
    encoding = _encoding()
    if encoding is None:
        return (len(text) + 3) // 4
    return len(encoding.encode(text, disallowed_special=()))


def build_context(root: Path, config: Config, session: Session, manual_files: list[str]) -> Context:
    """First turn: everything selected. Later turns: only what the chat does not know yet."""
    full = session.turn == 0
    selected = select_files(config.context.selectors, root, manual_files)
    manual = set(manual_selector.select(root, manual_files))
    known_only = [p for p in session.files if p not in selected]

    files: list[ContextFile] = []
    skipped: list[tuple[str, str]] = []
    budget = config.context.max_tokens
    for path in [*selected, *known_only]:
        try:
            file = load_file(root, path, config.safety)
        except ValueError as e:
            if path in selected:
                skipped.append((path, str(e)))
            continue
        known_hash = session.files.get(path)
        unchanged = known_hash == file.hash and path not in session.not_applied
        if not full and path not in manual and unchanged:
            continue
        file = _with_label(file, session)
        if file.tokens > budget:
            skipped.append((path, f"over token budget (max_tokens={config.context.max_tokens})"))
            continue
        budget -= file.tokens
        files.append(file)

    skills = []
    if full:
        for path in config.context.skills:
            try:
                skills.append(load_file(root, path, config.safety))
            except ValueError as e:
                skipped.append((path, str(e)))
    tree = project_tree(root, config.safety) if full else ""
    return Context(tuple(files), tuple(skills), tuple(skipped), tree, full)


def refresh_context(
    root: Path, config: Config, session: Session, manual_files: list[str]
) -> Context:
    """Everything the chat knows plus the given files, all freshly read."""
    paths = list(dict.fromkeys([*select_files((), root, manual_files), *session.files]))
    files: list[ContextFile] = []
    skipped: list[tuple[str, str]] = []
    for path in paths:
        try:
            files.append(_with_label(load_file(root, path, config.safety), session))
        except ValueError as e:
            skipped.append((path, str(e)))
    return Context(tuple(files), (), tuple(skipped), "", False)


def build_prompt(context: Context, session: Session, task: str) -> str:
    header = f"[WAB session: {session.name}, turn {session.turn + 1}]"
    files = format_files(context.files)
    if context.full:
        return contract.full_prompt(header, context.tree, files, format_files(context.skills), task)
    return contract.followup_prompt(header, files, task)


def record_prompt(root: Path, session: Session, context: Context, prompt: str) -> int:
    """Count the prompt as sent to the chat; returns its tokens."""
    tokens = count_tokens(prompt)
    session.record_turn({f.path: f.hash for f in context.files}, tokens)
    save_session(root, session)
    return tokens


def build_refresh_prompt(context: Context, session: Session) -> str:
    header = f"[WAB session: {session.name}, turn {session.turn + 1}]"
    changes = "\n".join(f"- {path}: {outcome}" for path, outcome in session.changes.items())
    return contract.refresh_prompt(header, changes, format_files(context.files))


def build_reminder(session: Session) -> str:
    return f"[WAB session: {session.name}]\n{contract.REMINDER}"


def format_files(files: tuple[ContextFile, ...]) -> str:
    blocks = []
    for file in files:
        label = f" [{file.label}]" if file.label else ""
        body = file.content if file.content.endswith("\n") else file.content + "\n"
        blocks.append(f"--- FILE: {file.path}{label} ---\n{body}--- END FILE ---\n")
    return "\n".join(blocks)


def project_files(root: Path, safety: SafetyConfig) -> list[str]:
    listed = run_git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    if listed is None:
        paths = _walk(root)
    else:
        paths = [p for p in listed.decode("utf-8", errors="replace").split("\0") if p]
    return sorted(p for p in paths if (root / p).is_file() and not is_protected_path(p, safety))


def project_tree(root: Path, safety: SafetyConfig) -> str:
    paths = project_files(root, safety)
    lines = []
    printed: set[tuple[str, ...]] = set()
    for path in paths:
        parts = PurePosixPath(path).parts
        for depth in range(1, len(parts)):
            directory = parts[:depth]
            if directory not in printed:
                printed.add(directory)
                lines.append(f"{'  ' * (depth - 1)}{directory[-1]}/")
        lines.append(f"{'  ' * (len(parts) - 1)}{parts[-1]}")
    return "\n".join(lines)


def _walk(root: Path) -> list[str]:
    paths = []
    for directory, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _WALK_SKIP_DIRS]
        paths += [(Path(directory) / n).relative_to(root).as_posix() for n in names]
    return paths


def _with_label(file: ContextFile, session: Session) -> ContextFile:
    if file.path in session.not_applied:
        label = f"NOT-APPLIED: {session.not_applied[file.path]}"
    elif session.files.get(file.path, file.hash) != file.hash:
        label = MANUAL_LABEL
    else:
        return file
    return ContextFile(file.path, file.content, file.tokens, file.hash, label)


def load_file(root: Path, path: str, safety: SafetyConfig) -> ContextFile:
    """Read a file for the prompt; ValueError (with a readable reason) if it must not be sent."""
    target = resolve_path(root, path)
    if is_protected_path(path, safety):
        raise ValueError("path is protected")
    if not target.is_file():
        raise ValueError("not a file")
    if target.stat().st_size > safety.max_file_kb * 1024:
        raise ValueError(f"larger than max_file_kb={safety.max_file_kb}")
    data = target.read_bytes()
    if b"\0" in data[:_BINARY_PROBE_BYTES]:
        raise ValueError("binary file")
    try:
        content = data.decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        raise ValueError("not valid UTF-8") from None
    return ContextFile(path, content, count_tokens(content), hash_bytes(data))
