# Run a second conversation in parallel

Use `/session` for work you want to follow up on independently of the
current chat. Ask the agent to create a [delegated task](tasks.md) when
a worker should report back to a parent agent instead.

## Start and follow up

```text
/session Compare the two test reports and list regressions.
/sessions
```

The first command starts a named session using the default target. To pick
a provider, use a supported selector such as `/session @codex <prompt>`.
The second command opens the list of named sessions. Select the conversation
to continue it or end it when finished.

You can continue the foreground chat while the other request runs. Both
can read and change the same files. Avoid concurrent edits to the same
project. A separate conversation does not create a separate working tree.

## If a result is late

1. Check `/sessions` for a running, idle or ended entry.
2. Check `timeouts.background` and the provider login. The background
   observer permits up to five concurrent jobs per chat.
3. Inspect the [delivery route](bus.md) and [logs](logging.md). An interrupted
   request can leave session metadata even after its process has stopped.

The [background observer](../../ductor_bot/background/observer.py) tracks
running processes in memory. The [named registry](../../ductor_bot/session/named.py)
stores the provider, session ID, status and recent prompt information under
`named_sessions.json`. Protect this file like the rest of the workspace.

[Bot guides](README.md) · [Conversation state](session.md) · [Tasks](tasks.md)
