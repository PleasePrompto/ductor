"""Only framework templates should rewrite references to Ductor-owned paths."""

from __future__ import annotations

from pathlib import Path

from ductor_bot.files.prompt import MediaInfo, build_media_prompt
from ductor_bot.orchestrator.hooks import (
    DELEGATION_BRIEF,
    MAINMEMORY_REMINDER,
    HookContext,
    MessageHookRegistry,
)
from ductor_bot.workspace.anchor import anchor_workspace_paths


def test_anchor_is_idempotent_and_preserves_relative_project_references(tmp_path: Path) -> None:
    template = "tools/task_tools/a.py memory_system/MAINMEMORY.md user_tools/ cron_tasks/"
    result = anchor_workspace_paths(template, tmp_path)
    assert result == " ".join((tmp_path.as_posix() + "/" + token) for token in template.split())
    assert anchor_workspace_paths(result, tmp_path) == result
    assert anchor_workspace_paths(template, None) == template
    other = "src/tools/test.py ../tools/test.py /tools/a my-tools/foo https://example.com/tools/a"
    assert anchor_workspace_paths(other, tmp_path) == other


def test_hooks_anchor_generated_sections_only(tmp_path: Path) -> None:
    hooks = MessageHookRegistry()
    hooks.register(MAINMEMORY_REMINDER)
    hooks.register(DELEGATION_BRIEF)
    user = "Update tools/project.py and leave memory_system/ untouched"
    prompt = hooks.apply(user, HookContext(1, 0, True, "claude", "opus"), workspace=tmp_path)
    assert prompt.startswith(user)
    assert f"{tmp_path.as_posix()}/tools/task_tools/create_task.py" in prompt
    assert " tools/task_tools/" not in prompt


def test_media_paths_keep_caption_and_name_intact(tmp_path: Path) -> None:
    media = MediaInfo(
        "Open tools/custom.py",
        "tools/user.wav",
        "audio",
        "voice",
        tmp_path / "telegram_files" / "voice.wav",
    )
    prompt = build_media_prompt(media, tmp_path, absolute_paths=True)
    assert f"Path: {media.path}" in prompt
    assert f"{tmp_path / 'tools' / 'media_tools'}/transcribe_audio.py" in prompt
    assert "Original filename: tools/user.wav" in prompt
    assert prompt.endswith("User message: Open tools/custom.py")
