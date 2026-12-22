# Automate work

Start with one task and a private destination. Ask the agent to explain
what will run, where it will run and who will receive the result. Inspect
the stored configuration before trusting unattended execution.

## Choose a workflow

| Need | Start here | State |
| --- | --- | --- |
| Work on something else while the bot investigates | `/session Compare the parser tests and summarize gaps` | A [named conversation](modules/background.md) you can resume |
| Give the main agent a separate assignment to delegate | Ask it to delegate, then send `/tasks` | A [task](modules/tasks.md) that may wait for a parent reply |
| Send a report on a schedule | Ask for a [cron job](modules/cron.md), then send `/cron` | A separate run from the task directory |
| Revisit an active conversation periodically | Enable [heartbeat](modules/heartbeat.md) | The existing provider session |
| React to an external system | Configure a [webhook](modules/webhook.md) | A new task or targeted session |

## Schedule one report

> Every weekday at 09:00 Europe/Berlin, summarize new test failures in this
> project. Deliver the report only to this topic. Include it as context for
> my next message. Show me the schedule and destination before enabling it.

1. Check the corresponding entry in `cron_jobs.json`. Look for
   `0 9 * * 1-5`, the time zone, task folder and exact transport, chat
   and topic. An empty chat destination can broadcast the result.
2. Review the agent instructions and any scripts in `workspace/cron_tasks/`.
   Scheduled jobs, webhook tasks and preflight scripts can run on the host
   even when container execution is enabled for interactive chats.
3. Set `inject_into_session` on this job. After a successful report,
   ask “Which failure should I fix first?” in the same topic.
   The latest eligible report is quoted as untrusted context once.
   It expires after 24 hours, a reset or a restart.
4. Check `/cron` after the first scheduled run. Pause the job there if
   the result, cost or recipient is unexpected.

For webhooks, bind a `cron_task` to an allowlisted Telegram destination
such as `"session_target": "tg:-1001234567890:42"`. The sender cannot
override this configured target. Leave external listeners disabled in
[operator mode](modules/operators.md).

## Handle longer work

Set `tasks.progress_updates` to `true` for temporary Telegram status updates.
Use `/tasks` to inspect a worker that needs an answer. You can cancel a
waiting task after a restart. When a worker fails, the parent can use a
filtered diagnostic and available partial work. Check changed files before
retrying a task with side effects.

The bundled agent and task tools authenticate to the [internal API](../SECURITY.md).
Custom scripts must read the active token at run time. Do not copy it into
a task description or webhook payload.

## Keep automation predictable

- Use the same `dependency` for jobs that touch the same resources.
- Set an explicit provider, model and timeout for expensive work.
- Review [message routing](modules/bus.md) and [delivery retries](modules/cron.md)
  before relying on alerts.
- Keep generated reports free of secrets. Review [media cleanup](modules/cleanup.md)
  separately from task retention and [memory](modules/workspace.md).

[Configuration reference](config.md) · [Documentation home](README.md)
