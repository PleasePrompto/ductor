# ductor documentation

Run a coding agent on your computer and talk to it from Telegram. Start with
one private chat and one authenticated CLI. Add projects, other messengers
and background work when you need them.

## Get running

| I want to… | Read |
| --- | --- |
| Connect a Telegram bot, update or move an installation | [Installation and upgrades](installation.md) |
| Try a prompt and understand what the bot remembers | [First conversation](system_overview.md) |
| Find a command or stop a request | [Chat commands](commands.md) and [terminal commands](modules/cli_commands.md) |
| Choose a coding CLI or a local model | [Provider guide](modules/cli.md) and [local models](config.md#use-a-local-model-through-codex) |
| Diagnose startup and login failures | [First run](modules/setup_wizard.md) and [logs](modules/logging.md) |

## Set up your workflow

- [Telegram](modules/bot.md) covers the menu, forum topics, quiet groups and media.
- [Operator controls](modules/operators.md) explains who can select a project, switch Claude profiles, manage files, run Git or use a restricted guest topic.
- [Automation](automation.md) walks through background tasks, reports and event triggers.
- [Configuration](config.md) describes the fields in `~/.ductor/config/config.json`. Check [what requires a restart](modules/config_reload.md).
- [Matrix](matrix-setup.md), [Slack](slack-setup.md) and the [direct API](modules/api.md) are optional.

## Maintain the bot

Review the [security guide](../SECURITY.md) before granting anyone access.
For a specific feature, browse the [bot guides](modules/README.md).
For changes to the code, start with [architecture](architecture.md) and
[local testing](developer_quickstart.md).

[What changed in 0.30](release-0.30.md) · [Contribution review](review-0.30.md) · [Contributors](../CONTRIBUTORS.md) · [Project home](../README.md)
