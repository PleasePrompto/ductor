"""Git sync against a real loopback TLS git-http-backend with no external credentials."""

from __future__ import annotations

import asyncio
import os
import shutil
import ssl
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
from aiohttp import web
from pydantic import ValidationError

from ductor_bot.config import AgentConfig
from ductor_bot.files.managed_git import GitError, GitProject, execute_sync, prepare_sync

pytestmark = pytest.mark.skipif(
    os.name != "posix" or not shutil.which("openssl") or not shutil.which("git"),
    reason="Local HTTPS Git fixture requires POSIX Git and OpenSSL",
)

_ENV = {"PATH": os.defpath, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}


def git(cwd: Path, *args: str) -> str:
    return (
        subprocess.check_output(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.test", *args],
            cwd=cwd,
            env=_ENV,
            timeout=10,
        )
        .decode()
        .strip()
    )


def commit(root: Path, message: str) -> str:
    (root / "note").write_text(message)
    git(root, "add", "note")
    git(root, "commit", "-m", message)
    return git(root, "rev-parse", "HEAD")


async def _serve(request: web.Request, root: Path) -> web.Response:
    if request.headers.get("Authorization") != "Bearer local-fixture":
        raise web.HTTPUnauthorized
    body = await request.read()
    environment = {
        **_ENV,
        "GIT_HTTP_EXPORT_ALL": "1",
        "GIT_PROJECT_ROOT": str(root),
        "REQUEST_METHOD": request.method,
        "PATH_INFO": request.path,
        "QUERY_STRING": request.query_string,
        "REMOTE_USER": "test",
        "CONTENT_TYPE": request.headers.get("Content-Type", ""),
        "CONTENT_LENGTH": str(len(body)),
    }
    output = await asyncio.to_thread(
        subprocess.check_output, ["git", "http-backend"], input=body, env=environment, timeout=10
    )
    header, _, data = output.partition(b"\r\n\r\n")
    headers = dict(line.split(": ", 1) for line in header.decode().splitlines())
    return web.Response(body=data, headers=headers)


