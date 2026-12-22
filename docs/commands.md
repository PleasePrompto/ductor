# Chat commands

In Telegram, send `/menu` for the common actions. The command picker is
intentionally short. Send `/help` for commands available to you. Some
controls depend on the chat, provider or configured permissions.

## Everyday work

| Command | Result |
| --- | --- |
| `/start`, `/menu` | Show the welcome or reopen the menu |
| `/model`, `/effort` | Choose a model or supported reasoning effort |
| `/status`, `/info`, `/diagnose` | Check the session, version and runtime |
| `/memory` | Read persistent notes |
| `/interrupt` | Stop the active request and continue the queue |
| `/stop` | Stop work in the current scope and discard queued messages |
| `/stop_all` | Stop work across agents. Check the impact on other chats first |
| `/reset` | Clear the current provider's session |
| `/new` | Select the configured default and clear its session |

A stop in a forum topic affects that topic. Outside a topic the scope can
include named sessions. Review [session behavior](modules/session.md)
before resetting. A reset leaves files and persistent memory intact.

## Parallel work and groups

| Command | Result |
| --- | --- |
| `/session <prompt>`, `/sessions` | Start or manage a named background session |
| `/tasks`, `/cron` | Inspect delegated work or manage scheduled jobs |
| `/agents`, `/agent_commands` | Check assistants and their supported commands |
| `/where`, `/leave <id>` | Review known chats or leave a group |
| `/repo` or `/folder` | Choose an approved project in an eligible forum topic |
| `/persona` | Choose a configured Claude role for the conversation |

## Private controls

Use the main bot in your own private chat. [Operator settings](modules/operators.md)
control access to host features.

| Command | Result |
| --- | --- |
| `/files` or `/showfiles` | View the ordinary read-only listing or open the enabled operator file manager |
| `/skills` | Browse skills and copy a command |
| `/account` | Switch to a configured Claude credential directory |
| `/restart`, `/upgrade` | Restart the bot or review an available update |

[Matrix](modules/matrix.md) and [Slack](slack-setup.md) have their own
interaction rules. On the host, see [terminal commands](modules/cli_commands.md)
for installation, service, Docker and agent management.

[Documentation home](README.md)
