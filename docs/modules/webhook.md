# Trigger a task from an external event

Webhooks are off by default. An authenticated sender can trigger a model call
with the bot's permissions. Use them only with trusted senders. Keep them
disabled in [Telegram operator mode](operators.md).

## Choose where the event goes

| Mode | What happens |
| --- | --- |
| `wake` | Sends the event to **each** allowed private Telegram user through the live conversation. It uses that session's current provider and model. A Matrix-only installation has no wake handler. |
| `cron_task` | Runs one task in `workspace/cron_tasks/<task_folder>/`. The task can run on the host. Results broadcast by default. Set an explicit `session_target` for one Telegram destination. |

Only `cron_task` accepts execution overrides such as `provider`, `model`,
`reasoning_effort` and `cli_parameters`. It shares dependency locks with
[cron jobs](cron.md) and uses the hook's own quiet hours.

## Connect a sender

1. Set `webhooks.enabled` and restart. Keep the default listener on
   `127.0.0.1:8742`. Use a protected, authenticated TLS gateway for remote
   senders. `GET /health` checks the listener.
2. Review the entries under `hooks` in `webhooks.json` in the agent home.
   The watcher reloads edits every five seconds. Use a separate bearer
   token per sender or the sender's matching HMAC configuration. A bearer
   hook with no token accepts the global `webhooks.token`. Ductor generates
   and saves that token on startup if empty. Protect both files.
3. Send a JSON object with `Content-Type: application/json` and the configured
   authentication to `POST /hooks/{hook_id}`. Default limits are 262,144
   bytes per request and 30 requests per minute. HTTP 202 acknowledges
   acceptance. Check the hook's trigger and error fields for the outcome.

In `prompt_template`, `{{field}}` inserts a top-level payload value. A missing
key appears as `{{?field}}`. Treat the values as untrusted text. Keep credentials,
shell commands and delivery decisions out of the payload.

## Discussing a webhook report in one Telegram topic

Set `"session_target": "tg:-1001234567890:42"` on the `cron_task` hook to
deliver there. Use `tg:123456` for a private chat. The group or user ID must
be allowlisted. Invalid and unauthorized targets block execution. A missing
Telegram transport prevents targeted delivery. The incoming payload cannot
override this choice.

The next normal message there receives the same one-shot context as a
[targeted cron report](cron.md#discussing-delivered-reports). Empty or omitted
`session_target` keeps broadcast behavior and skips this context.

[Bot guides](README.md) · [Security boundaries](security.md) · [Webhook observer](../../ductor_bot/webhook/observer.py)
