"""Confirmed fast-forward sync of explicitly trusted HTTPS repositories."""

from __future__ import annotations

import asyncio
import os
import re
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

Action = Literal["pull", "push"]
_TIMEOUT = 45
_MAX_COMMITS = 20
_URL = re.compile(
    r"https://[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+(?::[0-9]{1,5})?(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*)+"
)
_BRANCH = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*)*")
_LOCAL_OPTIONS = {
    "core.repositoryformatversion",
    "core.filemode",
    "core.bare",
    "core.logallrefupdates",
    "core.ignorecase",
    "core.precomposeunicode",
    "user.name",
    "user.email",
    "remote.origin.url",
    "remote.origin.fetch",
}
_UNSUPPORTED = (
    "commondir",
    "config.worktree",
    "worktrees",
    "modules",
    "shallow",
    "objects/info/alternates",
    "objects/info/http-alternates",
    "info/grafts",
    "info/sparse-checkout",
    "MERGE_HEAD",
    "CHERRY_PICK_HEAD",
    "REVERT_HEAD",
    "rebase-apply",
    "rebase-merge",
    "sequencer",
)


class GitError(Exception):
    """Fixed messages only. Never expose Git output, paths or credentials."""


class GitProject(BaseModel):
    """One exact checkout, origin URL and already-existing upstream branch."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    root: Path
    url: str
    branch: str
    auth_file: Path | None = None

    @model_validator(mode="after")
    def _validate_project(self) -> GitProject:
        if os.name != "posix":
            raise ValueError("Managed Git requires a POSIX host")
        if not self.root.is_absolute() or self.root.parent == self.root or ".." in self.root.parts:
            raise ValueError("Git projects require an absolute project directory")
        if not _URL.fullmatch(self.url) or len(self.url) > 400:
            raise ValueError("Expected an HTTPS repository URL without credentials or query")
        if (
            not _BRANCH.fullmatch(self.branch)
            or len(self.branch) > 128
            or ".." in self.branch
            or any(p.endswith((".", ".lock")) for p in self.branch.split("/"))
            or self.branch == "HEAD"
        ):
            raise ValueError("Invalid managed Git branch")
        if self.auth_file and (
            not self.auth_file.is_absolute()
            or self.auth_file.is_relative_to(self.root)
            or ".." in self.auth_file.parts
        ):
            raise ValueError("Use an absolute Git authorization file outside the project")
        return self


@dataclass(frozen=True, slots=True)
class SyncPlan:
    project: GitProject
    action: Action
    local: str
    remote: str
    commits: tuple[str, ...]
    identity: tuple[int, ...]


def _auth_header(path: Path) -> str:
    if path.resolve(strict=True) != path:
        raise GitError("Unsafe authorization file")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
            or info.st_nlink != 1
            or info.st_size > 4096
        ):
            raise GitError("Authorization file must be private")
        token = stream.read(4097).rstrip(b"\r\n")
    if not re.fullmatch(rb"(?:Bearer|Basic) [A-Za-z0-9._~+/-]+=*", token):
        raise GitError("Invalid authorization file")
    return "Authorization: " + token.decode("ascii")


def _git(
    cwd: Path,
    *args: str,
    sandbox_project: GitProject | None = None,
) -> str:
    """Network commands are only allowed from a freshly initialized bare repository."""
    network = sandbox_project is not None and args[0] in ("fetch", "push")
    env = {
        "PATH": os.defpath,
        "LC_ALL": "C",
        "HOME": str(cwd) if network else os.devnull,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "https" if network else "",
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_CEILING_DIRECTORIES": str(cwd.parent),
    }
    if sandbox_project:
        env["GIT_OBJECT_DIRECTORY"] = str(sandbox_project.root / ".git/objects")
        if network and sandbox_project.auth_file:
            env.update(
                GIT_CONFIG_COUNT="1",
                GIT_CONFIG_KEY_0="http.extraHeader",
                GIT_CONFIG_VALUE_0=_auth_header(sandbox_project.auth_file),
            )
    command = [
        "git",
        "-c",
        f"core.hooksPath={os.devnull}",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "credential.helper=",
        "-c",
        "http.followRedirects=false",
        "-c",
        "http.sslVerify=true",
        "-c",
        "fetch.fsckObjects=true",
        "-c",
        "submodule.recurse=false",
        *args,
    ]
    with subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as proc:
        try:
            output, _ = proc.communicate(timeout=_TIMEOUT)
        except subprocess.TimeoutExpired:
            from ductor_bot.infra.process_tree import force_kill_process_tree

            force_kill_process_tree(proc.pid)
            raise GitError("Git timed out. Check both branches before retrying") from None
        if proc.returncode:
            raise GitError("Git refused the operation. Check the checkout and remote")
    return output.decode("utf-8", errors="replace").rstrip("\n")


def _validate_checkout(project: GitProject, sandbox: Path) -> tuple[int, ...]:
    """Fail closed on links, worktrees, and local configuration that can run code."""
    root = project.root
    meta = root / ".git"
    if root.resolve(strict=True) != root or not meta.is_dir() or meta.is_symlink():
        raise GitError("Expected a standalone Git checkout")
    if any((meta / name).exists() for name in _UNSUPPORTED) or (root / ".gitmodules").exists():
        raise GitError("Unsupported Git checkout or pending operation")
    for directory, dirs, files in os.walk(meta):
        if any((Path(directory) / entry).is_symlink() for entry in dirs + files):
            raise GitError("Links in Git metadata are not allowed")
    config = meta / "config"
    if not config.is_file():
        raise GitError("Missing Git configuration")
    options = _git(sandbox, "config", "--file", str(config), "--no-includes", "--null", "--list")
    values: dict[str, str] = {}
    for entry in options.rstrip("\0").split("\0"):
        key, _, value = entry.partition("\n")
        if key in values or (
            key not in _LOCAL_OPTIONS
            and not re.fullmatch(r"branch\.[A-Za-z0-9_./-]+\.(?:remote|merge)", key)
        ):
            raise GitError("Unsupported local Git configuration")
        values[key] = value
    expected = {
        "core.repositoryformatversion": "0",
        "core.bare": "false",
        "remote.origin.url": project.url,
        f"branch.{project.branch}.remote": "origin",
        f"branch.{project.branch}.merge": f"refs/heads/{project.branch}",
    }
    if any(values.get(key) != value for key, value in expected.items()):
        raise GitError("Unexpected Git checkout or upstream")
    return tuple(
        value for path in (root, meta) for value in (path.stat().st_dev, path.stat().st_ino)
    )


def _head(project: GitProject) -> str:
    root = project.root
    if _git(root, "symbolic-ref", "HEAD") != f"refs/heads/{project.branch}":
        raise GitError("Switch to the configured branch first")
    if _git(root, "status", "--porcelain", "--untracked-files=normal", "--ignore-submodules=all"):
        raise GitError("Commit or stash local changes first")
    return _git(root, "rev-parse", "--verify", "HEAD^{commit}")


def _sandbox_git(sandbox: Path, project: GitProject, *args: str) -> str:
    """Use the project's object database without its configuration, index or refs."""
    return _git(sandbox, *args, sandbox_project=project)


