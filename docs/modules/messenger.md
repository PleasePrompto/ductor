# Choose a messaging transport

Ductor supports Telegram, Matrix and Slack. Choose a transport whose users
can be trusted with the configured agent. Review room and channel membership
before giving that agent host access.

| Transport | Setup | Conversation boundary |
| --- | --- | --- |
| Telegram | [Telegram controls](bot.md) | Chat and optional forum topic |
| Matrix | [Matrix setup](../matrix-setup.md) | Room |
| Slack Socket Mode | [Slack setup](../slack-setup.md) | Channel and applicable reply thread |

## Connect more than one transport

Configure each transport separately, including its credentials and allowlists.
Then set the active list and restart.

```json
{
  "transports": ["telegram", "matrix"]
}
```

The first entry is primary. An empty list uses the single `transport` field.
The [transport registry](../../ductor_bot/messenger/registry.py) builds
one adapter per entry. They share the orchestrator, provider processes,
agent workspace, memory and automation observers. A separate conversation
key does not prevent an agent from reading workspace files from another chat.

The [message bus](bus.md) routes targeted results and broadcasts. Review
notification targets and test an innocuous scheduled message before using
private data. An unavailable target can trigger a fallback on another transport.
[Telegram operator mode](operators.md) requires Telegram alone.

## Know who can trigger work

- **Telegram** checks the sender and, in groups, the chat allowlist. Mention
  filtering is an additional condition.
- **Matrix and Slack** treat empty allowlists as unrestricted at that level.
  In group rooms or channels, `group_mention_only` can bypass the user
  allowlist. Restrict room or channel membership accordingly.
- Slack direct messages bypass the channel list. Restrict `slack.allowed_users`
  to protect direct access. Replies in an existing mentioned thread can
  continue the conversation without another mention.

## Trace a missing notification

Check the target's transport, chat and optional topic. Then verify that
the receiving adapter is registered and can still post in that destination.
A successful provider request and successful delivery are separate outcomes.

[Bot guides](README.md) · [Matrix rooms](matrix.md) · [Direct API](api.md)
