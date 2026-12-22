# Install or upgrade ductor

For an existing installation, go to [Upgrade and uninstall](#upgrade-and-uninstall).
For a new bot, start in a private Telegram chat. Use a dedicated machine
account with access only to the projects and credentials it needs.

## Requirements

- Python 3.11 or newer and [pipx](https://pipx.pypa.io/stable/installation/) or [uv](https://docs.astral.sh/uv/).
- One supported [coding CLI](modules/cli.md) that can answer a prompt locally.
  Sign in as the account that will run ductor. For example, use `claude auth login`,
  `codex login` or `agy login` for the provider you installed.
- A Telegram bot token from [@BotFather](https://t.me/BotFather) and your
  numeric Telegram user ID. Keep the token out of chat messages, shell history,
  screenshots and issue reports. Use BotFather to revoke a leaked token.

## Install

Choose one method. A separate environment avoids conflicts with other Python software.

| Method | Command |
| --- | --- |
| pipx | `pipx install ductor` |
| uv | `uv tool install ductor` |
| pip in an activated virtual environment | `python -m pip install ductor` |
| Local source checkout | [Developer setup](developer_quickstart.md) |

## First run

1. Send `/newbot` to BotFather. Give your bot a name and a username.
2. Run `ductor` in a terminal. Select Telegram, enter the token locally
   and allow your numeric user ID. Leave groups disabled until you have
   checked the [access rules](../SECURITY.md).
3. Choose a provider and your time zone. Leave optional features off
   for the first test. The wizard creates `~/.ductor/config/config.json`
   and a [workspace](modules/workspace.md).
4. If you installed a service, check `ductor service status`. Otherwise
   keep the terminal open. Only one instance can poll a Telegram token.
5. Open the bot in Telegram. Send `/start`, then `/status`, then an
   [ordinary question](system_overview.md). Test the provider before
   enabling unattended work.

Run `ductor onboarding` to repeat setup. Review [configuration](config.md)
before changing transport credentials or access lists.

## Platform notes

| Platform | Check |
| --- | --- |
| Linux or VPS | Use an ordinary user. For a service, check the user systemd instance and whether it survives logout. Telegram polling needs outbound connectivity. No public inbound bot port is required. |
| macOS | Check that the login user's Launch Agent can find both ductor and the provider CLI. |
| Windows | Ensure the user running the scheduled task can find both executables. Restart the terminal after changing PATH. |

## Background service

Stop the foreground process before installing a service. Run `ductor service install`,
then `ductor service status` and `ductor service logs`. Test a normal message
after logging in again. See [service management](modules/service_management.md)
for start, stop and uninstall commands on each platform.

## Docker sandboxing

Docker is optional. Review [what still runs on the host](modules/infra.md)
before enabling it. An account with Docker control may be able to access
sensitive host data. Use a trusted Docker daemon and a BuildKit-capable build.

1. Check `docker info`. Run `ductor docker enable` and restart the bot.
2. Use `ductor docker mounts` to inspect paths. Add only required mounts
   with `ductor docker mount /path/to/project`. Inspect the mapped path
   under `/mnt/`. Remove access with `ductor docker unmount /path/to/project`.
3. Check provider access inside the container. Grok and OpenCode home mounts
   require separate consent through `docker.mount_grok_home` and
   `docker.mount_opencode_home`. The standard image omits AGY and Oh My Pi.
4. To refresh the image, first back up container-only data. Review
   [Docker settings](config.md#dockerconfig) and any extra packages.
   `ductor docker rebuild` stops the bot and removes the current container
   and image. The next start builds a replacement.

An unavailable container blocks interactive provider execution. Check
the daemon, build output and mount permissions before retrying.

## Matrix setup

Run `ductor install matrix` and follow the [Matrix guide](matrix-setup.md).
Restrict the account, users and rooms before inviting the bot.

## Slack setup

Run `ductor install slack`. Follow the [Slack guide](slack-setup.md) for
Socket Mode, tokens, events and access lists. Telegram operator mode requires
Telegram alone. A regular installation can use multiple [transports](modules/messenger.md).

## Direct API server (optional)

Read the [direct API guide](modules/api.md) before enabling the listener.
Restrict the bind address and protect access to the token. This service is
independent of the internal agent API. Both grant substantial access.

## Troubleshooting

| Symptom | First checks |
| --- | --- |
| No reply to `/start` | Check `ductor status`, the numeric user ID, token and any second poller. |
| The menu works but messages fail | Run the chosen CLI under the service account. Check login, model availability and `/diagnose`. |
| A group is silent | Check the user and group allowlists, Telegram privacy, mention handling and [quiet mode](modules/bot.md). |
| A scheduled report went missing | Check the time zone, destination and [delivery rules](modules/cron.md). |
| A webhook fails | Check the hook ID, sender authentication and [webhook listener](modules/webhook.md). |

Use the [log guide](modules/logging.md) to collect a minimal, redacted failure report.

## Upgrade and uninstall

If `ductor upgrade` on 0.20.2 reports an unsupported `--upgrade-strategy`
option under pipx, stop the bot, run `pipx upgrade ductor` and restart as
usual. Version 0.30 reads the pipx environment's backend before choosing
upgrade options. Check any extra integrations after a manual upgrade.

Back up your entire bot home privately, including hidden files. Stop any
other bots sharing the Python environment. Run `ductor upgrade` as the user
who owns the installation. For a manually managed update, stop the bot,
apply the command below and restart using its usual service manager.

| Installation | Upgrade |
| --- | --- |
| pipx | `pipx upgrade ductor` |
| uv tool | `uv tool upgrade ductor` |
| pip in a virtual environment | `python -m pip install --upgrade --upgrade-strategy eager ductor` |
| Source checkout | Check out the release and run `uv sync --locked --extra dev` |

For pip, include the extras you use, for example `'ductor[matrix,slack,api]'`.
Review [migration notes](release-0.30.md) and rebuild older Docker images.

The first startup adds missing defaults and refreshes managed tools.
Check `ductor --version`, `/status`, a previous conversation and any
custom [internal integrations](../SECURITY.md). Review tool backups before
reapplying local edits. To recover, stop the upgraded bot and restore the
previous environment and matching data backup together in a separate directory.
Keep the upgraded home until recovery is verified.

To uninstall, stop the service and run `ductor service uninstall` if registered.
Remove the package using the installer that created it, such as `pipx uninstall ductor`.
Keep your bot home until you have decided which data to retain.

[Documentation home](README.md)
