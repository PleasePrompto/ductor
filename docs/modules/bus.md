# Trace a background delivery

The [message bus](../../ductor_bot/bus/bus.py) routes reports and background
results to messaging transports. A successful worker exit does not guarantee
that the intended chat received its result.

## Check the route

1. Find the origin and result status in the [logs](logging.md).
2. Inspect the destination transport, chat and topic. An
   [envelope](../../ductor_bot/bus/envelope.py) also carries the delivery
   mode, optional injection prompt and delivery acknowledgement.
3. Check whether the origin requires the parent agent to process the prompt
   before delivery. A model call can therefore occur after a worker exits.
4. Inspect the transport acknowledgement. Cron can retain a failed report
   for [delivery retry](cron.md#delivery-retry).

| Origin | Normal behavior |
| --- | --- |
| Targeted cron or heartbeat | Deliver to the configured destination. |
| Legacy cron without a chat ID | Broadcast to registered transports. |
| Webhook `cron_task` | Broadcast unless `session_target` directs it to one Telegram chat or topic. |
| Named background session | Send the result back to its chat and update named session metadata. |
| Task question or eligible result | Inject context into the parent session, then send its response. |
| Asynchronous inter-agent result | Route according to the sender, recipient and reply options. |

## Check fallback and locking

A missing target transport can cause a general unicast result to be
broadcast through another adapter. Telegram cron delivery can also fall
back to the main recipient after an API error. A targeted webhook refuses
cross-transport fallback. Avoid sensitive data in broadcast jobs.

The [adapters](../../ductor_bot/bus/adapters.py) select lock and delivery
policies. Telegram's queue and the bus share a lock pool, keyed by chat
and optional topic. A delivery that needs no provider turn can bypass that
lock. The direct API has a separate lock pool. Avoid concurrent writes
through clients sharing the same session.

[Bot guides](README.md) · [Messaging transports](messenger.md) · [Orchestrator](orchestrator.md)
