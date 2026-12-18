"""Bounded, private local I/O with optional authenticated encryption."""

import fcntl
import os
import re
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import file_digest, sha256
from pathlib import Path
from secrets import token_hex

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from bcp.vault import OVERHEAD, artifact_cipher, seal, unseal

_MAX_EXPORT = 256 * 1024 * 1024
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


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


def encryption_enabled() -> bool:
    """Report whether a valid artifact key is configured."""
    return artifact_cipher() is not None


def managed(path: Path) -> bool:
    """Only register default output locations for application-managed deletion."""
    return path.as_posix() in {"submission.csv", "submission.csv.enc"} or (
        bool(path.parts)
        and path.parts[0] in {"artifacts", "outputs"}
        and not any(part.startswith(".") for part in path.parts)
        and path.name not in {"web-account.json", "web-account.json.enc"}
    )


def marker(path: Path) -> str:
    """Produce a non-identifying adjacent registry name."""
    return ".bcp-" + sha256(os.fsencode(path)).hexdigest()


def _stamp(path: Path, inode: int, digest: bytes = b"") -> bytes:
    return sha256(os.fsencode(path) + b"\0" + str(inode).encode() + b"\0" + digest).digest()


def _stat(folder: int, name: str) -> os.stat_result | None:
    try:
        result = os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(result.st_mode) or result.st_nlink != 1:
        raise ValueError("Expected a regular file without hard links")
    return result


def _read(folder: int, name: str, limit: int) -> bytes:
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if info.st_size > limit or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Invalid file or size")
        content = stream.read(info.st_size + 1)
    if len(content) != info.st_size:
        raise ValueError("File size changed during read")
    return content


def _atomic(folder: int, name: str, content: bytes, *, new: bool) -> int:
    temporary = ".bcp-tmp-" + token_hex(16)
    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(fd)
            inode = os.fstat(fd).st_ino
        if new:
            # A link publishes the complete file only if the destination is free.
            os.link(temporary, name, src_dir_fd=folder, dst_dir_fd=folder)
        else:
            os.replace(temporary, name, src_dir_fd=folder, dst_dir_fd=folder)
            temporary = ""
        return inode
    finally:
        if temporary:
            os.unlink(temporary, dir_fd=folder)


@contextmanager
def directory(relative: Path, *, create: bool = False) -> Iterator[int]:
    """Walk a relative directory with pinned descriptors, never following links."""
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Invalid directory")
    fd = os.open(".", _DIR)
    path = Path()
    try:
        for part in relative.parts:
            path /= part
            created = False
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                    created = True
                except FileExistsError:
                    pass
            child = os.open(part, _DIR, dir_fd=fd)
            os.close(fd)
            fd = child
            if created and managed(path):
                _atomic(fd, marker(path), _stamp(path, os.fstat(fd).st_ino), new=True)
        yield fd
    finally:
        os.close(fd)


@contextmanager
def output_lock() -> Iterator[None]:
    """Serialize application writers and cleanup without storing any lock state."""
    with directory(Path()) as fd:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield


def owned(folder: int, path: Path, *, is_dir: bool = False) -> bool:
    """Verify the adjacent stamp, owner, inode and bytes before deleting an output."""
    if not managed(path):
        return False
    try:
        saved = _read(folder, marker(path), 32)
        if is_dir:
            info = os.fstat(folder)
            digest = b""
        else:
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    return False
                digest = file_digest(stream, "sha256").digest()
        return info.st_uid == os.geteuid() and saved == _stamp(path, info.st_ino, digest)
    except (OSError, ValueError):
        return False


def _legacy(path: Path) -> bool:
    """These exact names were refreshable before ownership stamps were introduced."""
    return bool(
        re.fullmatch(
            r"submission\.csv|outputs/[^/]+\.csv|artifacts/(?:"
            r"(?:benchmark|public)(?:\.(?:json|csv|html|svg)|-manifest\.json)"
            r"|report\.(?:json|html)|OncoLens-demo\.html)",
            path.as_posix(),
        )
    )


