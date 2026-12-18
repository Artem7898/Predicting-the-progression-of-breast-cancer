"""Conservative cleanup of unchanged app-owned outputs, never arbitrary trees."""

import os
import re
import stat
from pathlib import Path

from bcp.storage import directory, managed, marker, output_lock, owned


def _visit(parent: int, path: Path, confirm: bool, selected: list[str]) -> None:
    if not managed(path):
        return
    try:
        info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return
    if stat.S_ISREG(info.st_mode) and owned(parent, path):
        if confirm:
            os.unlink(path.name, dir_fd=parent)
            os.unlink(marker(path), dir_fd=parent)
        selected.append(path.as_posix())
    elif stat.S_ISDIR(info.st_mode):
        child = os.open(path.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        try:
            for name in sorted(os.listdir(child)):
                _visit(child, path / name, confirm, selected)
            # Foreign files, changed outputs and unrelated markers prevent rmdir.
            if confirm and os.listdir(child) == [marker(path)] and owned(child, path, is_dir=True):
                os.unlink(marker(path), dir_fd=child)
                os.rmdir(path.name, dir_fd=parent)
        finally:
            os.close(child)


def wipe(*, confirm: bool = False) -> list[str]:
    """List eligible filenames. Only explicit confirmation unlinks the files."""
    paths: list[str] = []
    with output_lock(), directory(Path()) as root:
        for name in ("artifacts", "outputs", "submission.csv", "submission.csv.enc"):
            _visit(root, Path(name), confirm is True, paths)
    return paths


def wipe_run(run_id: str, *, strict: bool = False) -> None:
    """Remove one revoked run's registered files without touching other runs."""
    if not re.fullmatch(r"[0-9]{8}T[0-9]{12}Z-[0-9a-f]{8}", run_id):
        raise ValueError("Invalid run identifier")
    root = Path("artifacts/runs")
    with output_lock():
        try:
            with directory(root) as parent:
                path = root / run_id
                if strict:
                    # Do not report a successful account deletion when changed
                    # files or missing ownership stamps prevent complete cleanup.
                    with directory(path) as folder:
                        if not owned(folder, path, is_dir=True):
                            raise ValueError("Unverified run")
                        for item in os.listdir(folder):
                            if not item.startswith(".bcp-") and not owned(folder, path / item):
                                raise ValueError("Modified artifact")
                _visit(parent, path, True, [])
        except FileNotFoundError:
            return
