# Claude personas in Telegram

Configure [Telegram operator mode](operators.md) on the main bot first.
Add trusted Claude Code role definitions to `config/config.json` and restart.
Leave `personas` empty and `persona_prompt` off to disable this feature.

```json
{
  "personas": {
    "reviewer": "Review changes for security and regressions. Report the most important findings first.",
    "writer": "Explain the design and give a minimal working example."
  },
  "persona_prompt": true
}
```

Names start with a lowercase ASCII letter and contain up to 40 lowercase letters,
digits or hyphens. Instructions must contain 1 to 4,096 characters. Keep credentials
and private data out of the catalogue. The CLI receives the chosen definition in
its arguments. Do not combine the catalogue with custom `--agent` or `--agents` flags.

## Choose a role

Use `/persona` to select an approved role or clear it in a private main bot chat
or an allowed group. The choice belongs to the conversation, including its topic
ID. In a group, all operators in the same topic share that choice. Only the
operator who opened a menu can use its buttons. Managed guest groups and
sub-agents have no access.

With `persona_prompt` enabled, the bot asks before a new Claude conversation.
If a [topic project](../config.md#project_picker_enabled) is also required, pick
the project first. The most recent request stays in memory for two minutes
per menu and runs once after setup. Restarting discards any waiting request.
With automatic prompting off, `/persona` remains available.

Changing a role keeps the current transcript. Ductor stores only the alias in
the session and supplies the trusted definition and identity on each Claude turn,
including resumed turns. Resetting the Claude session, switching projects or
starting after session expiry allows a new choice. Other providers ignore the role.

## Scope and trust

Ductor supplies a single [Claude Code agent definition](https://code.claude.com/docs/en/sub-agents)
through `--agents` and selects it with `--agent`. This takes priority over project
definitions. Organization-managed settings still have higher priority. The
identity reminder goes into the appended system prompt. Text sent to Telegram
cannot define an agent or supply system instructions. Roles do not grant new
permissions or isolate access to files.

[Bot guides](README.md) · [Provider CLIs](cli.md) · [Telegram](bot.md)