def _publish(
    path: Path, content: bytes, *, cipher: AESGCM | None = None, exclusive: bool = False
) -> None:
    if path.parts[0].casefold() == "data" or any(
        part.casefold().removesuffix(".enc") == "web-account.json" for part in path.parts
    ):
        raise ValueError("Protected input or account path")
    if any(part.startswith(".") for part in path.parts):
        raise ValueError("Hidden output path")
    with directory(path.parent, create=True) as folder:
        new = _stat(folder, path.name) is None
        if cipher is None and not exclusive and _stat(folder, path.name + ".enc") is not None:
            raise ValueError("Artifact key required")
        if exclusive and not new:
            raise FileExistsError("Destination already exists")
        if cipher is not None and not new:
            previous = _read(folder, path.name, _MAX_EXPORT + OVERHEAD)
            unseal(cipher, path.as_posix().removesuffix(".enc"), previous)
        tracked = managed(path)
        stamp_info = _stat(folder, marker(path)) if tracked else None
        if stamp_info and (stamp_info.st_size != 32 or stamp_info.st_uid != os.geteuid()):
            raise FileExistsError("Unexpected ownership marker")
        if tracked and not new and not owned(folder, path):
            if stamp_info or not _legacy(path):
                raise FileExistsError("Unmanaged output")
        inode = _atomic(folder, path.name, content, new=new)
        if tracked:
            stamp = _stamp(path, inode, sha256(content).digest())
            _atomic(folder, marker(path), stamp, new=stamp_info is None)


def exists_local(name: str, suffix: str) -> bool:
    """Check a logical filename, including the encrypted representation."""
    path = local_path(name, suffix).relative_to(Path.cwd())
    try:
        with directory(path.parent) as folder:
            return (
                _stat(folder, path.name + ".enc") is not None
                or _stat(folder, path.name) is not None
            )
    except FileNotFoundError:
        return False


def read_local(name: str, suffix: str, limit: int) -> bytes:
    """Authenticate before returning plaintext. Bound the size of either representation."""
    path = local_path(name, suffix).relative_to(Path.cwd())
    try:
        with directory(path.parent) as folder:
            encrypted = path.name + ".enc"
            if _stat(folder, encrypted) is not None:
                cipher = artifact_cipher()
                if cipher is None:
                    raise ValueError("Artifact key required")
                return unseal(cipher, path.as_posix(), _read(folder, encrypted, limit + OVERHEAD))
            return _read(folder, path.name, limit)
    except FileNotFoundError:
        raise ValueError("Expected a file") from None


def write_local(name: str, suffix: str, content: bytes) -> None:
    """Publish owner-only artifacts, encrypting before any bytes reach disk."""
    path = local_path(name, suffix).relative_to(Path.cwd())
    cipher = artifact_cipher()
    with output_lock():
        if cipher is not None:
            content = seal(cipher, path.as_posix(), content)
            path = path.with_name(path.name + ".enc")
        _publish(path, content, cipher=cipher)


def export_plaintext(source: str, destination: str) -> None:
    """Decrypt explicitly to a new file of the same type, without overwriting."""
    name = source.removesuffix(".enc")
    suffix = Path(name).suffix.lower()
    if suffix not in {".json", ".csv", ".html", ".svg", ".zip"}:
        raise ValueError("Unsupported export format")
    path = local_path(name, suffix).relative_to(Path.cwd())
    target = local_path(destination, suffix).relative_to(Path.cwd())
    cipher = artifact_cipher()
    if cipher is None:
        raise ValueError("Artifact key required")
    with output_lock():
        with directory(path.parent) as folder:
            envelope = _read(folder, path.name + ".enc", _MAX_EXPORT + OVERHEAD)
        _publish(target, unseal(cipher, path.as_posix(), envelope), exclusive=True)
