# Run several agents

Use a separate agent when you need another bot identity, default model or
set of scheduled jobs. For parallel work in one chat, a [named session](background.md)
or [delegated task](tasks.md) usually needs less setup.

## Add an assistant

1. Run `ductor agents add coder` on the host. The wizard asks for a Telegram
   token and permitted users and groups. Give each bot its own token. Use
   `agents.json` for a Matrix sub-agent with a separate Matrix account.
2. Review `agents.json` in the main Ductor home. List each agent's allowed
   users explicitly. Each assistant uses its own single `transport` (default
   Telegram). The main bot's `transports` list, messaging credentials and
   chat allowlists stay with the main bot. Most other settings inherit from
   the main agent. Set `provider` and `model` to override those defaults.
   Specify `cli_cwd` and direct API settings separately for each assistant.
3. Check `ductor agents list` or `/agents` on the main bot. Send a test
   request to each account. Use `/agent_stop coder`, `/agent_start coder`
   or `/agent_restart coder` to manage it without stopping the main bot.

Use one portable directory name per assistant. Dots within a name,
hyphens, underscores and Unicode letters are supported. Avoid path
separators, trailing dots, control characters and reserved device names.
Keep `agents/`, each agent home and its `workspace/` and `config/`
directories free of links. If a previously configured name or link is
rejected, stop the bot, back up the data and move it to a regular directory
before correcting the entry in `agents.json`.

In [operator mode](operators.md), sub-agents must use Telegram and a nonempty
subset of the main operator IDs. Keep managed groups off their allowlists.
File management, Git grants, the topic picker, managed guest topics and
Claude account switching stay with the main bot.

## Know what is shared

Each assistant has a home in `agents/<name>/`, a workspace, conversations
and automation files. All run in one process under the same host account.
They share a log, the optional task hub and a communication bus. A separate
workspace cannot protect secrets from another agent running commands as
the same user.

Put common notes in `SHAREDMEMORY.md` in the main home. The
[knowledge synchronizer](../../ductor_bot/multiagent/shared_knowledge.py)
mirrors the shared section into each agent's `MAINMEMORY.md`. Edit the
source to change it for everyone. Keep credentials out of shared notes.

## Send work between agents

The agent tools can wait for a reply or return a task ID for asynchronous
work. The recipient uses a conversation scoped to the sender and available
source context. Use `new_session` to start fresh. Provide `chat_id` and
`topic_id` to route a response back to its topic. `reply_to` selects the
receiving agent and `silent` suppresses the recipient's start notification.

The [internal HTTP bridge](../../ductor_bot/multiagent/internal_api.py)
serves `/interagent/` and `/tasks/` routes on `interagent_port` (default
8799). Every route, including health, requires the per-start bearer token.
Protect `config/internal.token`. The listener binds to loopback on a normal
host and **all interfaces** in Docker mode. Restrict network access to the
bot and its containers.

Before `ductor agents remove coder`, save any files and results you need.

[Bot guides](README.md) · [Restart behavior](supervisor.md) · [Workspace](workspace.md)
