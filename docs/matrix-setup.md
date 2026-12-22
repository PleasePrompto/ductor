# Connect Matrix

Use a dedicated Matrix bot account. Restrict rooms and senders before sending a real task.
Anyone allowed to send tasks can exercise the bot account's host permissions.
Keep tokens private. [Telegram operator mode](modules/operators.md) excludes other transports.

## 1. Install Matrix support

On an existing installation, run `ductor install matrix`. For a new environment,
use `pipx install "ductor[matrix]"` or `uv tool install "ductor[matrix]"`.
Source checkouts include the integration with `uv sync --locked --extra dev`.

## 2. Create a Matrix account for your bot

Create a dedicated account on any Matrix homeserver. You need:

| What | Example |
|---|---|
| Homeserver URL | `https://matrix-client.matrix.org` |
| User ID | `@my_ductor_bot:matrix.org` |
| Password | (the account password) |

You can use any homeserver — matrix.org, your own Synapse/Conduit, etc.

## 3. Configure

### Option A: Interactive setup (fresh install)

```bash
ductor
```

The onboarding wizard asks which transport to use. Select **Matrix** and follow the prompts for homeserver, user ID, password, and allowed users.

### Option B: Add Matrix to existing Telegram setup

Edit `~/.ductor/config/config.json`:

```json
{
  "transports": ["telegram", "matrix"],

  "telegram_token": "YOUR_TELEGRAM_TOKEN",
  "allowed_user_ids": [123456789],

  "matrix": {
    "homeserver": "https://matrix-client.matrix.org",
    "user_id": "@my_ductor_bot:matrix.org",
    "password": "YOUR_MATRIX_PASSWORD",
    "allowed_rooms": [],
    "allowed_users": ["@you:matrix.org"],
    "store_path": "matrix_store"
  }
}
```

### Option C: Matrix only

```json
{
  "transport": "matrix",

  "matrix": {
    "homeserver": "https://matrix-client.matrix.org",
    "user_id": "@my_ductor_bot:matrix.org",
    "password": "YOUR_MATRIX_PASSWORD",
    "allowed_rooms": [],
    "allowed_users": ["@you:matrix.org"]
  }
}
```

## 4. Start

```bash
ductor
```

On first start, ductor logs in with the password and saves credentials to `~/.ductor/matrix_store/credentials.json`. After that, the password is no longer needed — token-based auth is used automatically.

## Configuration reference

| Field | Required | Description |
|---|---|---|
| `homeserver` | yes | Full URL including `https://` |
| `user_id` | yes | `@botname:homeserver.domain` |
| `password` | first run | Used for initial login, then token takes over |
| `access_token` | auto | Saved after first login, or set manually together with `device_id` |
| `device_id` | auto | Saved after first login, or set manually together with `access_token` |
| `allowed_rooms` | no | Room IDs/aliases to operate in. Empty = all rooms |
| `allowed_users` | no | Matrix user IDs allowed to interact. Empty = all users |
| `store_path` | no | Relative to ductor_home. Default: `matrix_store` |

## Authorization

**In a multi-user room, mention-only mode bypasses the individual sender
allowlist.** Any member of an allowed room can trigger a request with a mention
or reply in that mode. Direct messages still check the sender. Review the
[Matrix access guide](modules/matrix.md) before inviting other people.

| Setting | Effect |
|---|---|
| `allowed_rooms: []` | Bot operates in all rooms it's invited to |
| `allowed_rooms: ["!abc:server"]` | Bot only operates in listed rooms |
| `allowed_users: ["@you:server"]` | Only listed users can talk to the bot |
| `group_mention_only: true` | In multi-user rooms, bot requires @mention or reply |

When invited to an unauthorized room, the bot auto-rejects and leaves.

## Differences from Telegram

| Feature | Telegram | Matrix |
|---|---|---|
| Streaming | Live message edits | Segment-based (separate messages) |
| Buttons | Inline keyboards | Emoji reactions (1-10) + text input |
| Command prefix | `/command` | `/command` or `!command` |
| Topics | Forum topics (one group) | Separate rooms |
| Media files | Stored in `telegram_files/` | Stored in `matrix_files/` |
| Sub-agent setup | `ductor agents add` (interactive) | Manual via `agents.json` |

## Running both transports

With `"transports": ["telegram", "matrix"]`, both run in parallel sharing the same orchestrator, sessions, workspace, and CLI processes. A message sent via Telegram and one via Matrix both reach the same agent.

Session keys are transport-prefixed in persistence (`tg:<chat_id>` vs `mx:<room-int>`), so conversations do not collide across transports. Matrix room IDs are mapped to deterministic ints before persistence.

## Troubleshooting

**Bot not joining rooms:**
- Check `allowed_rooms` — if set, only listed rooms are joined
- Invite the bot from within the room

**"matrix-nio is required" error:**
- Run `ductor install matrix` to install the dependency

**Login fails:**
- Verify homeserver URL (must include `https://`)
- Check user ID format: `@name:server.domain`
- Some homeservers require the client API URL (e.g. `https://matrix-client.matrix.org` instead of `https://matrix.org`)

**Token expired / bot stops responding:**
- Delete `~/.ductor/matrix_store/credentials.json` and restart — ductor will re-login with password

[Configuration](config.md) · [Documentation home](README.md)
