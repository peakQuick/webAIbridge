import json
from dataclasses import asdict, dataclass
from pathlib import Path

from webai_bridge.core import context, contract
from webai_bridge.core.config import Config
from webai_bridge.core.session import Session

LAST_APPLY_PATH = Path(".webai") / "last_apply.json"

PARSE_ERROR = "parse_error"
APPLY_ERROR = "apply_error"
STALE = "stale"

_INSTRUCTIONS = {
    PARSE_ERROR: "The block is malformed. Resend it in the correct format.",
    APPLY_ERROR: "The block could not be applied. Resend a corrected version.",
    STALE: (
        "The file changed after you last saw it. Its current version is below. "
        "Rewrite the block against that version."
    ),
}


@dataclass(frozen=True)
class RepairItem:
    kind: str
    message: str
    path: str | None = None
    action: str | None = None


def save_items(root: Path, items: list[RepairItem]) -> None:
    path = root / LAST_APPLY_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([asdict(i) for i in items], ensure_ascii=False, indent=2), "utf-8")


def load_items(root: Path) -> list[RepairItem]:
    path = root / LAST_APPLY_PATH
    if not path.exists():
        return []
    return [RepairItem(**item) for item in json.loads(path.read_text(encoding="utf-8"))]


def build_repair_prompt(
    items: list[RepairItem], root: Path, config: Config, session: Session
) -> tuple[str, list[context.ContextFile]]:
    """Prompt with only the contract reminder, the problems and the files they need."""
    sections = [
        f"[WAB session: {session.name}, turn {session.turn + 1}]",
        contract.REMINDER,
        "Some blocks of your previous reply could not be applied.",
        "Send ONLY corrected versions of these blocks, in the same format, "
        "ending with === WAB:done ===. Do not resend blocks that were applied.\n",
    ]
    for number, item in enumerate(items, start=1):
        target = " ".join(part for part in (item.action, item.path) if part)
        sections.append(f"PROBLEM {number} ({item.kind}) {target}".rstrip())
        sections.append(f"{item.message}\n{_INSTRUCTIONS[item.kind]}\n")

    files = _current_files(items, root, config)
    if files:
        sections.append("CURRENT FILES\n" + context.format_files(tuple(files)))
    return "\n".join(sections), files


def _current_files(
    items: list[RepairItem], root: Path, config: Config
) -> list[context.ContextFile]:
    paths = {i.path for i in items if i.kind != PARSE_ERROR and i.path}
    files = []
    for path in sorted(paths):
        try:
            files.append(context.load_file(root, path, config.safety))
        except ValueError:
            continue
    return files
