"""Tests for update observer, upgrade execution, and sentinel lifecycle."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

from ductor_bot.infra.updater import (
    UpdateObserver,
    _build_upgrade_command,
    consume_upgrade_sentinel,
    perform_upgrade_pipeline,
    write_upgrade_sentinel,
)
from ductor_bot.infra.version import VersionInfo

# ---------------------------------------------------------------------------
# Upgrade Sentinel
# ---------------------------------------------------------------------------


class TestUpgradeSentinel:
    """Test sentinel write/read/delete lifecycle."""

    def test_write_and_consume(self, tmp_path: Path) -> None:
        write_upgrade_sentinel(tmp_path, chat_id=42, old_version="1.0.0", new_version="2.0.0")
        sentinel_file = tmp_path / "upgrade-sentinel.json"
        assert sentinel_file.exists()

        data = consume_upgrade_sentinel(tmp_path)
        assert data is not None
        assert data["chat_id"] == 42
        assert data["old_version"] == "1.0.0"
        assert data["new_version"] == "2.0.0"

        # File should be deleted after consumption
        assert not sentinel_file.exists()

    def test_consume_returns_none_when_absent(self, tmp_path: Path) -> None:
        assert consume_upgrade_sentinel(tmp_path) is None

    def test_consume_deletes_corrupt_file(self, tmp_path: Path) -> None:
        sentinel = tmp_path / "upgrade-sentinel.json"
        sentinel.write_text("not valid json{{{", encoding="utf-8")

        result = consume_upgrade_sentinel(tmp_path)
        assert result is None
        assert not sentinel.exists()

    def test_write_creates_directory(self, tmp_path: Path) -> None:
        nested = tmp_path / "deep" / "dir"
        write_upgrade_sentinel(nested, chat_id=1, old_version="0.1", new_version="0.2")
        assert (nested / "upgrade-sentinel.json").exists()

    def test_double_consume_returns_none(self, tmp_path: Path) -> None:
        write_upgrade_sentinel(tmp_path, chat_id=1, old_version="1.0", new_version="2.0")
        first = consume_upgrade_sentinel(tmp_path)
        second = consume_upgrade_sentinel(tmp_path)
        assert first is not None
        assert second is None

    def test_sentinel_content_is_valid_json(self, tmp_path: Path) -> None:
        write_upgrade_sentinel(tmp_path, chat_id=99, old_version="1.0.0", new_version="1.1.0")
        raw = (tmp_path / "upgrade-sentinel.json").read_text(encoding="utf-8")
        data = json.loads(raw)
        assert data == {"chat_id": 99, "old_version": "1.0.0", "new_version": "1.1.0"}


class TestPerformUpgradePipeline:
    """Test upgrade pipeline behavior (verification + retry)."""

    def test_pipx_keeps_extras_and_target_in_one_transaction(self) -> None:
        with patch("importlib.util.find_spec", side_effect=lambda name: name == "nacl" or None):
            cmd = _build_upgrade_command(mode="pipx", target_version="2.0.0", force_reinstall=False)
        assert cmd[:3] == ["pipx", "runpip", "ductor"]
        assert cmd[-1] == "ductor[api]==2.0.0"
        assert "eager" in cmd

    def test_pipx_uv_backend_only_gets_supported_options(self, tmp_path: Path) -> None:
        (tmp_path / "pipx_metadata.json").write_text('{"backend":"uv"}')
        with patch("sys.prefix", str(tmp_path)):
            cmd = _build_upgrade_command(mode="pipx", target_version="2.0.0", force_reinstall=True)
        assert cmd[:3] == ["pipx", "runpip", "ductor"]
        assert "--upgrade-strategy" not in cmd
        assert "--upgrade" in cmd
        assert "--reinstall" in cmd
        assert "--no-cache" in cmd
        assert cmd[-1].endswith("==2.0.0")

    def test_build_uv_upgrade_command(self) -> None:
        cmd = _build_upgrade_command(
            mode="uv",
            target_version=None,
            force_reinstall=False,
        )

        assert cmd == ["uv", "tool", "upgrade", "ductor"]

    def test_build_uv_reinstall_command_with_target(self) -> None:
        cmd = _build_upgrade_command(
            mode="uv",
            target_version="2.0.0",
            force_reinstall=True,
        )

        assert cmd == ["uv", "tool", "upgrade", "--reinstall", "ductor==2.0.0"]

    async def test_changes_on_first_attempt(self) -> None:
        with (
            patch(
                "ductor_bot.infra.updater._perform_upgrade_impl",
                new=AsyncMock(return_value=(True, "first-pass")),
            ) as mock_upgrade,
            patch(
                "ductor_bot.infra.updater._wait_for_version_change",
                new=AsyncMock(return_value="2.0.0"),
            ),
        ):
            changed, version, output = await perform_upgrade_pipeline(current_version="1.0.0")

        assert changed is True
        assert version == "2.0.0"
        assert "first-pass" in output
        mock_upgrade.assert_called_once_with(target_version=None, force_reinstall=False)

    async def test_retries_with_target_when_unchanged(self) -> None:
        with (
            patch(
                "ductor_bot.infra.updater._perform_upgrade_impl",
                new=AsyncMock(side_effect=[(True, "first-pass"), (True, "retry-pass")]),
            ) as mock_upgrade,
            patch(
                "ductor_bot.infra.updater._wait_for_version_change",
                new=AsyncMock(side_effect=["1.0.0", "2.0.0"]),
            ),
        ):
            changed, version, output = await perform_upgrade_pipeline(
                current_version="1.0.0",
                target_version="2.0.0",
            )

        assert changed is True
        assert version == "2.0.0"
        assert "first-pass" in output
        assert "retry-pass" in output
        assert mock_upgrade.call_args_list[0].kwargs["target_version"] == "2.0.0"
        assert mock_upgrade.call_count == 2
        assert mock_upgrade.call_args_list[1].kwargs == {
            "target_version": "2.0.0",
            "force_reinstall": True,
        }

    async def test_rejects_downgrade_and_invalid_target_before_invoking_installer(self) -> None:
        with patch("ductor_bot.infra.updater._perform_upgrade_impl", new_callable=AsyncMock) as run:
            for target in ("1.0.0", "0.19.1", "1.0.1 --extra-index-url", "2.0.0+fork"):
                changed, installed, _ = await perform_upgrade_pipeline(
                    current_version="1.0.0", target_version=target
                )
                assert not changed
                assert installed == "1.0.0"
            run.assert_not_called()

    async def test_unexpected_installed_version_cannot_trigger_restart(self) -> None:
        with (
            patch("ductor_bot.infra.updater._perform_upgrade_impl", return_value=(True, "ok")),
            patch("ductor_bot.infra.updater._wait_for_version_change", return_value="0.0.0"),
        ):
            changed, _, _ = await perform_upgrade_pipeline(
                current_version="1.0.0", target_version="2.0.0"
            )
        assert not changed

    async def test_returns_unchanged_when_no_retry_target(self) -> None:
        with (
            patch(
                "ductor_bot.infra.updater._perform_upgrade_impl",
                new=AsyncMock(return_value=(True, "first-pass")),
            ),
            patch(
                "ductor_bot.infra.updater._wait_for_version_change",
                new=AsyncMock(return_value="1.0.0"),
            ),
            patch(
                "ductor_bot.infra.updater._resolve_retry_target",
                new=AsyncMock(return_value=None),
            ),
        ):
            changed, version, output = await perform_upgrade_pipeline(current_version="1.0.0")

        assert changed is False
        assert version == "1.0.0"
        assert "first-pass" in output


# ---------------------------------------------------------------------------
# UpdateObserver
# ---------------------------------------------------------------------------


class TestUpdateObserver:
    """Test background version check observer."""

    async def test_notifies_on_new_version(self) -> None:
        info = VersionInfo(current="1.0.0", latest="2.0.0", update_available=True, summary="New!")
        notify = AsyncMock()
        observer = UpdateObserver(notify=notify)

        with (
            patch("ductor_bot.infra.updater.check_pypi", return_value=info),
            patch("ductor_bot.infra.updater._INITIAL_DELAY_S", 0),
            patch("ductor_bot.infra.updater._CHECK_INTERVAL_S", 0.01),
        ):
            observer.start()
            await asyncio.sleep(0.1)
            await observer.stop()

        notify.assert_called_once_with(info)

    async def test_does_not_notify_when_up_to_date(self) -> None:
        info = VersionInfo(current="1.0.0", latest="1.0.0", update_available=False, summary="")
        notify = AsyncMock()
        observer = UpdateObserver(notify=notify)

        with (
            patch("ductor_bot.infra.updater.check_pypi", return_value=info),
            patch("ductor_bot.infra.updater._INITIAL_DELAY_S", 0),
            patch("ductor_bot.infra.updater._CHECK_INTERVAL_S", 0.01),
        ):
            observer.start()
            await asyncio.sleep(0.1)
            await observer.stop()

        notify.assert_not_called()

    async def test_deduplicates_same_version(self) -> None:
        info = VersionInfo(current="1.0.0", latest="2.0.0", update_available=True, summary="New!")
        notify = AsyncMock()
        observer = UpdateObserver(notify=notify)

        with (
            patch("ductor_bot.infra.updater.check_pypi", return_value=info),
            patch("ductor_bot.infra.updater._INITIAL_DELAY_S", 0),
            patch("ductor_bot.infra.updater._CHECK_INTERVAL_S", 0.01),
        ):
            observer.start()
            # Let multiple check cycles run
            await asyncio.sleep(0.15)
            await observer.stop()

        # Should only notify once for the same version
        notify.assert_called_once()

    async def test_handles_check_failure_gracefully(self) -> None:
        notify = AsyncMock()
        observer = UpdateObserver(notify=notify)

        with (
            patch("ductor_bot.infra.updater.check_pypi", side_effect=RuntimeError("network")),
            patch("ductor_bot.infra.updater._INITIAL_DELAY_S", 0),
            patch("ductor_bot.infra.updater._CHECK_INTERVAL_S", 0.01),
        ):
            observer.start()
            await asyncio.sleep(0.1)
            await observer.stop()

        notify.assert_not_called()

    async def test_handles_none_from_check_pypi(self) -> None:
        notify = AsyncMock()
        observer = UpdateObserver(notify=notify)

        with (
            patch("ductor_bot.infra.updater.check_pypi", return_value=None),
            patch("ductor_bot.infra.updater._INITIAL_DELAY_S", 0),
            patch("ductor_bot.infra.updater._CHECK_INTERVAL_S", 0.01),
        ):
            observer.start()
            await asyncio.sleep(0.1)
            await observer.stop()

        notify.assert_not_called()

    async def test_stop_without_start_is_safe(self) -> None:
        observer = UpdateObserver(notify=AsyncMock())
        await observer.stop()  # Should not raise

    async def test_notifies_again_for_newer_version(self) -> None:
        call_count = 0
        versions = [
            VersionInfo(current="1.0.0", latest="2.0.0", update_available=True, summary="v2"),
            VersionInfo(current="1.0.0", latest="3.0.0", update_available=True, summary="v3"),
        ]

        async def mock_check() -> VersionInfo:
            nonlocal call_count
            idx = min(call_count, len(versions) - 1)
            call_count += 1
            return versions[idx]

        notify = AsyncMock()
        observer = UpdateObserver(notify=notify)

        with (
            patch("ductor_bot.infra.updater.check_pypi", side_effect=mock_check),
            patch("ductor_bot.infra.updater._INITIAL_DELAY_S", 0),
            patch("ductor_bot.infra.updater._CHECK_INTERVAL_S", 0.01),
        ):
            observer.start()
            await asyncio.sleep(0.15)
            await observer.stop()

        assert notify.call_count == 2
