import subprocess
from pathlib import Path


def run_git(root: Path, *args: str) -> bytes | None:
    try:
        result = subprocess.run(["git", *args], cwd=root, capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return result.stdout


def select(root: Path) -> list[str]:
    """Files from `git status` that still exist; empty without git."""
    output = run_git(root, "status", "--porcelain", "-z", "-uall")
    if output is None:
        return []
    entries = output.decode("utf-8", errors="replace").split("\0")
    paths = []
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4:
            continue
        status, path = entry[:2], entry[3:]
        if "R" in status or "C" in status:
            i += 1  # the original path follows a rename/copy entry
        if (root / path).is_file():
            paths.append(path)
    return paths
