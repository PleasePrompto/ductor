# Connect a trusted client to the bot API

The direct API is optional and disabled by default. It shares Ductor's
orchestrator and host privileges. Use a private, authenticated network or
a TLS endpoint. Keep this API disabled in [Telegram operator mode](operators.md).

## Enable local access

Install the API integration with `ductor install api`. Configure the listener
before starting it. For a local-only deployment, use the following settings.

```json
{
  "api": {"enabled": true, "host": "127.0.0.1", "port": 8741},
  "file_access": "workspace"
}
```

Restart the bot. If `api.token` is empty, the bot generates and persists a
token. Deliver it to the client through a private channel. The default bind
address is `0.0.0.0`. Setting `allow_public` suppresses a warning and provides
no network access control. Use `ductor api disable` and restart to remove
access.

## WebSocket protocol

The client sends a JSON `auth` frame to `/ws` with `token` and `e2e_pk`
(the base64 public key). Optional positive integer `chat_id` and `channel_id`
select the conversation. The `auth_ok` frame returns the server public key,
selected identifiers and provider metadata.

**Both handshake frames precede application-layer encryption.** Protect
the connection from the first byte. Subsequent JSON messages use the
[existing NaCl Box implementation](../../ductor_bot/api/crypto.py).
The transmitted string is base64 of the nonce followed by authenticated
ciphertext. Create a fresh key pair on each connection.

| Request | Expected response |
| --- | --- |
| `{"type":"message","text":"Hello"}` | Optional `text_delta`, `tool_activity` and `system_status` events followed by `result`. |
| `{"type":"abort"}` or a message with the exact text `/stop` | `abort_ok` with a kill count. Aborting affects the whole chat, including other channels. |

The server handles one frame at a time on each connection. An abort queued
on the same socket can wait for an in-progress request to finish.

## Choose chat IDs carefully

The [server](../../ductor_bot/api/server.py) uses the default Telegram
session namespace for compatibility. A client using the same chat and channel
IDs as a Telegram chat and topic can **resume that conversation**. Without
`channel_id` the session is chat-wide. The default chat is `api.chat_id`,
then the first allowed Telegram user, then `1`. Assign separate IDs when
separate conversation histories are needed. The API token grants access
across these IDs.

## HTTP endpoints

| Request | Behavior |
| --- | --- |
| `GET /health` | Unauthenticated service health check. |
| `GET /files?path=…` | Bearer token and path check according to [file access](files.md). |
| `POST /upload` | Bearer token and multipart `file` field first, then optional `caption`. Maximum file size is 50 MiB. |

Uploads go under `workspace/api_files/YYYY-MM-DD/`. The response includes
`path`, `name`, `mime`, `size` and a prepared `prompt`. HTTP file traffic
does not use WebSocket frame encryption. Protect those requests separately.

[Bot guides](README.md) · [Security boundaries](security.md) · [Conversation state](session.md)
