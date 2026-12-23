"""CLI backend factory -- returns the right provider based on config."""

from __future__ import annotations

import logging

from ductor_bot.cli.base import BaseCLI, CLIConfig

logger = logging.getLogger(__name__)


def create_cli(config: CLIConfig) -> BaseCLI:
    """Create a CLI backend instance based on ``config.provider``."""
    logger.debug("CLI factory creating provider=%s", config.provider)
    implementation: type[BaseCLI]
    if config.provider == "gemini":
        from ductor_bot.cli.gemini_provider import GeminiCLI

        implementation = GeminiCLI
    elif config.provider == "codex":
        from ductor_bot.cli.codex_provider import CodexCLI

        implementation = CodexCLI
    elif config.provider == "antigravity":
        from ductor_bot.cli.antigravity_provider import AntigravityCLI

        implementation = AntigravityCLI
    elif config.provider == "grok":
        from ductor_bot.cli.grok_provider import GrokCLI

        implementation = GrokCLI
    elif config.provider == "omp":
        from ductor_bot.cli.omp_provider import OmpCLI

        implementation = OmpCLI
    elif config.provider == "opencode":
        from ductor_bot.cli.opencode_provider import OpencodeCLI

        implementation = OpencodeCLI
    elif config.provider == "pi":
        from ductor_bot.cli.pi_provider import PiCLI

        implementation = PiCLI
    elif config.provider == "claude":
        from ductor_bot.cli.claude_provider import ClaudeCodeCLI

        implementation = ClaudeCodeCLI
    else:
        msg = "Unsupported provider. Configure provider and model separately."
        raise ValueError(msg)
    return implementation(config)