@pytest.fixture
async def project(tmp_path, aiohttp_server, monkeypatch):
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    await asyncio.to_thread(
        subprocess.run,
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=127.0.0.1",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        check=True,
        env=_ENV,
        stderr=subprocess.DEVNULL,
        timeout=10,
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    app = web.Application()

    async def serve(request):
        return await _serve(request, tmp_path)

    app.router.add_route("*", "/origin.git/{path:.*}", serve)
    server = await aiohttp_server(app, ssl=context)
    url = str(server.make_url("/origin.git"))

    root = tmp_path / "repo"
    git(tmp_path, "init", "-b", "main", "repo")
    commit(root, "original")
    git(tmp_path, "clone", "--bare", "repo", "origin.git")
    git(root, "remote", "add", "origin", url)
    git(root, "config", "branch.main.remote", "origin")
    git(root, "config", "branch.main.merge", "refs/heads/main")
    auth_file = tmp_path / "auth"
    auth_file.write_text("Bearer local-fixture")
    auth_file.chmod(0o600)
    popen = subprocess.Popen

    def trust_test_server(command, **kwargs):
        env = kwargs["env"]
        if env.get("GIT_ALLOW_PROTOCOL") == "https":
            assert "GIT_SSL_NO_VERIFY" not in env
            assert "GIT_ASKPASS" not in env
            assert "https_proxy" not in env
            assert env["GIT_CONFIG_NOSYSTEM"] == "1"
            assert "http.followRedirects=false" in command
            assert "http.sslVerify=true" in command
            assert f"core.hooksPath={os.devnull}" in command
            assert "local-fixture" not in str(command)
            env["GIT_SSL_CAINFO"] = str(cert)
        return popen(command, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", trust_test_server)
    return GitProject(root=root, url=url, branch="main", auth_file=auth_file)


async def test_push_is_pinned_and_ignores_ambient_settings_and_hooks(project, monkeypatch):
    root = project.root
    remote = root.parent / "origin.git"
    original = git(remote, "rev-parse", "HEAD")
    expected = commit(root, "safe <file:secret>")
    marker = root.parent / "unexpected-hook"
    hook = root / ".git/hooks/pre-push"
    hook.write_text(f"#!/bin/sh\ntouch '{marker}'\nexit 1\n")
    hook.chmod(0o700)
    monkeypatch.setenv("GIT_ASKPASS", str(hook))
    monkeypatch.setenv("GIT_SSL_NO_VERIFY", "true")
    monkeypatch.setenv("https_proxy", "https://invalid.invalid")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "url.file:///invalid.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", project.url)
    plan = await prepare_sync(project, "push")
    assert (plan.local, plan.remote) == (expected, original)
    assert len(plan.commits) == 1
    assert "<file:" not in plan.commits[0]
    assert git(remote, "rev-parse", "HEAD") == original
    with pytest.raises(GitError):
        await execute_sync(replace(plan, commits=("different",)))
    await execute_sync(plan)
    assert git(remote, "rev-parse", "HEAD") == expected
    assert not marker.exists()
    with pytest.raises(GitError):
        await execute_sync(plan)


async def test_pull_only_applies_after_fresh_approval(project):
    root = project.root
    git(root.parent, "clone", "origin.git", "second")
    other = root.parent / "second"
    commit(other, "first")
    git(other, "push")
    stale = await prepare_sync(project, "pull")
    expected = commit(other, "second")
    git(other, "push")
    with pytest.raises(GitError):
        await execute_sync(stale)
    assert (root / "note").read_text() == "original"
    hook = root / ".git/hooks/post-merge"
    hook.write_text("#!/bin/sh\ntouch hook-ran\n")
    hook.chmod(0o700)
    fresh = await prepare_sync(project, "pull")
    assert len(fresh.commits) == 2
    await execute_sync(fresh)
    assert git(root, "rev-parse", "HEAD") == expected
    assert (root / "note").read_text() == "second"
    assert not (root / "hook-ran").exists()


async def test_divergence_and_changed_local_tip_never_push(project):
    root = project.root
    remote = root.parent / "origin.git"
    original = git(remote, "rev-parse", "HEAD")
    commit(root, "first")
    plan = await prepare_sync(project, "push")
    commit(root, "second")
    with pytest.raises(GitError):
        await execute_sync(plan)
    assert git(remote, "rev-parse", "HEAD") == original
    git(root.parent, "clone", "origin.git", "other")
    other = root.parent / "other"
    commit(other, "diverged")
    git(other, "push")
    for action in ("pull", "push"):
        with pytest.raises(GitError):
            await prepare_sync(project, action)


async def test_untrusted_git_settings_fail_before_net_or_execution(project):
    root = project.root
    commit(root, "first")
    plan = await prepare_sync(project, "push")
    for option in (
        "alias.push",
        "credential.helper",
        "filter.x.smudge",
        "core.fsmonitor",
        "http.sslverify",
        "include.path",
        "url.file:///tmp.insteadOf",
        "remote.origin.pushurl",
    ):
        git(root, "config", option, "false")
        with pytest.raises(GitError, match="Unsupported local Git configuration"):
            await execute_sync(plan)
        git(root, "config", "--unset", option)
    git(root, "remote", "set-url", "origin", "https://different.example/project")
    with pytest.raises(GitError, match="Unexpected Git checkout"):
        await execute_sync(plan)


async def test_dirty_checkout_symlinks_and_exposed_auth_are_rejected(project):
    root = project.root
    commit(root, "first")
    (root / "note").write_text("dirty")
    with pytest.raises(GitError, match="stash"):
        await prepare_sync(project, "push")
    git(root, "restore", "note")
    project.auth_file.chmod(0o644)
    with pytest.raises(GitError, match="private"):
        await prepare_sync(project, "push")
    project.auth_file.chmod(0o600)
    (root / ".git/info/link").symlink_to(root.parent)
    with pytest.raises(GitError, match="Links"):
        await prepare_sync(project, "push")


def test_git_config_requires_explicit_private_operator_and_safe_destination(tmp_path):
    project = {"root": tmp_path, "url": "https://git.example.test/group/name.git", "branch": "main"}
    with pytest.raises(ValidationError):
        AgentConfig(file_git_projects=[project])
    for key, value in (
        ("url", "file:///tmp/other"),
        ("url", "https://user:token@example.test/name"),
        ("url", "https://example.test/../other"),
        ("branch", "--force"),
        ("branch", "a:b"),
        ("root", "relative"),
        ("auth_file", tmp_path / "secret"),
    ):
        with pytest.raises(ValidationError):
            GitProject(**{**project, key: value})
    configured = AgentConfig(
        allowed_user_ids=[1],
        telegram_operator_ids=[1],
        file_management_enabled=True,
        file_git_projects=[project],
    )
    assert configured.file_git_projects[0].root == tmp_path


async def test_remote_branch_rewind_during_approval_cannot_publish(project, monkeypatch):
    from ductor_bot.files import managed_git

    root = project.root
    remote = root.parent / "origin.git"
    first = git(remote, "rev-parse", "HEAD")
    commit(root, "second")
    await execute_sync(await prepare_sync(project, "push"))
    commit(root, "third")
    plan = await prepare_sync(project, "push")
    original = managed_git._sandbox_git

    def rewind_before_push(sandbox, candidate, *args):
        if args[0] == "push":
            # A normal fast-forward guard would accept this unexpected older tip.
            git(remote, "update-ref", "refs/heads/main", first, plan.remote)
        return original(sandbox, candidate, *args)

    monkeypatch.setattr(managed_git, "_sandbox_git", rewind_before_push)
    with pytest.raises(GitError):
        await execute_sync(plan)
    assert git(remote, "rev-parse", "HEAD") == first


async def test_pull_rejects_link_in_incoming_tree(project):
    root = project.root
    git(root.parent, "clone", "origin.git", "second")
    other = root.parent / "second"
    (other / "link").symlink_to("../private")
    git(other, "add", "link")
    git(other, "commit", "-m", "add link")
    git(other, "push")
    with pytest.raises(GitError, match="manual review"):
        await prepare_sync(project, "pull")
    assert not (root / "link").is_symlink()
