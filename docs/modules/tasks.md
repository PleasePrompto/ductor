# Delegate and recover background tasks

Ask the main agent to delegate a self-contained assignment. Include the
desired result, permitted files and when it should ask for clarification.
Use `/tasks` in the originating chat to inspect progress, answer a question
through the parent or cancel unwanted work.

## Read the task state

| State | What to do |
| --- | --- |
| `running` | Let the worker finish or cancel it from the task selector. |
| `waiting` | The worker asked the parent a question. Resume with an answer or cancel it, even after a bot restart. |
| `done` | Review the result and save any output you need to keep. |
| `failed` | Check the failure stage, timeout and available partial work before retrying. |
| `cancelled` | Work has stopped. Inspect the workspace for changes already made. |

A failed task can provide its parent with a bounded diagnostic, partial
response and relevant notes from `TASKMEMORY.md`. Diagnostic filtering
removes common credentials and paths. Keep secrets out of prompts and
notes. The raw diagnostic is not posted as a fallback chat reply.

## Configure progress and retention

| Setting below `tasks` | Default | Effect |
| --- | --- | --- |
| `enabled` | `true` | Enables the shared task hub. |
| `max_parallel` | 5 | Regular concurrent tasks per chat. Interactive priority can bypass this limit. |
| `timeout_seconds` | 3,600 | Worker execution limit. |
| `progress_updates` | `false` | One temporary Telegram status per eligible private chat and topic. |
| `progress_interval_seconds` | 30 | Refresh interval and minimum task age. Valid range is 10 to 3,600 seconds. |
| `finished_retention_hours` | 168 | Age limit for finished entries. |
| `finished_keep_last` | 100 | Count limit for finished entries. |

Progress is available in Telegram-only installations. It shows a count and
the age of the oldest running task. Worker names, prompts and tool output
stay out of the timer. The ordinary result route remains active.

The age and count limits work independently. Set a limit to zero to disable
that limit. Cleanup and manual deletion remove task folders along with
finished entries. Save durable output outside `workspace/tasks/`.

## After a restart

The [registry](../../ductor_bot/tasks/registry.py) loads `tasks.json`.
Previously running tasks become failed. A waiting task remains available
for a reply or cancellation. Maintenance can delete orphaned folders, so
restore the registry and its associated directories together.

The [task tools](../../ductor_bot/_home_defaults/workspace/tools/task_tools/)
use authenticated internal endpoints for creation, listing, questions,
resumption, cancellation and deletion. The parent agent and chat determine
the delivery route. A first worker question can establish a resumable
session in the destination topic.

[Bot guides](README.md) · [Named sessions](background.md) · [Multiple agents](multiagent.md)
