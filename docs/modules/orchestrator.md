# Trace a message through the orchestrator

When a message reaches the wrong provider, loses context or produces no
reply, follow the request through the layers below. Start with one chat,
topic, timestamp and agent name.

## From input to response

1. The [messenger](messenger.md) authenticates the sender and resolves a
   destination. Telegram serializes normal work by chat and topic. Certain
   commands can bypass the queue.
2. [Orchestrator](../../ductor_bot/orchestrator/core.py) handles registered
   commands, selectors and directives. A status request can complete without
   starting any provider process.
3. [Conversation state](session.md) selects the provider session. A saved
   selection can differ from the configuration default.
4. [Normal flows](../../ductor_bot/orchestrator/flows.py) prepare the prompt.
   A fresh session can receive persistent memory and the agent roster.
   Configured prompt files and message hooks provide additional context.
   Eligible automation reports appear once as quoted data in the user turn.
5. [CLIService](cli.md) executes the request and normalizes provider output.
   Streaming sends intermediate events through transport-specific callbacks.
6. The orchestrator records the returned session ID and usage. The transport
   formats the result, processes permitted attachments and updates the UI.

## Where the paths differ

| Request | Important difference |
| --- | --- |
| Heartbeat | Requires an existing resumable session and observes quiet hours and cooldown. |
| Delegated result or question | May ask the parent agent to process context before delivery. |
| Scheduled job | Runs separately in its task folder. Its output can become opt-in context for the next user message. |
| Named session | Uses a separate registry and the background observer. |
| WebSocket client | Uses a distinct ingress path and can share Telegram session IDs. |

Startup and shutdown belong to [lifecycle management](../../ductor_bot/orchestrator/lifecycle.py).
The [observer manager](../../ductor_bot/orchestrator/observers.py) connects
scheduled work, background sessions, heartbeats and webhooks to the
[message bus](bus.md). If a scheduled result is missing, verify execution
and delivery separately.

[Bot guides](README.md) · [Workspace](workspace.md) · [Logs](logging.md)
