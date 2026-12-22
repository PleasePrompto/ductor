# Find the workspace and control memory

The main agent normally lives under `~/.ductor/`. A configured `DUCTOR_HOME`
can change that location. Check the running service's environment before
editing files. Sub-agents use `agents/<name>/` under the main home.

## What to back up

| Relative path | Contents |
| --- | --- |
| `config/config.json`, `.env`, `agents.json` | Settings and credentials. Protect these files and any copies. |
| `sessions.json`, `named_sessions.json` | Conversation metadata. Provider CLI session data can also live outside Ductor. |
| `tasks.json`, `workspace/tasks/` | Delegated task registry and work folders. Restore them together. |
| `cron_jobs.json`, `webhooks.json`, `workspace/cron_tasks/` | Automation definitions, reports and task scripts. |
| `workspace/memory_system/MAINMEMORY.md` | Agent notes that can be included in new conversations. |
| `SHAREDMEMORY.md` | Source of [notes shared between agents](multiagent.md). |
| `workspace/output_to_user/` and incoming media folders | Files subject to [automatic cleanup](cleanup.md). |

Stop the service before making a consistent backup. Include any custom tools,
[skills](skill_system.md) and external project folders you need to restore.
Review restored credentials, scripts and automation before restarting.

Startup seeds missing files and refreshes managed instructions such as
`CLAUDE.md`, `AGENTS.md` and `GEMINI.md`. It also refreshes Python scripts
in the managed cron, webhook, agent, task and media tool directories. Put
custom tools in a separate directory under `workspace/tools/`.

## Choose where commands run

Host conversations start in `workspace/` unless you set `cli_cwd` to an
existing absolute directory or a path beginning with `~/`. A matching
`project_roots` entry takes priority. Prefer an exact `<chat_id>:<topic_id>`
key. A bare topic ID applies across groups and a topic name can change.

[Operators can choose projects in Telegram](operators.md#choose-a-project-in-a-forum-topic).
Named sessions and Docker keep the workspace. Project instructions can
affect the CLI. Review them first. Ductor keeps its tools, memory and
generated paths tied to the agent workspace. Your own messages and
attachment captions retain the paths you wrote.

## If memory gets too large

On a fresh conversation, `memory_guard.warn_bytes` defaults to 65,536.
Above that size Ductor can warn the first Telegram operator or, without
operators, the first allowed user privately. The warning is limited to
once per day per agent using `memory_warning.json`.

Set `memory_guard.max_inject_bytes` to limit the UTF-8 copy sent to the
provider. The original file stays intact. A zero value disables the
corresponding limit. The injection cap defaults to zero.

Separate maintenance prompts **can edit the file**. `memory_flush` asks
the agent to preserve durable notes at a compaction boundary. The default
`memory_compaction` prompt targets roughly 40 lines once notes exceed 70,
preserving the last 14 days and excluding the shared block. Periodic
`memory_reflection` is off by default. Review important notes after a rewrite.

[Bot guides](README.md) · [Path definitions](../../ductor_bot/workspace/paths.py) · [Sessions](session.md)
