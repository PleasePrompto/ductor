# Check an active conversation periodically

Enable `heartbeat.enabled` when you want the agent to revisit an ongoing
conversation and report an important change. For a check that should run
without an active conversation, use a [scheduled job](cron.md).

Heartbeats are off by default. When enabled, Ductor checks the private chats
in `allowed_user_ids` every 30 minutes. By default it skips 21:00 through
07:59 in `user_timezone` and waits at least five minutes after recent
activity. Each check can use provider tokens, even if no message appears.

## Add a forum topic

Replace the example IDs with an accessible group and an existing topic.
Everyone who can read the group can read the alert. This example keeps the
private checks and adds an hourly topic check.

```json
{
  "heartbeat": {
    "enabled": true,
    "group_targets": [
      {
        "transport": "tg",
        "chat_id": -1001234567890,
        "topic_id": 42,
        "interval_minutes": 60,
        "prompt": "Report new blockers only. Otherwise reply HEARTBEAT_OK."
      }
    ]
  }
}
```

A target can override `prompt`, `ack_token`, `interval_minutes`,
`quiet_start` and `quiet_end`. An explicit interval uses a separate loop.
Targets on the shared loop also observe the global quiet hours. Restart
after adding loops. Set a target's `enabled` to `false` to pause it.

## If there is no alert

- Send an ordinary message in the target chat or topic first. The check
  needs a resumable session for the matching provider. Busy chats and
  conversations inside `cooldown_minutes` are skipped.
- Check time zones, access and the exact topic ID. When a chat validator is
  available, successful group access checks are cached for one hour.
- An empty response or the acknowledgement token (default `HEARTBEAT_OK`)
  stays silent. The acknowledgement leaves the activity timestamp unchanged.
  An alert updates the session and goes through the [message bus](bus.md).

[Bot guides](README.md) · [Conversation state](session.md) · [Heartbeat observer](../../ductor_bot/heartbeat/observer.py)
