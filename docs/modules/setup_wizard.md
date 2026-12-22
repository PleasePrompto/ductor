# First run

Run `ductor` from the account that will own the workspace and the provider
credentials. A service running as another user sees different home directories
and may have a different executable search path.

## Get the first reply

1. Install the bot and a supported [provider CLI](cli.md) using the
   [installation guide](../installation.md). Sign in locally with that CLI.
2. Run `ductor`. If a configured transport lacks required settings, the wizard
   checks available providers and asks which transport to configure.
3. For Telegram, enter the bot token and your **numeric user ID**. A group ID
   alone cannot authorize a user. Keep secrets in the local setup prompt.
   For [Matrix](../matrix-setup.md) or [Slack](../slack-setup.md), use a separate
   bot identity and restrict allowed rooms or channels and users.
4. Choose the time zone used by scheduled work. Review [Docker behavior](infra.md)
   before enabling a container or additional packages.
5. The wizard writes `~/.ductor/config/config.json` and initializes the
   [workspace](workspace.md). If you install a [service](service_management.md),
   check `ductor service status`. Otherwise the bot starts in the foreground.
6. In a private Telegram chat, send `/start` and `/status`. Send a short message
   to verify that the provider can actually answer. A working menu alone
   verifies only the messaging connection.

## Revisit setup

Use `ductor status` to inspect the active installation. If the wizard keeps
returning, check the selected home and **every** transport listed in
`transports`. With an empty list, Ductor uses the single `transport` field.

Both `ductor onboarding` and `ductor reset` stop the bot before rerunning
setup. Back up your private settings and workspace before changing a configured
installation. In Telegram, `/reset` only resets the [current conversation](session.md).

[Bot guides](README.md) · [Terminal commands](cli_commands.md) · [Security boundaries](security.md)
