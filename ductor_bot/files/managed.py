"""Bounded file operations inside explicitly configured project directories."""

from __future__ import annotations

import contextlib
import ctypes
import os
import secrets
import shutil
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

    from ductor_bot.config import AgentConfig
    from ductor_bot.workspace.paths import DuctorPaths

MAX_BYTES = 10 * 1024 * 1024
_MAX_ENTRIES = 256
_MAX_DEPTH = 24
_MAX_LIST = 2_000
_PRIVATE_NAMES = frozenset(
    {
        "internal.token",
        "config.json",
        "credentials.json",
        "auth.json",
        "secrets.json",
        "id_rsa",
        "id_ed25519",
        "id_ecdsa",
        "__pycache__",
        "sessions.json",
        "webhooks.json",
    }
)


class ManagedFileError(ValueError):
    """The operation is unsafe, stale or not supported on this platform."""


def check_name(name: str) -> None:
    """Accept just one visible, printable component, never special files or paths."""
    if (
        not name
        or name.startswith(".")
        or name.strip() != name
        or not name.isprintable()
        or "/" in name
        or "\\" in name
        or len(name.encode()) > 255
        or name.casefold() in _PRIVATE_NAMES
        or name.lower().endswith((".key", ".pem", ".pfx", ".p12", ".token", ".env"))
    ):
        raise ManagedFileError


def _safe_root(root: Path, paths: DuctorPaths) -> bool:
    if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
        return False
    if len(root.parts) < 3 or root.parts[1] in {"proc", "dev", "sys", "etc", "boot", "usr"}:
        return False
    if Path.home().is_relative_to(root) or paths.ductor_home.is_relative_to(root):
        return False
    if root.is_relative_to(paths.ductor_home) and not root.is_relative_to(paths.workspace):
        return False
    parent = paths.workspace if root.is_relative_to(paths.workspace) else Path("/")
    return all(
        not part.startswith(".") and part.isprintable() for part in root.relative_to(parent).parts
    )


def _has_authorization_file(root: Path, config: AgentConfig) -> bool:
    return any(
        project.auth_file and project.auth_file.is_relative_to(root)
        for project in config.file_git_projects
    )


def project_roots(config: AgentConfig, paths: DuctorPaths) -> tuple[Path, ...]:
    """Never infer authority to manage the host from file_access=all."""
    if sys.platform != "linux" or not config.file_management_enabled:
        return ()
    roots: list[Path] = []
    for value in dict.fromkeys(config.project_roots.values()):
        try:
            root = Path(value).expanduser()
            if not _safe_root(root, paths) or _has_authorization_file(root, config):
                continue
            if config.file_access == "home" and not root.is_relative_to(Path.home()):
                continue
            if config.file_access not in {"all", "home"} and not root.is_relative_to(
                paths.workspace
            ):
                continue
            roots.append(root)
        except (OSError, ValueError, RuntimeError):
            continue
    return tuple(dict.fromkeys(roots))


@dataclass(frozen=True, slots=True)
class Node:
    path: Path
    device: int
    inode: int
    changed: int
    size: int
    folder: bool


def _node(path: Path, info: os.stat_result) -> Node:
    folder = stat.S_ISDIR(info.st_mode)
    if not folder and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
        raise ManagedFileError
    return Node(
        path, info.st_dev, info.st_ino, info.st_ctime_ns, 0 if folder else info.st_size, folder
    )


@contextlib.contextmanager
def _directory(root: Path, path: Path) -> Iterator[int]:
    """Walk every directory by descriptor without following symlinks."""
    if not root.is_absolute() or not path.is_relative_to(root):
        raise ManagedFileError
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for part in root.parts[1:]:
            if part == "..":
                raise ManagedFileError
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        device = os.fstat(fd).st_dev
        for part in path.relative_to(root).parts:
            check_name(part)
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            if os.fstat(fd).st_dev != device:
                raise ManagedFileError
        yield fd
    finally:
        os.close(fd)


def _child(fd: int, path: Path) -> Node:
    check_name(path.name)
    info = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
    if info.st_dev != os.fstat(fd).st_dev:
        raise ManagedFileError
    return _node(path, info)


def inspect(root: Path, path: Path) -> Node:
    if path == root:
        with _directory(root, root) as fd:
            return _node(root, os.fstat(fd))
    with _directory(root, path.parent) as fd:
        return _child(fd, path)


def _verify(fd: int, folder: Node) -> None:
    if _node(folder.path, os.fstat(fd)) != folder:
        raise ManagedFileError


def list_nodes(root: Path, folder: Node) -> list[Node]:
    entries: list[Node] = []
    with _directory(root, folder.path) as fd, os.scandir(fd) as children:
        _verify(fd, folder)
        for child in children:
            with contextlib.suppress(ManagedFileError, FileNotFoundError):
                entries.append(_child(fd, folder.path / child.name))
            if len(entries) > _MAX_LIST:
                raise ManagedFileError
    return sorted(entries, key=lambda item: (not item.folder, item.path.name.casefold()))


def read_file(root: Path, source: Node) -> bytes:
    if source.folder or source.size > MAX_BYTES:
        raise ManagedFileError
    with _directory(root, source.path.parent) as fd:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        if _child(fd, source.path) != source:
            raise ManagedFileError
        with os.fdopen(os.open(source.path.name, flags, dir_fd=fd), "rb") as stream:
            _verify(stream.fileno(), source)
            data = stream.read(MAX_BYTES + 1)
            _verify(stream.fileno(), source)
    if len(data) != source.size:
        raise ManagedFileError
    return data


