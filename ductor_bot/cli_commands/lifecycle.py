"""Bot lifecycle CLI commands (stop, start, restart, uninstall, upgrade)."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
from typing import Literal, NoReturn

from rich.console import Console
from rich.panel import Panel

from ductor_bot.cli_commands.docker import _stop_docker_container
from ductor_bot.i18n import t_rich
from ductor_bot.infra.fs import robust_rmtree
from ductor_bot.infra.platform import is_windows
from ductor_bot.infra.restart import EXIT_RESTART
from ductor_bot.workspace.paths import resolve_paths

_console = Console()


def _re_exec_bot() -> NoReturn:
    """Re-exec the bot process (cross-platform).

    Spawns a new Python process running ``ductor_bot`` and exits the current one.
    Under a service manager the caller should ``sys.exit(EXIT_RESTART)`` instead.
    """
    subprocess.Popen([sys.executable, "-m", "ductor_bot"])
    sys.exit(0)


def _stop_service_if_running() -> bool:
    """Stop the managed service, if active, so an upgrade can restore it."""
    from ductor_bot.infra.service import is_service_installed, is_service_running, stop_service

    if is_service_installed() and is_service_running():
        stop_service(_console)
        return True
    return False


def stop_bot() -> Literal["service", "process", "stopped"]:
    """Stop this installation and its Docker container, leaving other bots alone."""
    from ductor_bot.infra.pidlock import _is_process_alive, _kill_and_wait

    # 1. Stop service to prevent respawn
    was_service = _stop_service_if_running() is True

    # 2. Kill PID-file instance
    paths = resolve_paths()
    pid_file = paths.ductor_home / "bot.pid"
    stopped = False

    if pid_file.exists():
        try:
            pid = int(pid_file.read_text(encoding="utf-8").strip())
        except (ValueError, OSError):
            pid = None
        if pid is not None and pid > 1 and pid != os.getpid() and _is_process_alive(pid):
            _console.print(t_rich("lifecycle.stopping_bot", pid=pid))
            _kill_and_wait(pid)
            pid_file.unlink(missing_ok=True)
            _console.print(t_rich("lifecycle.bot_stopped"))
            stopped = True
        else:
            pid_file.unlink(missing_ok=True)

    if not stopped and not was_service:
        _console.print(t_rich("lifecycle.no_instance"))

    # 3. Brief wait for file locks to release on Windows
    if is_windows() and stopped:
        time.sleep(1.0)

    # 4. Stop Docker container if enabled in config
    config_path = paths.config_path
    if config_path.exists():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
            docker = data.get("docker", {})
            if isinstance(docker, dict) and docker.get("enabled"):
                container = str(docker.get("container_name", "ductor-sandbox"))
                _stop_docker_container(container)
        except (json.JSONDecodeError, OSError):
            _console.print("[yellow]Cannot read Docker settings.[/yellow]")

    if was_service:
        return "service"
    return "process" if stopped else "stopped"


def start_bot(verbose: bool = False) -> None:
    """Load config and start the Telegram bot."""
    import logging

    from ductor_bot.__main__ import load_config, run_telegram
    from ductor_bot.logging_config import setup_logging

    paths = resolve_paths()
    setup_logging(verbose=verbose, log_dir=paths.logs_dir)
    config = load_config()
    from ductor_bot.i18n import init as init_i18n

    init_i18n(config.language)
    if not verbose:
        config_level = getattr(logging, config.log_level.upper(), logging.INFO)
        if config_level != logging.INFO:
            setup_logging(level=config_level, log_dir=paths.logs_dir)
    try:
        exit_code = asyncio.run(run_telegram(config))
    except KeyboardInterrupt:
        exit_code = 0
    if exit_code == EXIT_RESTART:
        if os.environ.get("DUCTOR_SUPERVISOR") or os.environ.get("INVOCATION_ID"):
            sys.exit(EXIT_RESTART)
        _re_exec_bot()
    elif exit_code:
        sys.exit(exit_code)


def cmd_restart() -> None:
    """Stop and re-exec the bot."""
    stop_bot()
    _re_exec_bot()


def uninstall() -> None:
    """Full uninstall: stop bot, remove Docker, delete workspace, uninstall package."""
    import questionary

    _console.print()
    _console.print(
        Panel(
            t_rich("lifecycle.uninstall.body"),
            title=t_rich("lifecycle.uninstall.title"),
            border_style="red",
            padding=(1, 2),
        ),
    )

    confirmed: bool | None = questionary.confirm(
        t_rich("lifecycle.uninstall.confirm"),
        default=False,
    ).ask()
    if not confirmed:
        _console.print(f"\n{t_rich('lifecycle.uninstall.cancelled')}\n")
        return

    # 1. Stop bot + Docker container + all ductor processes
    stop_bot()

    # 2. Remove Docker image
    paths = resolve_paths()
    if paths.config_path.exists():
        try:
            data = json.loads(paths.config_path.read_text(encoding="utf-8"))
            docker = data.get("docker", {})
            if isinstance(docker, dict) and docker.get("enabled") and shutil.which("docker"):
                image = str(docker.get("image_name", "ductor-sandbox"))
                _console.print(t_rich("lifecycle.uninstall.removing_image", image=image))
                subprocess.run(
                    ["docker", "rmi", image],
                    capture_output=True,
                    check=False,
                )
                _console.print(t_rich("lifecycle.uninstall.image_removed"))
        except (json.JSONDecodeError, OSError):
            pass

    # 3. Delete workspace
    ductor_home = paths.ductor_home
    if ductor_home.exists():
        robust_rmtree(ductor_home)
        if ductor_home.exists():
            _console.print(t_rich("lifecycle.uninstall.delete_warning", home=ductor_home))
        else:
            _console.print(t_rich("lifecycle.uninstall.deleted", home=ductor_home))

    # 4. Uninstall package
    _console.print(t_rich("lifecycle.uninstall.uninstalling"))
    if shutil.which("pipx"):
        subprocess.run(
            ["pipx", "uninstall", "ductor"],
            capture_output=True,
            check=False,
        )
    else:
        subprocess.run(
            [sys.executable, "-m", "pip", "uninstall", "-y", "ductor"],
            capture_output=True,
            check=False,
        )

    _console.print(
        Panel(
            t_rich("lifecycle.uninstall.done_body"),
            title=t_rich("lifecycle.uninstall.done_title"),
            border_style="green",
            padding=(1, 2),
        ),
    )
    _console.print()


def upgrade() -> None:
    """Stop bot, upgrade package, restart."""
    from ductor_bot.infra.install import detect_install_mode
    from ductor_bot.infra.updater import perform_upgrade_pipeline
    from ductor_bot.infra.version import get_current_version

    mode = detect_install_mode()
    if mode == "dev":
        _console.print(
            Panel(
                t_rich("lifecycle.upgrade.dev_body"),
                title=t_rich("lifecycle.upgrade.dev_title"),
                border_style="yellow",
                padding=(1, 2),
            ),
        )
        return

    _console.print()
    _console.print(
        Panel(
            t_rich("lifecycle.upgrade.body"),
            title=t_rich("lifecycle.upgrade.title"),
            border_style="cyan",
            padding=(1, 2),
        ),
    )

    current = get_current_version()

    # Remember how this bot was started, including when there is no newer wheel.
    previous = stop_bot()

    # 2. Upgrade + verification pipeline
    _console.print(t_rich("lifecycle.upgrade.upgrading"))
    try:
        changed, actual, output = asyncio.run(perform_upgrade_pipeline(current_version=current))
    finally:
        if previous == "service":
            from ductor_bot.infra.service import start_service

            start_service(_console)
    if output:
        _console.print(output, markup=False, style="dim")

    if changed:
        _console.print(t_rich("lifecycle.upgrade.complete", old=current, new=actual))
    else:
        _console.print(t_rich("lifecycle.upgrade.unchanged", version=actual))

    if previous != "service" and (changed or (previous == "process" and actual == current)):
        _console.print(t_rich("lifecycle.upgrade.restarting"))
        _re_exec_bot()
