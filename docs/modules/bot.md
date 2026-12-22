# Use Ductor in Telegram

Send `/start` in a private chat. The welcome image opens the main controls.
Use `/menu` to reopen them without restarting the conversation. `/help`
shows the full command list, including commands hidden from Telegram's
compact command picker.

## Choose a control

| Goal | Command or button |
| --- | --- |
| Check the active provider and session | `/status` |
| Change model or reasoning effort | `/model`, `/effort` |
| View the agent's persistent notes | `/memory` |
| Keep the current provider and start fresh | `/reset` |
| Return to the configured default provider | `/new` |
| Interrupt the current request while keeping the queue | `/interrupt` |
| Cancel work in the current scope | `/stop` |
| Stop work across agents | `/stop_all` |
| Start or find a [parallel conversation](background.md) | `/session`, `/sessions` |
| Inspect delegated work or scheduled jobs | [Tasks](tasks.md), [Cron](cron.md) |
| Browse files | `/files` or the existing `/showfiles` alias |
| Check installation health | `/diagnose`, `/info` |

A forum topic has its own [conversation](session.md). A topic-specific
`/stop` targets foreground work in that topic. Without a topic, the stop
scope is wider and can include named sessions. Review `/tasks` separately
for work delegated to other agents.

## Add a group deliberately

Set `allowed_user_ids` and `allowed_group_ids`. A permitted group does not
grant every member access. Use `group_mention_only` if users should address
the bot explicitly or reply to it. Telegram privacy settings also affect which
updates reach the bot. Use `/where` to inspect known chats and `/leave` to
remove the bot from a chat.

| `group_quiet` | Behavior in groups |
| --- | --- |
| `off` | Normal queue and streaming behavior. |
| `no_indicators` | Suppresses intermediate activity and posts the final reply. |
| `reply_only` | Processes eligible messages but posts only when the user replies to the bot. |

Quiet groups also suppress an exact `<<SILENT_ACK>>` response. Other text
containing that string remains visible. Quiet modes still send accepted
messages to the provider and can incur usage. Set `group_media_error_notify`
to `false` to keep group download failures in logs. Private chats still get
an error message.

## Protect administrative actions

Use the main bot's private chat for `/restart` and `/upgrade`.
Explicit operators also get the [skill browser](skill_system.md) and, when
configured, [Claude profiles](operators.md#switch-claude-code-accounts).
In eligible forum topics, use `/repo` or `/folder` to
[choose a working directory](operators.md#choose-a-project-in-a-forum-topic).
Use [`/persona`](personas.md) to choose a configured Claude role for the
conversation. Operators sharing the topic also share that choice.
[Operator controls](operators.md) add account switching, restricted project
files and isolated guest topics. Keep a normal group separate from a guest
group. The host agent can run tools on the machine.

## Diagnose missing replies

1. Check `/status` in a private chat. Inspect group IDs, mention rules,
   topic and quiet mode.
2. Try `/menu` again if an old keyboard no longer responds.
3. Check [logs](logging.md) for a failed download, provider error or a second
   poller. Network recovery preserves the update offset while polling reconnects.

The [local Telegram simulation](../../tests/integration/test_telegram_e2e.py)
runs the aiogram dispatcher against a loopback Bot API. It covers polling,
authorization, menus, cancellation, private file controls and quiet groups.

[Bot guides](README.md) · [Messaging transports](messenger.md) · [Files](files.md)
