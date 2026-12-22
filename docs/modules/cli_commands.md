# Terminal commands

Run these commands on the bot host as the account that owns the installation.
For Telegram commands, use [the chat guide](bot.md).

| Command | What it does |
| --- | --- |
| `ductor` | Starts in the foreground or launches [first-run setup](setup_wizard.md). |
| `ductor --version`, `ductor help` | Prints the installed version or command reference. |
| `ductor status` | Inspects local configuration, providers and running state. |
| `ductor stop` | Stops the managed service first, then the instance identified by `bot.pid` and its configured Docker container. |
| `ductor restart` | Stops the current instance and launches Ductor in the current terminal. |
| `ductor upgrade` | Runs the package upgrade workflow and checks the installed version. |
| `ductor onboarding`, `ductor reset` | Stops the bot and runs setup again. |
| `ductor uninstall` | Starts an interactive removal workflow. Back up user data before confirming. |

## Manage optional features

- `ductor service` supports `install`, `status`, `start`, `stop`, `logs` and
  `uninstall`. Use [service commands](service_management.md) to keep an
  existing background installation under its platform supervisor.
- `ductor agents list` shows configured assistants. `ductor agents add <name>`
  starts interactive Telegram setup. Review [multi-agent storage](multiagent.md)
  before `ductor agents remove <name>`.
- `ductor install matrix`, `ductor install slack` and `ductor install api`
  install optional Python integrations. `ductor api enable` and `ductor api disable`
  change [direct client access](api.md).
- `ductor docker` supports `enable`, `disable`, `rebuild`, `mounts`,
  `mount`, `unmount`, `extras`, `extras-add` and `extras-remove`.
  Review [container permissions](infra.md) before adding paths.

After an upgrade, check `ductor --version` and `ductor service status` or
`ductor status`. The upgrade workflow distinguishes an active service, a
foreground process and an already stopped bot. Inspect the reported outcome
before starting another copy.

[Bot guides](README.md) · [Logs](logging.md) · [Background services](service_management.md)
