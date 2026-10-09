from pathlib import Path

from webai_bridge.core.selectors import git_changed, manual


def select_files(names: tuple[str, ...], root: Path, manual_files: list[str]) -> list[str]:
    """Manual files first, then the enabled selectors; duplicates removed."""
    paths = manual.select(root, manual_files)
    if "git_changed" in names:
        paths += git_changed.select(root)
    return list(dict.fromkeys(paths))
