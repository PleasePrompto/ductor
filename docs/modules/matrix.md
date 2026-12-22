# Use Ductor in a Matrix room

Follow [Matrix setup](../matrix-setup.md) to connect the bot account. Use
a small test room first. Start with `!help` and `!status`, then send a short
message. A visible reply confirms both room access and a working provider.

## Restrict room membership

Set `matrix.allowed_rooms` to the exact room IDs and `matrix.allowed_users`
to permitted Matrix user IDs. Leaving either list empty allows all entries
at that level. The bot can accept invites to permitted rooms.

**Check mention-only mode before inviting others.** In a group room,
`group_mention_only` uses the room allowlist and a mention or reply to
the bot. It bypasses the individual sender allowlist there. Direct messages
still use the sender check.

## Work in a room

- Use `!model`, `!memory`, `!sessions` or `!tasks`. Many shared commands also
  accept a slash. Private Telegram operator controls are unavailable.
- When a selector appears, react with the corresponding number or reply with
  the number. The most recent selector replaces the previous one in that room.
- Streaming sends segments at tool or system boundaries. A typing indicator
  can continue while another segment is being prepared.
- Media lands in `workspace/matrix_files/YYYY-MM-DD/` and follows the
  incoming [media retention](cleanup.md) policy.

## Recover a connection

The [credential loader](../../ductor_bot/messenger/matrix/credentials.py)
first tries stored credentials, then the configured access token and device
ID, then password login. The store defaults to `matrix_store/` under the
agent's home. Keep the store private and available to the service account.
Verify the homeserver, full user ID and room permissions before replacing
any credentials.

Broadcasts use configured rooms or the last active room when the list is
empty. Explicit room destinations help prevent surprises.

[Bot guides](README.md) · [Multiple transports](messenger.md) · [Conversation state](session.md)
