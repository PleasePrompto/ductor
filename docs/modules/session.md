# Conversation state and resets

Ductor identifies a normal conversation by transport, chat and optional
topic. A Telegram forum topic can use a different model and history from
the general chat. The topic name is a display hint, and the numeric ID
selects the conversation.

## Choose a reset deliberately

| Action | Result in this conversation |
| --- | --- |
| `/model` | Change the active target. Returning to a previous provider can resume its saved session. |
| `/reset` | Clear the currently selected provider's session and keep that selection. |
| `/new` | Select the configured default and clear that provider's session. Other provider histories can remain. |
| `/session <prompt>` | Start separate [named work](background.md) without resetting the foreground conversation. |

For example, if the default is Claude and the current chat uses Codex,
`/reset` starts a fresh Codex conversation. `/new` starts a fresh Claude
conversation. Neither removes workspace files or [persistent memory](workspace.md).
Both clear a pending one-shot automation report for that destination.

## When a conversation starts fresh

The default idle timeout is 1,440 minutes. A positive
`idle_timeout_minutes` limits inactivity. `daily_reset_enabled` adds a
boundary at `daily_reset_hour` in the configured time zone. A configured
`max_session_messages` also limits reuse. A session age warning alone does
not erase history.

A fresh provider session receives the eligible memory and context files.
A resumed session uses its provider's saved identifier. Ordinary provider
failures retain the conversation. Review the actual failure before resetting.

## State on disk

[SessionManager](../../ductor_bot/session/manager.py) stores `sessions.json`
in the agent home. Each conversation tracks its active provider, model,
reasoning effort and activity timestamps. Provider records hold session
IDs, message counts and available usage metrics.

The [key parser](../../ductor_bot/session/key.py) understands current
keys such as `tg:42:7` and legacy Telegram forms. The [direct API](api.md)
also uses the Telegram namespace for compatibility. Avoid overlapping IDs
unless clients are meant to share a conversation. Named conversations use
a separate `named_sessions.json` registry.

[Bot guides](README.md) · [Provider selection](cli.md) · [Telegram](bot.md)