def _rename_new(source_fd: int, old: str, destination_fd: int, new: str) -> None:
    """Linux renameat2 with RENAME_NOREPLACE prevents a race with target creation."""
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if rename is None:
        raise ManagedFileError
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    rename_noreplace = 1
    if rename(source_fd, os.fsencode(old), destination_fd, os.fsencode(new), rename_noreplace):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def _write_new(fd: int, name: str, data: bytes) -> None:
    check_name(name)
    if len(data) > MAX_BYTES:
        raise ManagedFileError
    flags = os.O_WRONLY | os.O_NOFOLLOW | os.O_CREAT | os.O_EXCL
    with os.fdopen(os.open(name, flags, 0o600, dir_fd=fd), "wb") as stream:
        stream.write(data)


def create(root: Path, parent: Node, name: str, data: bytes | None = None) -> None:
    """Create a folder when no payload is supplied. Uploads are staged under a private name."""
    check_name(name)
    with _directory(root, parent.path) as fd:
        _verify(fd, parent)
        if data is None:
            os.mkdir(name, 0o700, dir_fd=fd)
        else:
            _stage(fd, name, data)


def _stage(fd: int, name: str, data: bytes) -> None:
    temp = ".ductor-" + secrets.token_hex(16)
    os.mkdir(temp, 0o700, dir_fd=fd)
    try:
        stage = os.open(temp, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY, dir_fd=fd)
        try:
            _write_new(stage, name, data)
            _rename_new(stage, name, fd, name)
        finally:
            os.close(stage)
    finally:
        shutil.rmtree(temp, dir_fd=fd)


def manifest(root: Path, source: Node, roots: tuple[Path, ...]) -> tuple[Node, ...]:
    """Bind the entire bounded tree to confirmation, refusing hidden or nested projects."""
    if any(p.is_relative_to(source.path) for p in roots) or source.path == root:
        raise ManagedFileError
    nodes = [source]
    total = source.size
    if total > MAX_BYTES or inspect(root, source.path) != source:
        raise ManagedFileError
    for node in nodes:
        if node.folder:
            with _directory(root, node.path) as fd, os.scandir(fd) as children:
                _verify(fd, node)
                for child in children:
                    item = _child(fd, node.path / child.name)
                    total += item.size
                    if (
                        len(nodes) >= _MAX_ENTRIES
                        or total > MAX_BYTES
                        or len(item.path.relative_to(root).parts) > _MAX_DEPTH
                    ):
                        raise ManagedFileError
                    nodes.append(item)
    return tuple(sorted(nodes, key=lambda n: n.path))


def transfer(
    root: Path, nodes: tuple[Node, ...], destination: Node, name: str, *, copy: bool
) -> None:
    """Move or copy inside one project. A destination must always be absent."""
    check_name(name)
    source = nodes[0]
    if destination.path.is_relative_to(source.path) or manifest(root, source, (root,)) != nodes:
        raise ManagedFileError
    with _directory(root, destination.path) as dst:
        _verify(dst, destination)
        if copy:
            _copy_tree(root, nodes, dst, name)
        else:
            with _directory(root, source.path.parent) as src:
                if _child(src, source.path) != source:
                    raise ManagedFileError
                _rename_new(src, source.path.name, dst, name)


def _copy_tree(root: Path, nodes: tuple[Node, ...], fd: int, name: str) -> None:
    source = nodes[0]
    if not source.folder:
        _stage(fd, name, read_file(root, source))
        return
    temp = ".ductor-" + secrets.token_hex(16)
    os.mkdir(temp, 0o700, dir_fd=fd)
    try:
        for node in nodes[1:]:
            parent = os.open(temp, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY, dir_fd=fd)
            try:
                for part in node.path.parent.relative_to(source.path).parts:
                    child = os.open(
                        part, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY, dir_fd=parent
                    )
                    os.close(parent)
                    parent = child
                if node.folder:
                    os.mkdir(node.path.name, 0o700, dir_fd=parent)
                else:
                    _write_new(parent, node.path.name, read_file(root, node))
            finally:
                os.close(parent)
        _rename_new(fd, temp, fd, name)
    except BaseException:
        shutil.rmtree(temp, dir_fd=fd)
        raise


def trash(root: Path, nodes: tuple[Node, ...]) -> None:
    """Remove from the visible project without permanently deleting data."""
    source = nodes[0]
    if manifest(root, source, (root,)) != nodes:
        raise ManagedFileError
    with _directory(root, root) as fd, _directory(root, source.path.parent) as src:
        with contextlib.suppress(FileExistsError):
            os.mkdir(".ductor-trash", 0o700, dir_fd=fd)
        dst = os.open(".ductor-trash", os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY, dir_fd=fd)
        try:
            info = os.fstat(dst)
            if (
                info.st_uid != os.getuid()
                or info.st_mode & 0o077
                or _child(src, source.path) != source
            ):
                raise ManagedFileError
            _rename_new(src, source.path.name, dst, secrets.token_hex(8) + "-" + source.path.name)
        finally:
            os.close(dst)
