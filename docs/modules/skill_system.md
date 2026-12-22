# Discover and share skills

A skill supplies instructions and can include executable scripts. Review
both before sharing one across providers. By default, Ductor can create
links in the bot user's **existing provider homes**.

## Browse skills in Telegram

Use `/skills` in your private chat with the main bot after configuring
[Telegram operators](operators.md). Choose a group and tap a command to
copy it. Paste the command, add your request and send it yourself. Selecting a
button does not run code or send a prompt. Use `/skills name` to see a longer
description, or `/skills plugin:name` for a Claude plugin.

The catalog reads local metadata from the workspace, linked bundled skills,
enabled sync roots and active user-level Claude plugins in the selected
profile's cache. It ignores unregistered versions, hidden entries, links
outside these sources and commands that conflict with Ductor. Names must
match their directory and use letters, digits, underscores or hyphens.
Built-in CLI skills and project-local plugin overrides are outside the catalog.
The local list is capped at 512 skills. Availability depends on your CLI.

## Control synchronization

Add this setting to the agent's `config/config.json` to turn off sharing
between providers.

```json
{
  "skills": {"sync_enabled": false}
}
```

To exclude a single provider, keep sync enabled and set the matching key
under `skills.sync` to `false`. The keys are `claude`, `codex`, `gemini`,
`grok` and `opencode`. The [sync worker](../../ductor_bot/workspace/skill_sync.py)
checks settings at startup and every 30 seconds. Missing or unreadable
settings default to sharing. Disabling a provider stops future sync.
Existing links can remain until shutdown or manual cleanup. Check their
targets before removing any links.

## Where skills are stored

Put a custom skill in `workspace/skills/<name>/SKILL.md` with a YAML header
containing `name` and `description`. For duplicate names Ductor prefers
a real directory, checking the following locations in order.

1. The agent's `workspace/skills/`
2. `~/.claude/skills/`
3. `$CODEX_HOME/skills/`, normally `~/.codex/skills/`
4. `~/.gemini/skills/`
5. `$GROK_HOME/skills/`, normally `~/.grok/skills/`
6. `$XDG_CONFIG_HOME/opencode/skills/`, normally `~/.config/opencode/skills/`

Host installs use directory links. Docker mode uses managed copies marked
`.ductor_managed`. Ductor preserves unmanaged real directories. Bundled
skills are installed into each workspace separately from provider sync.

[Bot guides](README.md) · [Workspace](workspace.md) · [Provider CLIs](cli.md)
