from pathlib import Path

TEMPLATES_DIR = Path(__file__).parents[1] / "templates"


def load_templates() -> dict[str, str]:
    """Task templates by name (file stem)."""
    return {p.stem: p.read_text(encoding="utf-8") for p in sorted(TEMPLATES_DIR.glob("*.md"))}
