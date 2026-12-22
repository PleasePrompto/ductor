# messenger/telegram/

Telegram interface layer (`aiogram`): handlers, middleware, callback routing, streaming UX, startup lifecycle.

For the Matrix transport equivalent, see [matrix.md](matrix.md).
For shared messenger protocols and the transport registry, see
[messenger.md](messenger.md).

## Files

- `messenger/telegram/app.py`: `TelegramBot` class, handler registration, callback routing, group management commands
- `messenger/telegram/startup.py`: startup sequence (orchestrator creation, bus wiring, recovery, sentinels)
- `messenger/telegram/callbacks.py`: shared selector callback helpers (`SelectorResponse` editing)
- `messenger/telegram/middleware.py`: `AuthMiddleware`, `SequentialMiddleware`, queue controls, quick-command bypass
- `messenger/telegram/message_dispatch.py`: shared streaming/non-streaming execution paths
- `messenger/telegram/handlers.py`: command helper handlers (`/new`, `/stop`, generic command path)
- `messenger/telegram/chat_tracker.py`: persisted group chat activity (`chat_activity.json`) for `/where` and group audits
- `messenger/telegram/topic.py`: topic/session key helpers + topic-name cache
- `messenger/telegram/file_browser.py`, `messenger/telegram/sender.py`, `messenger/telegram/media.py`, `messenger/telegram/welcome.py`, `messenger/telegram/formatting.py`, `messenger/telegram/typing.py`
- `messenger/telegram/transport.py`: Telegram transport adapter for `MessageBus`

## Telegram menu

`/start` shows a welcome photo, provider status and a two-column inline menu.
If Telegram rejects the caption, the same menu opens in a text message.
`/menu` opens it directly in the current chat or topic, even during a running
turn. Use **Help** to view the grouped command reference, **Menu** to return,
and **Close** to remove the keyboard. Existing commands remain available by
typing them. The Telegram command picker omits shortcuts already in the menu
except for `/help`. **Files** opens `/files` (also available as `/showfiles`).
Private main bot chats with an explicit operator also show **Skills** for
[local skill discovery](skill_system.md) and **Claude account** when profiles
are configured. These shortcuts also appear in the operator's `/help` list.

`messenger/telegram/menu.py` handles `menu:` callbacks only for actions on the
displayed bot keyboard. Selectors open in a separate message in the same topic.
An unknown or stale menu action never becomes an agent prompt. Old `w:`
buttons on earlier welcome messages still work.

## Command ownership

Bot-level handlers:

- `/start`, `/menu`, `/help`, `/info`, `/files`, `/showfiles`, `/stop`, `/stop_all`, `/restart`, `/new`, `/reset`, `/session`, `/sessions`, `/tasks`, `/agent_commands`
- main-agent only: `/agents`, `/agent_start`, `/agent_stop`, `/agent_restart`
- hidden but supported: `/where`, `/leave` (not in Telegram command popup)

Immediate middleware-handled command path (pre-lock, no normal dispatch):

- `/interrupt` (and bare-word interrupt triggers like `esc`, `interrupt`)

Orchestrator-routed commands:

- `/status`, `/memory`, `/model`, `/cron`, `/diagnose`, `/upgrade`, `/sessions`, `/tasks`, `/reset`

## Middleware behavior

### `AuthMiddleware`

- private chats: requires `user_id in allowed_user_ids`
- groups/supergroups: requires both
  - `group_id in allowed_group_ids`
  - `user_id in allowed_user_ids`
- optional rejected-group callback feeds `ChatTracker`

`group_mention_only` is not auth. It is applied later as message-content gating.

`group_quiet` is off by default. In Telegram groups, `no_indicators` hides queue
notices, reactions, typing and partial text. The bot waits for a complete reply.
With `reply_only` it sends that reply only when the user replied to this bot.
Both modes still run authorized prompts and tools, including any side effects.
To limit which prompts run, use `group_mention_only` and the allowlists.
Commands, callbacks and private messages keep their existing behavior.

In either quiet mode, the agent can return exactly `<<SILENT_ACK>>` to skip
delivery. Surrounding whitespace is ignored. Add this instruction to your
agent rules if desired. Set `group_media_error_notify` to `false` to log file
download errors without posting them in groups. In `reply_only` mode messages
that are not replies to this bot never generate download error notices.

Media messages in groups also respect `group_mention_only`:

- when `group_mention_only=false`: media is always processed in authorized groups (no mention required)
- when `group_mention_only=true`: media requires a mention or reply addressing the bot (same gate as text messages)

This is checked in `_resolve_text()` via `is_media_addressed(message, bot_id, bot_username)`.

### `SequentialMiddleware`

Flow order:

1. interrupt/abort checks before lock (`/interrupt`, `/stop_all`, `/stop`, abort phrases)
2. quick-command bypass
3. dedupe by `chat_id:message_id`
4. queue indicator when lock is busy (`mq:<entry_id>` cancel callback)
5. lock by `SessionKey.lock_key` (topic-aware)

Quick commands:

- `/menu`, `/help`, `/status`, `/memory`, `/cron`, `/diagnose`, `/model`, `/showfiles`, `/sessions`, `/tasks`, `/where`, `/leave`

Queue APIs:

- `is_busy(chat_id)`
- `has_pending(chat_id)`
- `cancel_entry(chat_id, entry_id)`
- `drain_pending(chat_id)`

## Topic support

`get_session_key(message)` returns:

- `SessionKey(chat_id, topic_id=message_thread_id)` for forum topic messages
- `SessionKey(chat_id, topic_id=None)` otherwise

Implications:

- forum topics are fully isolated sessions
- locks are topic-aware
- `/new` and `/model` operate per topic when called inside a topic
- `/new @topicname` resets a specific topic session by cached name lookup