def _incoming(project: GitProject, sandbox: Path, local: str) -> str:
    _git(sandbox, "init", "--bare", "--template=", "--initial-branch=preview")
    _sandbox_git(sandbox, project, "update-ref", "refs/heads/base", local)
    _sandbox_git(
        sandbox,
        project,
        "fetch",
        "--no-tags",
        "--no-recurse-submodules",
        "--no-write-fetch-head",
        "--no-auto-maintenance",
        project.url,
        f"refs/heads/{project.branch}:refs/heads/incoming",
    )
    return _sandbox_git(sandbox, project, "rev-parse", "--verify", "refs/heads/incoming^{commit}")


def _commits(sandbox: Path, project: GitProject, base: str, tip: str) -> tuple[str, ...]:
    if base == tip:
        raise GitError("Branch already up to date")
    _sandbox_git(sandbox, project, "merge-base", "--is-ancestor", base, tip)
    listing = _sandbox_git(sandbox, project, "ls-tree", "-r", "-z", tip)
    for entry in listing.rstrip("\0").split("\0"):
        if entry.startswith(("120000 ", "160000 ")) or entry.endswith("\t.gitmodules"):
            raise GitError("Links and submodules require manual review")
    log = _sandbox_git(
        sandbox,
        project,
        "log",
        f"--max-count={_MAX_COMMITS + 1}",
        "--format=%H %s",
        f"{base}..{tip}",
    )
    lines = log.split("\n")
    if len(lines) > _MAX_COMMITS:
        raise GitError("Too many commits for phone review")
    result = []
    for line in lines:
        oid, _, title = line.partition(" ")
        safe = re.sub(r"[^\w .,():/+\-]", " ", title[:80])
        result.append(f"{oid[:12]} {safe}")
    return tuple(result)


def _sync(project: GitProject, action: Action, approved: SyncPlan | None = None) -> SyncPlan:
    if action not in ("pull", "push"):
        raise GitError("Unknown Git action")
    try:
        with TemporaryDirectory(prefix="ductor-sync-") as temp:
            sandbox = Path(temp)
            identity = _validate_checkout(project, sandbox)
            local = _head(project)
            remote = _incoming(project, sandbox, local)
            base, tip = (local, remote) if action == "pull" else (remote, local)
            commits = _commits(sandbox, project, base, tip)
            plan = SyncPlan(project, action, local, remote, commits, identity)
            if approved is None:
                return plan
            if (
                approved != plan
                or _validate_checkout(project, sandbox) != identity
                or _head(project) != local
            ):
                raise GitError("Checkout or remote changed. Review again")
            if action == "pull":
                _git(
                    project.root, "merge", "--ff-only", "--no-edit", "--no-overwrite-ignore", remote
                )
            else:
                ref = f"refs/heads/{project.branch}"
                # Ancestry was checked above. Require the exact reviewed remote tip
                # even if a concurrent writer rewinds or deletes the branch.
                _sandbox_git(
                    sandbox,
                    project,
                    "push",
                    "--no-follow-tags",
                    "--no-recurse-submodules",
                    f"--force-with-lease={ref}:{remote}",
                    project.url,
                    f"{local}:{ref}",
                )
            return plan
    except (OSError, RuntimeError) as exc:
        raise GitError("Cannot access managed Git project") from exc


async def prepare_sync(project: GitProject, action: Action) -> SyncPlan:
    """Fetch objects for inspection without updating checkout or remote refs."""
    return await asyncio.to_thread(_sync, project, action)


async def execute_sync(plan: SyncPlan) -> None:
    """Refresh and compare the entire proposal before applying the approved update."""
    await asyncio.to_thread(_sync, plan.project, plan.action, plan)
