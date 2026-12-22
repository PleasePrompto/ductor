"""One restricted Linux service per Telegram topic. No operator credentials or tools."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import socket
import stat
import struct
import sys
from pathlib import Path

from ductor_bot.infra.process_tree import force_kill_process_tree

logger = logging.getLogger(__name__)
_REQUEST_LIMIT = 4096
_REPLY_LIMIT = 4000
_TIMEOUT = 90
_FRAME_LIMIT = 65536


def distinct_uid(system_user: str, *, worker: bool = True) -> int:
    """Reject missing users, root, shared identities and unsupported platforms."""
    if sys.platform != "linux" or not re.fullmatch(r"[a-z_][a-z0-9_-]{0,30}", system_user):
        raise ValueError("Managed topics require a Linux service account")
    import pwd

    try:
        account = pwd.getpwnam(system_user)
        uid = account.pw_uid
    except KeyError as exc:
        raise ValueError("Managed topic service account does not exist") from exc
    if not os.geteuid() or os.getuid() != os.geteuid() or uid in (0, os.geteuid()):
        raise ValueError("The topic worker and bot must use distinct non-root accounts")
    if worker and (
        account.pw_gid in (0, os.getegid())
        or Path(account.pw_shell).name not in {"nologin", "false"}
    ):
        raise ValueError("Use a non-login topic account with a separate primary group")
    return uid


def _socket_path(system_user: str) -> Path:
    return Path("/run") / f"ductor-topic-{system_user}" / "worker.sock"


def _verify_peer(writer: asyncio.StreamWriter, uid: int) -> None:
    sock = writer.get_extra_info("socket")
    credentials = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    if struct.unpack("3i", credentials)[1] != uid:
        raise PermissionError("Unexpected peer identity")


async def _receive(reader: asyncio.StreamReader) -> str:
    frame = await reader.readline()
    if not frame.startswith(b'"') or not frame.endswith(b"\n"):
        raise ValueError("Incomplete topic frame")
    value = json.loads(frame)
    if not isinstance(value, str) or not value.strip() or len(value) > _REQUEST_LIMIT:
        raise ValueError("Invalid topic frame")
    return value


async def _send(writer: asyncio.StreamWriter, text: str) -> None:
    writer.write(json.dumps(text).encode() + b"\n")
    await writer.drain()


async def ask_worker(system_user: str, prompt: str) -> str:
    """Authenticate the worker before sending the prompt. Never launch a local CLI."""
    uid = await asyncio.to_thread(distinct_uid, system_user)
    async with asyncio.timeout(_TIMEOUT + 5):
        reader, writer = await asyncio.open_unix_connection(
            _socket_path(system_user), limit=_FRAME_LIMIT
        )
        try:
            _verify_peer(writer, uid)
            await _send(writer, prompt)
            return await _receive(reader)
        finally:
            writer.close()
            await writer.wait_closed()


async def _reply(executable: Path, home: Path, prompt: str) -> str:
    """Run one tool-free, non-persistent request in a private service home."""
    proc = await asyncio.create_subprocess_exec(
        str(executable),
        "-p",
        "--safe-mode",
        "--tools",
        "",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--permission-mode",
        "dontAsk",
        "--output-format",
        "text",
        env={"HOME": str(home), "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"},
        cwd=home,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        assert proc.stdin
        assert proc.stdout
        proc.stdin.write(prompt.encode())
        await proc.stdin.drain()
        proc.stdin.close()
        output = bytearray()
        while data := await proc.stdout.read(8192):
            output.extend(data)
            if len(output) > _FRAME_LIMIT:
                raise ValueError("Worker reply too long")
        if await proc.wait() != 0:
            raise ValueError("Worker provider failed")
        # Telegram counts UTF-16 units. Do not send a partial surrogate pair.
        result = output.decode().strip().encode("utf-16-le")
        return result[: 2 * _REPLY_LIMIT].decode("utf-16-le", errors="ignore")
    finally:
        if proc.returncode is None:
            force_kill_process_tree(proc.pid)
            await proc.communicate()


def _trusted_executable(executable: Path) -> Path:
    """Resolve the launch target once and reject worker-writable installation trees."""
    if not executable.is_absolute():
        raise PermissionError("Use an absolute CLI executable path")
    resolved = executable.resolve(strict=True)
    for path in (resolved, *resolved.parents):
        info = path.lstat()
        if info.st_uid != 0 or info.st_mode & 0o022:
            raise PermissionError("Use a root-controlled CLI installation")
    if not resolved.is_file() or not os.access(resolved, os.X_OK):
        raise PermissionError("Use an executable CLI file")
    return resolved


def _verify_service(home: Path, runtime: Path) -> None:
    """Require service hardening, private state and a trusted executable."""
    status = Path("/proc/self/status").read_text().splitlines()
    if "NoNewPrivs:\t1" not in status or "CapEff:\t0000000000000000" not in status:
        raise PermissionError("The topic worker requires NoNewPrivileges and no capabilities")
    for folder, mode in ((home, 0o700), (runtime, 0o750)):
        info = folder.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.geteuid()
            or info.st_gid != os.getegid()
            or stat.S_IMODE(info.st_mode) != mode
            or folder.resolve() != folder
        ):
            raise PermissionError("Invalid worker home or runtime directory")


async def _serve(bot_user: str, executable: Path) -> None:
    bot_uid = distinct_uid(bot_user, worker=False)
    import pwd

    if set(os.getgroups()) - {os.getegid()}:
        raise PermissionError("The topic worker must not have supplemental group access")
    bot = pwd.getpwuid(bot_uid)
    if os.getegid() in (0, bot.pw_gid):
        raise PermissionError("Use a separate non-root worker group")
    if os.access(bot.pw_dir, os.X_OK):
        raise PermissionError("Block access to the bot home in the worker service")
    user = pwd.getpwuid(os.geteuid())
    home, path = Path(user.pw_dir), _socket_path(user.pw_name)
    _verify_service(home, path.parent)
    executable = _trusted_executable(executable)
    lock = asyncio.Lock()

    async def serve_request(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            _verify_peer(writer, bot_uid)
            if lock.locked():
                return
            async with lock, asyncio.timeout(_TIMEOUT):
                prompt = await _receive(reader)
                await _send(writer, await _reply(executable, home, prompt))
        except (OSError, ValueError):
            logger.warning("Rejected or failed managed topic request")
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_unix_server(serve_request, path=path, limit=_FRAME_LIMIT)
    async with server:
        path.chmod(0o660)
        await server.serve_forever()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bot-user", required=True)
    parser.add_argument("--claude", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(_serve(args.bot_user, args.claude))


if __name__ == "__main__":
    main()