`TopicNameCache` is seeded from persisted sessions at startup and updated from forum topic create/edit events.

## Group management (`/where`, `/leave`, audits)

`ChatTracker` stores activity in `~/.ductor/chat_activity.json`.

- join/reject/leave events are persisted for both groups and channels
- `/where` shows active/rejected/left tracked chats, including channels
- `/leave <group_id>` lets an authorized user force leave
- startup and periodic (24h) audits auto-leave groups no longer in `allowed_group_ids` and channels no longer in `allowed_channel_ids`
- auth hot-reload (`allowed_group_ids`) triggers immediate audit task
- `allowed_channel_ids` is supported by the bot runtime and audit path, but config hot-reload does not currently emit that field, so channel allowlist changes still need restart in practice

## Reply context (`build_reply_prompt`, `prepend_reply_to_media`)

When a user uses Telegram's native reply gesture, `_resolve_text()` prepends the
cited message to the prompt. Both helpers share `_cited_reply_text()`, which
prefers the user-selected quote fragment (Bot API 7.0+, `message.quote`) over the
full replied-to body (`reply_to_message.text` or `.caption`).

Text replies (`build_reply_prompt`) wrap both parts with explicit labels:

```text
The user is replying to this quoted message:
> <quoted text>

The user's message:
<user input>
```

Media replies (`prepend_reply_to_media`) — where the reply is a voice / photo /
video / ... attachment instead of text — prepend the quote plus an attachment-type
note ahead of the `[INCOMING FILE]` block, so the agent knows the voicemail/image
is the reply to the quote (and can transcribe it with that context):

```text
The user is replying to this quoted message:
> <quoted text>

Their reply is a voice message (the attached file below).

[INCOMING FILE]
...
```

Both return the body unchanged when the message is not a reply or the cited
message has no text (forum-topic service messages).

## Message dispatch (`message_dispatch.py`)

### Non-streaming

`run_non_streaming_message()`:

- typing context
- `orchestrator.handle_message()`
- `send_rich()`

### Streaming

`run_streaming_message()`:

- stream editor + `StreamCoalescer`
- optional `ReactionTracker` on the original Telegram message when `scene.status_reaction=true`
- forward text/tool/system callbacks
- finalize editor
- fallback rules:
  - stream fallback or empty stream -> `send_rich(full_text)`
  - otherwise send only extracted files from final text

Reaction behavior:

- `ReactionTracker` maps thinking/system/tool stages to Telegram-safe emoji and dedups consecutive identical states
- reactions are best-effort and are always cleared at the end of the turn
- when `scene.status_reaction=false` and `scene.seen_reaction=true`, the app falls back to the older one-shot seen reaction instead

## Callback routing

Special callback namespaces:

- `mq:*` queue cancel
- `upg:*` upgrade flow
- `ms:*` model selector
- `crn:*` cron selector
- `nsc:*` session selector
- `tsc:*` task selector
- `ns:*` named-session follow-up callbacks
- `sf:*` / `sf!` file browser

Selector callbacks use shared helpers in `messenger/telegram/callbacks.py` and selector response types from `orchestrator/selectors/models.py`.

## Observer and task integration

The bot no longer owns fragmented `deliver_*` handlers.

Current model:

- startup wires observer outputs to `MessageBus` via `orch.wire_observers_to_bus(...)`
- async inter-agent and task callbacks convert results through `bus/adapters.py`
- `MessageBus` handles lock/injection/delivery using shared `LockPool`

Webhook wake path:

- acquires lock for target chat
- runs orchestrator message flow
- submits final wake result envelope for delivery

Current limitation:

- Telegram startup wires the webhook wake handler
- Matrix startup currently does not, so webhook `wake` is effectively Telegram-only right now

## Startup lifecycle (`messenger/telegram/startup.py`)

Startup performs, in order:

1. orchestrator creation
2. topic cache seeding and resolver wiring
3. restart/upgrade sentinel handling
4. observer-to-bus wiring
5. startup-kind detection and startup notification policy
6. recovery planner actions
7. command sync + restart marker watcher
8. group audit startup + periodic audit loop

Notification routing during startup is transport-owned:

- startup/restart notices use `notifications.startup_targets` when configured, otherwise they broadcast to allowed users
- upgrade-available notices use `notifications.upgrade_targets` when configured, otherwise they broadcast normally

## Long polling and network recovery

`messenger/telegram/polling.py` isolates long-running `getUpdates` requests from
outbound messages and uploads. After five consecutive network failures, ductor
closes the polling HTTP session and clears cached DNS entries for outbound
requests. The next aiogram retry opens a new connection. Existing uploads,
the polling offset and conversation state survive the refresh. A successful
poll or an API error response resets the failure count. Authentication errors
and competing pollers still need operator attention.

## Local Telegram integration tests

From the repository root, run `uv sync --locked --extra dev` and then
`uv run --no-sync pytest -q tests/integration/test_telegram_e2e.py`. The normal
pytest suite includes these tests.

An aiohttp server on loopback accepts real aiogram requests, including the
welcome photo upload. The polling scenario disconnects five requests, checks
the update offset, and rate-limits a streaming edit. Other tests feed JSON
updates through the same dispatcher to verify authorization, button callbacks,
topic isolation, duplicate suppression, session recovery on timeout, and
`/stop` during an active turn. Each test uses a temporary home, a synthetic
bot token, and scripted provider subprocesses. No Telegram credentials,
provider account or running ductor instance is needed. The simulation tests
the protocol and bot behavior. Client rendering still needs a visual check.

## File safety

Outbound file sends enforce `file_access` via `files.allowed_roots.resolve_allowed_roots(...)`.
`messenger/telegram/sender.py` uses shared MIME/tag helpers from `files/`.
