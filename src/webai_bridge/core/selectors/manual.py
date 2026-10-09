import os
from pathlib import Path


def select(root: Path, files: list[str]) -> list[str]:
    """Normalize user-given paths to project-relative posix form."""
    root = root.resolve()
    paths = []
    for file in files:
        path = Path(file)
        if path.is_absolute() and path.is_relative_to(root):
            path = path.relative_to(root)
        paths.append(Path(os.path.normpath(path)).as_posix())
    return paths
