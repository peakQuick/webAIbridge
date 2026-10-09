import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

CONFIG_PATH = Path(".webai") / "config.toml"

DEFAULT_CONFIG = """\
[context]
selectors = ["manual", "git_changed"]
max_tokens = 24000
skills = []

[safety]
protected = []
max_file_kb = 512
max_actions = 20
"""


@dataclass(frozen=True)
class ContextConfig:
    selectors: tuple[str, ...] = ("manual", "git_changed")
    max_tokens: int = 24000
    skills: tuple[str, ...] = ()


@dataclass(frozen=True)
class SafetyConfig:
    protected: tuple[str, ...] = ()
    max_file_kb: int = 512
    max_actions: int = 20


@dataclass(frozen=True)
class Config:
    context: ContextConfig = field(default_factory=ContextConfig)
    safety: SafetyConfig = field(default_factory=SafetyConfig)


def load_config(root: Path) -> Config:
    path = root / CONFIG_PATH
    if not path.exists():
        return Config()
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return Config(
        context=_section(ContextConfig, data.get("context", {})),
        safety=_section(SafetyConfig, data.get("safety", {})),
    )


def init_config(root: Path) -> bool:
    """Create .webai/config.toml; False if it already exists."""
    path = root / CONFIG_PATH
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(DEFAULT_CONFIG, encoding="utf-8")
    return True


def _section(cls, data: dict):
    known = {f.name for f in fields(cls)}
    return cls(**{k: tuple(v) if isinstance(v, list) else v for k, v in data.items() if k in known})
