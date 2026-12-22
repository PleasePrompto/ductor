# Find a failed request

Start with `ductor status` or `ductor service status`. For a service, follow
`ductor service logs`. The main rotating runtime log is
`~/.ductor/logs/agent.log`. All agents can write to the same file.

## Follow one operation

A line can include a context such as `[main:msg:42:abc12345]`. It identifies
the agent, operation, chat and first eight characters of the session identifier.
Fields without a value are omitted. Use the time and agent together when
several conversations run concurrently.

| Context | Look here first |
| --- | --- |
| `msg`, `cb` | Incoming message or button. Check chat authorization, topic and the active provider. |
| `task`, `ia-async` | [Delegated task](tasks.md) or response from [another agent](multiagent.md). Check who owns the task. |
| `cron`, `hb`, `wh` | Scheduled job, heartbeat or webhook. Distinguish an execution failure from a delivery failure. |
| `api` | [Direct client](api.md). Check authentication, then the selected chat and channel. |

## Collect a useful report

Record the bot version, transport, provider, approximate time, error category
and a minimal reproduction with dummy data. Redact personal IDs, file paths,
prompts, task output and credentials. Do not attach complete logs or settings.
The diagnostic filters cover common formats and cannot recognize every secret.

The default level is `INFO`. Use `ductor --verbose` for a short foreground
reproduction with the service stopped. Debug records can contain message
content. Changing `log_level` in the configuration requires a restart.

[Logging setup](../../ductor_bot/logging_config.py) sends file writes through
a queue, rotating the file at 5 MiB and keeping three backups.
[Log context](../../ductor_bot/log_context.py) follows asynchronous tasks.

[Bot guides](README.md) · [Runtime recovery](infra.md) · [Security](security.md)
