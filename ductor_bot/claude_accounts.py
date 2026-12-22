"""Private, operator-provisioned Claude Code profiles."""

from __future__ import annotations

import os
import stat
from collections.abc import Mapping
from pathlib import Path


def private_account_dir(value: str) -> str:
    """Reject missing, shared or redirected profile directories at every launch."""
    try:
        path = Path(value).expanduser()
        if path.is_absolute() and path.resolve(strict=True) == path:
            info = path.lstat()
            if (
                os.name == "posix"
                and stat.S_ISDIR(info.st_mode)
                and info.st_uid == os.getuid()
                and stat.S_IMODE(info.st_mode) == 0o700
            ):
                return str(path)
    except (OSError, RuntimeError) as exc:
        msg = "Cannot resolve Claude profile directory"
        raise ValueError(msg) from exc
    msg = "Use an absolute, private POSIX directory owned by the bot with mode 0700"
    raise ValueError(msg)


def claude_account_env(env: Mapping[str, str], directory: str) -> dict[str, str]:
    """Route Claude through one profile without inheriting another login or endpoint."""
    clean = {
        key: value
        for key, value in env.items()
        if not key.upper().startswith(("ANTHROPIC_", "CLAUDE_", "CLAUDECODE"))
    }
    clean["CLAUDE_CONFIG_DIR"] = private_account_dir(directory)
    return clean
