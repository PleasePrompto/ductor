"""Private skill picker reads only the configured local metadata."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from ductor_bot.config import AgentConfig
from ductor_bot.workspace.paths import DuctorPaths
from ductor_bot.workspace.skill_catalog import load_catalog


def _skill(path: Path, fields: str = "") -> Path:
    path.mkdir(parents=True)
    file = path / "SKILL.md"
    file.write_text(
        f'---\nname: {path.name}\ndescription: "One: Two"\n{fields}---\nPrivate instructions'
    )
    return file


@pytest.fixture
def paths(tmp_path, monkeypatch):
    for name in ("USERPROFILE", "HOME", "CODEX_HOME", "GROK_HOME"):
        monkeypatch.setenv(name, str(tmp_path))
    return DuctorPaths(tmp_path / "home", home_defaults=tmp_path / "defaults")


def test_only_configured_canonical_and_bundled_sources(paths):
    skills = paths.skills_dir
    _skill(skills / "useful", "disable-model-invocation: true\n")
    _skill(skills / "hidden", "user-invocable: false\n")
    _skill(skills / "restart")
    _skill(skills / "ignored syntax")
    _skill(skills / "wrong").write_text("---\nname: mismatch\ndescription: invalid\n---")
    _skill(skills / "broken").write_text("---\nname: [\n---")
    bundled = _skill(paths.bundled_skills_dir / "bundled")
    (skills / "bundled").symlink_to(bundled.parent, target_is_directory=True)
    outside = _skill(paths.ductor_home / "outside")
    (skills / "outside").symlink_to(outside.parent, target_is_directory=True)
    linked = skills / "linked"
    linked.mkdir()
    (linked / "SKILL.md").symlink_to(outside)
    _skill(Path.home() / ".claude/skills/personal")
    _skill(Path.home() / ".claude/skills/useful")

    found = load_catalog(paths, AgentConfig())
    assert [s.command for s in found] == ["/bundled", "/useful", "/personal"]
    assert found[1].manual
    assert found[1].description == "One: Two"
    config = AgentConfig()
    config.skills.sync.claude = False
    assert [s.command for s in load_catalog(paths, config)] == ["/bundled", "/useful"]


def test_plugin_discovery_rejects_disabled_stale_or_outside_versions(paths):
    home = Path.home() / ".claude"
    base = home / "plugins/cache/market"
    good = base / "enabled/2"
    _skill(good / "skills/expected")
    _skill(good / ".other/skills/duplicate")
    _skill(base / "enabled/1/skills/old")
    _skill(base / "disabled/1/skills/disabled")
    _skill(home / "tmp/skills/other")
    _skill(base / "escaping/1/skills/external")
    (home / "settings.json").write_text(
        json.dumps(
            {
                "enabledPlugins": {
                    "enabled@market": True,
                    "escaping@market": True,
                    "disabled@market": False,
                    "outside@market": True,
                }
            }
        )
    )
    registry = home / "plugins/installed_plugins.json"
    registry.write_text(
        json.dumps(
            {
                "plugins": {
                    "enabled@market": [{"installPath": str(good)}],
                    "disabled@market": [{"installPath": str(base / "disabled/1")}],
                    "outside@market": [{"installPath": str(home / "tmp")}],
                    "escaping@market": [
                        {"installPath": str(base / "escaping/1"), "scope": "project"}
                    ],
                }
            }
        )
    )
    found = load_catalog(paths, AgentConfig())
    assert [s.command for s in found] == ["/enabled:expected"]
    registry.write_text("[")
    assert not load_catalog(paths, AgentConfig())
