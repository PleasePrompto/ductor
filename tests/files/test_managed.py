"""Filesystem isolation and confirmation invariants for operator-only file actions."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from ductor_bot.config import AgentConfig
from ductor_bot.files import managed
from ductor_bot.workspace.paths import DuctorPaths

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="descriptor-based Linux operations")


@pytest.mark.parametrize(
    "name",
    [
        "",
        "..",
        ".git",
        ".env",
        "../escape",
        "a/b",
        "a\\b",
        "token.key",
        "internal.token",
        "ab\n",
        "a\u202eb",
        " project",
        "x" * 256,
    ],
)
def test_untrusted_names_are_rejected(name: str) -> None:
    with pytest.raises(managed.ManagedFileError):
        managed.check_name(name)


def test_root_selection_is_explicit_and_respects_access_policy(tmp_path: Path) -> None:
    paths = DuctorPaths(ductor_home=tmp_path / "ductor")
    paths.workspace.mkdir(parents=True)
    project = tmp_path / "project"
    project.mkdir()
    link = tmp_path / "link"
    link.symlink_to(project)
    roots = dict(
        enumerate((project, paths.workspace, tmp_path, link, Path("/"), paths.ductor_home))
    )
    config = AgentConfig(project_roots={str(i): str(value) for i, value in roots.items()})
    assert not managed.project_roots(config, paths)
    config.file_management_enabled = True
    assert managed.project_roots(config, paths) == (project, paths.workspace)
    config.file_access = "workspace"
    assert managed.project_roots(config, paths) == (paths.workspace,)


def test_symlinks_hardlinks_fifos_and_replacement_are_blocked(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    source = outside / "secret"
    source.write_text("hidden")
    (root / "symlink").symlink_to(source)
    (root / "ancestor").symlink_to(outside)
    (root / "hard").hardlink_to(source)
    os.mkfifo(root / "pipe")
    assert managed.list_nodes(root, managed.inspect(root, root)) == []
    for path in [
        root / "symlink",
        root / "ancestor" / "secret",
        root / "hard",
        root / "pipe",
        source,
    ]:
        with pytest.raises((managed.ManagedFileError, OSError)):
            managed.inspect(root, path)
    file = root / "file"
    file.write_bytes(b"old")
    old = managed.inspect(root, file)
    file.unlink()
    file.symlink_to(source)
    with pytest.raises(managed.ManagedFileError):
        managed.read_file(root, old)
    assert source.read_text() == "hidden"


def test_operations_bind_identity_and_never_overwrite(tmp_path: Path) -> None:
    root = tmp_path
    managed.create(root, managed.inspect(root, root), "project")
    folder = root / "project"
    managed.create(root, managed.inspect(root, folder), "file", b"data")
    item = managed.inspect(root, folder / "file")
    assert managed.read_file(root, item) == b"data"
    with pytest.raises(FileExistsError):
        managed.create(root, managed.inspect(root, folder), "file", b"overwrite")
    nodes = managed.manifest(root, item, (root,))
    managed.transfer(root, nodes, managed.inspect(root, folder), "renamed", copy=False)
    assert (folder / "renamed").read_bytes() == b"data"
    tree = managed.manifest(root, managed.inspect(root, folder), (root,))
    with pytest.raises(managed.ManagedFileError):
        managed.transfer(root, tree, managed.inspect(root, folder), "child", copy=True)
    managed.transfer(root, tree, managed.inspect(root, root), "copy", copy=True)
    assert (root / "copy" / "renamed").read_bytes() == b"data"
    with pytest.raises(FileExistsError):
        managed.transfer(root, tree, managed.inspect(root, root), "copy", copy=False)
    (folder / "renamed").write_bytes(b"changed")
    with pytest.raises(managed.ManagedFileError):
        managed.trash(root, tree)
    current = managed.manifest(root, managed.inspect(root, folder), (root,))
    managed.trash(root, current)
    assert not folder.exists()
    assert next((root / ".ductor-trash").glob("*/renamed")).read_bytes() == b"changed"


def test_ineligible_trees_and_large_files_are_refused(tmp_path: Path) -> None:
    project = tmp_path / "folder"
    project.mkdir()
    root = managed.inspect(tmp_path, tmp_path)
    with pytest.raises(managed.ManagedFileError):
        managed.manifest(tmp_path, root, (tmp_path,))
    with pytest.raises(managed.ManagedFileError):
        managed.manifest(tmp_path, managed.inspect(tmp_path, project), (tmp_path, project))
    with pytest.raises(managed.ManagedFileError):
        managed.create(tmp_path, root, "oversize", b"x" * (managed.MAX_BYTES + 1))
    (project / ".git").mkdir()
    with pytest.raises(managed.ManagedFileError):
        managed.manifest(tmp_path, managed.inspect(tmp_path, project), (tmp_path,))


def test_git_credentials_are_not_inside_any_browsable_project(tmp_path: Path) -> None:
    from ductor_bot.files.managed_git import GitProject

    repo = tmp_path / "repo"
    repo.mkdir()
    other = tmp_path / "other"
    other.mkdir()
    project = GitProject(
        root=repo,
        url="https://example.test/repo.git",
        branch="main",
        auth_file=other / "credentials",
    )
    config = AgentConfig(
        telegram_operator_ids=[42],
        allowed_user_ids=[42],
        file_management_enabled=True,
        file_git_projects=[project],
        project_roots={"a": str(repo), "b": str(other)},
    )
    assert managed.project_roots(config, DuctorPaths(ductor_home=tmp_path / "home")) == (repo,)
