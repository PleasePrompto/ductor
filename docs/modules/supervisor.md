# Recover an agent after a failure

Check `ductor agents list` or `/agents` on the main bot to see which
assistant is affected. For a service that never gets that far, use
`ductor service status` and [inspect the logs](logging.md).

## What starts first

[AgentSupervisor](../../ductor_bot/multiagent/supervisor.py) runs even on
single-agent installations. It starts the communication bus, internal
bridge and optional task hub, then the main bot. It waits for the main
workspace and container setup before launching the other assistants.
The readiness timeout starts at 120 seconds and grows for Docker extras.
Shared knowledge sync and the agent registry watcher start afterwards.

## When to intervene

| Symptom | Recovery |
| --- | --- |
| Main agent loses connectivity or reports a temporary Telegram server failure | The supervisor retries indefinitely. The wait starts at five seconds and doubles up to one minute. Check the network and provider availability. |
| Telegram rejects the token or reports another poller | These errors can terminate the main process. Correct the token or stop the duplicate instance before restarting. |
| One assistant repeatedly crashes | The supervisor retries after 5, 10, 20, 40 and 80 seconds. After that it marks the assistant `crashed`. Fix its configuration, then use `/agent_restart <name>`. |
| A process returns exit code 42 | A sub-agent rebuilds in place. The main agent requests a full runtime restart. |
| A configured container is unavailable | Container-backed execution stops. Repair [Docker](infra.md) before retrying. Host-side automation has separate execution paths. |

## After changing the registry

Ductor checks `agents.json` every five seconds. New agents start and removed
ones stop. A changed transport, Telegram token, Matrix homeserver or Matrix
user ID triggers a rebuild. Restart a running sub-agent explicitly after
other edits, especially changes to who can use it.

## Stop work or shut down

Use `/stop_all` on the main bot to interrupt active provider calls, background
work, asynchronous messages between agents and delegated tasks. The agents
remain online. Review partial writes and external side effects before retrying.

Use `ductor stop` on the host to shut down the installation. During orderly
shutdown the supervisor stops its watchers and outstanding asynchronous
work, then the sub-agents, main bot, task hub and internal API.

[Bot guides](README.md) · [Multiple agents](multiagent.md) · [Service management](service_management.md)
