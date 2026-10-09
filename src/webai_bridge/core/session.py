import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

SESSIONS_DIR = Path(".webai") / "sessions"
DEFAULT_SESSION = "default"

_NAME_RE = re.compile(r"^[\w.-]+$")


@dataclass
class Session:
    name: str = DEFAULT_SESSION
    turn: int = 0
    tokens: int = 0
    files: dict[str, str] = field(default_factory=dict)  # path -> hash the chat is believed to know
    not_applied: dict[str, str] = field(default_factory=dict)  # path -> reason
    changes: dict[str, str] = field(default_factory=dict)  # path -> outcome since last refresh

    def record_turn(self, sent: dict[str, str], prompt_tokens: int) -> None:
        """`sent` maps path -> hash of the version that went into the prompt."""
        self.turn += 1
        self.tokens += prompt_tokens
        self.files.update(sent)
        for path in sent:
            self.not_applied.pop(path, None)


def load_session(root: Path, name: str = DEFAULT_SESSION) -> Session:
    path = _path(root, name)
    if not path.exists():
        return Session(name=name)
    return Session(**json.loads(path.read_text(encoding="utf-8")))


def list_sessions(root: Path) -> list[str]:
    return sorted(p.stem for p in (root / SESSIONS_DIR).glob("*.json"))


def save_session(root: Path, session: Session) -> None:
    path = _path(root, session.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(session), ensure_ascii=False, indent=2), encoding="utf-8")


def _path(root: Path, name: str) -> Path:
    if not _NAME_RE.match(name):
        raise ValueError(f"invalid session name: {name!r}")
    return root / SESSIONS_DIR / f"{name}.json"
