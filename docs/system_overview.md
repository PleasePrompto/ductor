# Your first conversation

After [setup](installation.md), open a **private** chat with your Telegram bot.
Send `/start`. The welcome image and menu confirm that Telegram can reach ductor.
Send `/status` to check which model and account will answer.

## Ask for a small, verifiable result

> Which project can you see? Read its README if it has one. Summarize the first setup step without changing files.

Check the result against the file on the machine. A reply tests both the bot
and its connection to the coding CLI. If there is no project yet, the agent
normally starts in `~/.ductor/workspace`. Set [`cli_cwd`](config.md#cli_cwd)
to work in a specific project on the host.

Now ask “Which command should I run first?” The bot resumes that conversation.
Use `/menu` to reopen the controls, `/interrupt` to interrupt one request or
`/stop` to discard the queue as well. Stopping work cannot undo a command
that has already changed files.

## Keep conversations separate

| When you want… | Use |
| --- | --- |
| An independent history for each project | One [Telegram forum topic](modules/bot.md) per project |
| A different provider or reasoning setting | `/model` or `/effort` |
| A fresh conversation with the current provider | `/reset` |
| A fresh conversation with the default provider | `/new` |
| Parallel work you can return to | [Named sessions](modules/background.md) |
| A worker that can ask questions and report back | [Delegated tasks](modules/tasks.md) |

A new conversation still has access to the agent's files and persistent memory.
Two topics can edit the same checkout. Use separate directories or worktrees
for concurrent edits. A project folder alone does not restrict host access.

## Know where your data goes

The bot runs locally. Your messenger carries the messages and the configured
provider receives the request and supplied context. The CLI may retain its own
transcripts, credentials or logs. Review the provider settings before sending
private data.

| Under `~/.ductor/` | Contents |
| --- | --- |
| `config/config.json` and `.env` | Configuration and secrets |
| `sessions.json`, `named_sessions.json` and `tasks.json` | Conversation references and background work |
| `workspace/memory_system/MAINMEMORY.md` | Persistent notes for this agent |
| `SHAREDMEMORY.md` | Knowledge shared with sub-agents |
| `workspace/` | Tools, incoming media, tasks, projects and output |
| `agents/<name>/` | A sub-agent's home |
| `logs/` | Local diagnostics |

Keep the entire bot home private, including backups. See the [workspace
guide](modules/workspace.md) for what gets refreshed on upgrade and
[operator controls](modules/operators.md) before sharing the bot.

[All commands](commands.md) · [Documentation home](README.md)
