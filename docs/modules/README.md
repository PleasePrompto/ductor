# Bot guides

Start with [installation](../installation.md) if the bot is new. Use the
[configuration reference](../config.md) for field types, defaults and examples.
Each guide below covers a specific job, its limits and where to investigate a failure.

## Run the bot

| I want to… | Guide |
| --- | --- |
| Connect a provider and get the first reply | [First run](setup_wizard.md) |
| Check status, stop or upgrade an installation | [Terminal commands](cli_commands.md) |
| Keep the bot running across logins | [Background services](service_management.md) |
| Know when an edit takes effect | [Configuration changes](config_reload.md) |
| Find a failure without sharing sensitive logs | [Logs](logging.md) |
| Understand process recovery and Docker execution | [Runtime and containers](infra.md) |

## Connect and control chats

| I want to… | Guide |
| --- | --- |
| Use the menu, forum topics or quiet groups | [Telegram](bot.md) |
| Restrict private host controls and guest access | [Telegram operators](operators.md) |
| Choose or combine Telegram, Matrix and Slack | [Messaging transports](messenger.md) |
| Use room commands and numbered choices | [Matrix](matrix.md) |
| Connect a trusted local client | [Direct API](api.md) |
| Decide which users and paths to trust | [Security boundaries](security.md) |
| Upload, find or send a file | [Files](files.md) |
| Understand buttons, formatting and status messages | [Message formatting](text.md) |

## Work with agents

| I want to… | Guide |
| --- | --- |
| Select a provider, model or timeout | [Provider CLIs](cli.md) |
| Choose an approved role for one conversation | [Claude personas](personas.md) |
| Connect a model with a local alias | [Oh My Pi](omp.md) |
| Follow a message from routing to response | [Orchestrator](orchestrator.md) |
| Isolate topics or start fresh | [Conversation state](session.md) |
| Run a named conversation in parallel | [Background sessions](background.md) |
| Delegate work, answer questions or cancel a task | [Tasks](tasks.md) |
| Separate assistants and share knowledge | [Multiple agents](multiagent.md) |
| Understand which agent starts or restarts | [Supervisor](supervisor.md) |
| Control persistent files and memory size | [Workspace](workspace.md) |
| Choose which providers share skills | [Skills](skill_system.md) |

## Automate work

| I want to… | Guide |
| --- | --- |
| Run a scheduled job and discuss its report | [Cron](cron.md) |
| Check a conversation periodically | [Heartbeat](heartbeat.md) |
| Trigger a task from an external event | [Webhooks](webhook.md) |
| Control media retention | [Cleanup](cleanup.md) |
| Trace delivery, routing or fallback behavior | [Message bus](bus.md) |

[Documentation home](../README.md) · [Architecture](../architecture.md) · [Contributor setup](../developer_quickstart.md)
