"""Bounded reads and private, atomic writes within the working directory."""

from pathlib import Path
from tempfile import NamedTemporaryFile


def local_path(name: str, suffix: str) -> Path:
    """Accept only relative paths without symlinks or parent traversal."""
    root = Path.cwd()
    relative = Path(name)
    path = root / relative
    resolved = path.resolve()
    if (
        relative.is_absolute()
        or ".." in relative.parts
        or relative.suffix.lower() != suffix
        or not resolved.is_relative_to(root)
        or resolved != path
    ):
        raise ValueError("Invalid local path")
    return resolved


def read_local(name: str, suffix: str, limit: int) -> bytes:
    """Read a regular file with a hard limit, even if it grows during the read."""
    path = local_path(name, suffix)
    if not path.is_file():
        raise ValueError("Expected a file")
    with path.open("rb") as stream:
        content = stream.read(limit + 1)
    if len(content) > limit:
        raise ValueError("File exceeds size limit")
    return content


def write_local(name: str, suffix: str, content: bytes) -> None:
    """Publish complete files with owner-only access and no partial writes."""
    target = local_path(name, suffix)
    directory = Path.cwd()
    for part in target.parent.relative_to(directory).parts:
        directory /= part
        directory.mkdir(mode=0o700, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete_on_close=False) as stream:
        stream.write(content)
        stream.close()
        Path(stream.name).replace(target)
