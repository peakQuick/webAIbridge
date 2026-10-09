from dataclasses import dataclass
from pathlib import Path

from webai_bridge.core import repair
from webai_bridge.core.actions import Action, FileDelete, FileEdit, FileWrite, Note
from webai_bridge.core.applier import FileChange, Plan, build_plan
from webai_bridge.core.config import Config
from webai_bridge.core.context import count_tokens, hash_bytes
from webai_bridge.core.parser import ParseError, ParseResult, parse
from webai_bridge.core.repair import RepairItem
from webai_bridge.core.session import Session, save_session
from webai_bridge.core.validator import PathError, resolve_path, validate

_ACTION_NAMES = {FileWrite: "file_write", FileEdit: "file_edit", FileDelete: "file_delete"}


@dataclass
class Prepared:
    parsed: ParseResult
    notes: list[str]
    plan: Plan
    errors: list[RepairItem]
    tokens: int


def prepare(
    text: str, root: Path, config: Config, session: Session, allow_soft: bool = False
) -> Prepared:
    """Parse, validate, check staleness and plan; nothing is written."""
    parsed = parse(text)
    errors = [
        RepairItem(repair.PARSE_ERROR, _parse_message(e), e.path, e.action) for e in parsed.errors
    ]
    if not parsed.complete and not any(e.truncated for e in parsed.errors):
        errors.append(
            RepairItem(
                repair.PARSE_ERROR,
                "reply has no WAB:done marker (possibly cut off); resend the missing blocks",
            )
        )

    valid, invalid = validate(parsed.actions, root, config.safety)
    errors += [_item(repair.APPLY_ERROR, e.message, e.action) for e in invalid]

    fresh = []
    for action in valid:
        if not isinstance(action, Note) and _is_stale(action, root, session):
            message = "file changed on disk since the chat last saw it"
            errors.append(_item(repair.STALE, message, action))
        else:
            fresh.append(action)

    plan = build_plan(fresh, root, allow_soft)
    errors += [_item(repair.APPLY_ERROR, e.message, e.action) for e in plan.errors]
    notes = [a.text for a in valid if isinstance(a, Note)]
    return Prepared(parsed, notes, plan, errors, count_tokens(text))


def finish(
    root: Path,
    session: Session,
    prepared: Prepared,
    applied: tuple[FileChange, ...],
    declined: dict[str, str],
) -> None:
    """Update what the chat is believed to know and store the problems for `wab repair`."""
    for change in applied:
        if change.after is None:
            session.files.pop(change.path, None)
        else:
            session.files[change.path] = hash_bytes(change.target.read_bytes())
        session.not_applied.pop(change.path, None)
        session.changes[change.path] = "applied"

    applied_paths = {c.path for c in applied}
    reasons = {c.path: declined.get(c.path, "not applied") for c in prepared.plan.changes}
    reasons.update({i.path: i.message for i in prepared.errors if i.path})
    for path, reason in reasons.items():
        if path in applied_paths:
            continue
        session.changes[path] = f"not applied: {reason}"
        if _exists(root, path):
            session.not_applied[path] = reason

    session.tokens += prepared.tokens
    save_session(root, session)
    repair.save_items(root, prepared.errors)


def _item(kind: str, message: str, action: Action | None) -> RepairItem:
    if action is None or isinstance(action, Note):
        return RepairItem(kind, message)
    return RepairItem(kind, message, action.path, _ACTION_NAMES[type(action)])


def _parse_message(error: ParseError) -> str:
    return f"line {error.line}: {error.message}"


def _is_stale(action: FileWrite | FileEdit | FileDelete, root: Path, session: Session) -> bool:
    known = session.files.get(action.path)
    target = resolve_path(root, action.path)
    return known is not None and target.is_file() and hash_bytes(target.read_bytes()) != known


def _exists(root: Path, path: str) -> bool:
    try:
        return resolve_path(root, path).is_file()
    except PathError:
        return False
