# Decide who can use the agent

A normal conversation can cause a provider CLI to read files, write code
and run commands with the bot account's permissions. Treat access to such
a conversation as access to that account.

## Before accepting the first message

1. Run the bot as a dedicated, unprivileged user. Only grant it paths,
   provider credentials and network access it needs.
2. Set explicit [user and chat allowlists](messenger.md). On Telegram, use
   [managed guest topics](operators.md#managed-guest-topics-on-linux) when
   guests need a separate, restricted worker.
3. Review `permission_mode`. Its default is `bypassPermissions`. Inspect
   provider-specific flags and local project instructions before allowing
   unattended work.
4. Set `file_access` to `workspace` for narrow outbound file delivery.
   The default `all` allows broad file access. This setting does **not**
   confine commands run by the provider CLI.
5. Keep [webhooks](webhook.md) and the [direct API](api.md) disabled unless
   required. Use private bindings and protect authentication credentials.

## Check the less visible paths

| Boundary | What to verify |
| --- | --- |
| Chat input | The [pattern detector](../../ductor_bot/security/content.py) can flag suspicious content. It does not enforce authorization. Treat files, tool output and forwarded text as untrusted. |
| Sessions | Topics separate conversation state. Agents still share files, environment and enabled skills within their configured scope. |
| Project folders | A working directory changes where a CLI starts. Check repository-local settings, hooks and instructions before opening a project. |
| Containers | [Docker](infra.md) covers selected provider calls. Scheduled scripts and host-side integrations can still execute on the host. |
| Credentials | Protect `config/config.json`, `.env`, API tokens, CLI stores, task folders, memory, logs and backups. Never paste secrets into a chat. |

## If access was granted by mistake

Stop the service, remove the affected IDs and rotate exposed credentials.
Review recent tasks, scheduled jobs, webhook definitions, changed project
files and access logs. Restart with the intended policy and test a denied
request as well as an authorized one.

[Bot guides](README.md) · [Operator controls](operators.md) · [Security reporting](../../SECURITY.md)
