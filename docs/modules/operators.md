# Telegram operators

Host access includes an agent capable of running commands as the bot's user.
Only give this access to people you trust with that account, its files and credentials.

Set `telegram_operator_ids` to positive numeric Telegram user IDs in
`config/config.json`. While operator mode is on, `allowed_user_ids` must
contain exactly these IDs. Restart after changing users, groups or operators.
Anonymous senders and other bots cannot act as operators. Use the main bot's
private chat for maintenance, skills, accounts and file management.
Scheduled Telegram deliveries and notifications are limited to operators
and explicitly listed group or channel IDs. Managed guest groups only accept
replies from their dedicated workers.

| What you want to do | Where to start |
| --- | --- |
| Choose a working directory for a team | [Forum project picker](#choose-a-project-in-a-forum-topic) |
| Browse available skills | [Private skill catalog](skill_system.md) |
| Assign a Claude role to one topic | [Claude personas](personas.md) |
| Change the active Claude profile | [Claude accounts](#switch-claude-code-accounts) |
| Offer restricted text replies to guests | [Guest topics](#managed-guest-topics-on-linux) |
| Upload, download or change a project file | [File management](#private-telegram-file-management) |
| Review a branch before a pull or push | [Git updates](#reviewing-a-git-update) |

Operator mode requires Telegram as the only transport. Disable the direct API
and webhooks. Sub-agents must also use Telegram with a nonempty subset of the
operator IDs. They do not inherit file management privileges. File management
requires a separate opt-in with `file_management_enabled`.

Ordinary installations can keep `telegram_operator_ids` empty and leave host
management features off.

For existing installations with no operators configured, allowlisted users
can still use `/upgrade` and `/restart` in their own private chat with the main
bot. Group upgrade notifications contain no buttons. Upgrade actions must
come from a button displayed by the main bot in that same private chat.

## Choose a project in a forum topic

On a host installation, set `project_picker_enabled` and add approved paths
to `project_roots`. Restart the main bot. Only add existing directories you
trust, without symlinks. The provider can load instructions and settings
from the chosen project. A working directory does not confine commands.

1. Use short labels such as `backend`. Anyone in the group can read the
   labels. An exact `<chat_id>:<topic_id>` entry supplies an initial choice.
2. In an allowed forum topic send `/repo` or `/folder` and choose the
   project or shared workspace. Only the requesting operator can select it.
   General, private chats and managed guest groups have no project picker.
3. Without an existing choice, the first normal request opens the menu.
   Ductor holds the latest request for two minutes and runs it once after a
   selection. Opening the picker explicitly discards that pending request.

A change starts fresh provider sessions only in that topic. Choices persist in
`config/topic_projects/` under numeric chat and topic IDs. A topic title
cannot select a directory in this mode. If an approved project disappears or
moves, select again.

## Switch Claude Code accounts

Provision one private [Claude Code configuration directory](../../ductor_bot/claude_accounts.py)
per account as the bot's POSIX user. Sign in to each account using Claude Code OAuth.

```sh
mkdir -m 700 ~/.claude-home ~/.claude-work
CLAUDE_CONFIG_DIR="$HOME/.claude-home" claude auth login
CLAUDE_CONFIG_DIR="$HOME/.claude-work" claude auth login
```

Add the following settings alongside the operator IDs and restart the bot.

```json
{
  "claude_accounts": {"home": "~/.claude-home", "work": "~/.claude-work"},
  "claude_account": "home"
}
```

Send `/account` in the operator's private main bot chat. The buttons expire
after two minutes and apply once. The bot checks the selected profile with
`claude auth status` before saving its alias. Keep credentials out of Telegram.
Changing profiles affects new Claude requests from the main bot, including
scheduled work. Running processes and other providers keep their existing
environment. The bot strips inherited Claude and Anthropic overrides from
profile-based launches. Docker and API key routing are unsupported in this mode.

The bot's workspace and memory remain shared across profiles. Treat all operators
and both accounts as one trust domain. Start a fresh conversation with `/new`
when switching to a profile without the previous CLI session.

## Managed guest topics on Linux

Give a Telegram forum topic a dedicated unprivileged Linux service account.
The host bot accepts one plain-text question at a time for that topic. It sends
the question over a local Unix socket to a separate, tool-free Claude Code
process. Each request starts fresh. No Telegram token, bot environment, files,
reply history or user-selected command line crosses this socket. The service
account needs its own Claude login. Requests go to its provider and may incur
usage charges.

The entire group is reserved, including General. Only listed guests in an
exactly matching forum topic can ask questions. Commands, media, callbacks,
unlisted users, other topics and ordinary bot deliveries to that group ID are
blocked. Other group members can still **read** Telegram group messages.
Use separate groups where readership must differ. The normal mention setting
still applies. Duplicate messages and requests while a topic is busy are dropped.
Worker failure leaves the topic unavailable. No request runs as the bot user.

### Provision the worker first

1. Use a dedicated non-root system account for the bot, such as `ductor`.
   Keep the bot home, credentials, workspaces and backups private. Use mode
   `0700` for directories and `0600` for credentials. Store them outside the
   worker's service home. If different users need different access, use
   separate credentials.
2. For a topic named `blue`, create a locked, non-login account `dt-blue`
   with its own primary group `dt-blue` and home `/var/lib/dt-blue` at mode
   `0700`. Give the worker no supplementary groups, capabilities, Docker
   access or sudo privileges. Provision Claude Code OAuth directly as this
   account in the private home. Do not copy the host bot's credentials.
3. Install the same Ductor wheel and a trusted Claude Code binary in
   root-controlled locations. The [systemd template](../systemd/ductor-topic@.service)
   assumes `/usr/bin/python3 -I` can import the installed wheel and that the CLI
   is at `/usr/local/bin/claude`. The resolved binary and every parent directory
   must be root-owned with no group or world write access. Adjust `ExecStart` for a dedicated root-owned
   Python environment or other installation paths. The CLI must support
   [the worker's safe mode and tool controls](../../ductor_bot/topic_worker.py).
   Unsupported options cause requests to fail.
4. Install the template as `/etc/systemd/system/ductor-topic@.service`.
   Keep the service sandbox. Extend `InaccessiblePaths` for **every** local
   secret, bot home, project, service socket and backup path outside the
   protected directories. Check for access through alternate mounts. Enforce
   an outbound firewall policy that permits only required provider traffic
   and DNS. Deny host services, metadata services and private networks. The
   template's IP rules alone do not provide this allowlist.
5. Give the bot service the supplementary group `dt-blue` and restart it so
   it can connect to `/run/ductor-topic-dt-blue/worker.sock`. Verify the unit
   with `systemd-analyze verify /etc/systemd/system/ductor-topic@.service`.
   Reload systemd, then enable and start `ductor-topic@blue.service`. Verify
   the sandbox and denied paths on the deployment host before admitting guests.
   Both ends check the peer UID via `SO_PEERCRED`.
   The worker refuses to start if it can traverse the bot user's home.

### Bind the existing forum topic

Replace these example IDs with the operator, supergroup, topic and guest IDs.
List a dedicated service account for each binding.

```json
{
  "telegram_operator_ids": [1234],
  "allowed_user_ids": [1234],
  "allowed_group_ids": [-1001234567890],
  "managed_topics": [
    {
      "chat_id": -1001234567890,
      "topic_id": 7,
      "system_user": "dt-blue",
      "allowed_user_ids": [5678]
    }
  ]
}
```

Restart the bot after editing the bindings. Keep guest IDs out of the host and
sub-agent allowlists. To retire a binding, remove it and any unused group access,
restart the bot and stop the corresponding worker service. Ductor does not
create or delete Linux accounts, Telegram topics or service data.

## Private Telegram file management

Open **Files** in the main menu or send `/files`. The previous `/showfiles`
alias still works. Ordinary chats get the read-only Ductor directory listing.
The old button that turned a folder into an agent prompt has been retired.

To manage files, run the main bot on Linux and explicitly set
`file_management_enabled`, `telegram_operator_ids`, `allowed_user_ids` and
`project_roots` in the main agent's configuration. Restart the bot. For example,
use your own Telegram ID and a dedicated directory you trust.

```json
{
  "telegram_operator_ids": [123456],
  "allowed_user_ids": [123456],
  "file_management_enabled": true,
  "project_roots": {"123456:7": "/srv/projects/example"}
}
```

Only an operator's own private chat with the main bot can open the management
view. **Home** opens that topic's project, or the approved project list if
unbound. Every directory view shows its absolute path. **Files** opens a
paginated file list. Select a file to download it. **Manage** offers new
folders, renaming, copying, moving and trash. To copy or move, choose the
destination folder within the same project and select **Paste here**.
For uploads, reply to the upload prompt with one document. Use the same
reply gesture to enter a folder name or rename an item.

Review the paths and confirm within two minutes. Ductor binds the buttons to
the operator, chat, topic, message and selected item. Expired buttons and old
messages after a restart require reopening `/files`. An existing destination
is never overwritten. Trash is local to the project in `.ductor-trash/`.
Recover files manually on the host. Exclude the trash directory from commits
and backups containing public material.

- Roots must be existing absolute directories (or use `~/`) and respect
  `file_access`. Broad filesystem access alone never enables management.
- System locations, the home directory itself, hidden paths, links, special
  files and common credential filenames are rejected. Only approve dedicated
  directories without secrets. Do not share write access with untrusted users.
- Transfers are limited to 10 MiB. Directory operations are bounded to 256
  entries and 24 levels. A tree with hidden entries such as `.git` or nested
  configured roots cannot be moved, copied or trashed.
- Archives are treated as documents. No automatic extraction or replacement
  takes place. Linux must support `renameat2(RENAME_NOREPLACE)`.

### Reviewing a Git update

For a project with an exact [Git allowlist entry](../config.md#file_git_projects),
open its root and choose **Manage**, then **Git Pull** or **Git Push**. Review
the HTTPS URL, branch, old and new commit IDs and commit list. Only confirm
an update after reviewing its contents independently. A change to the project,
destination or reviewed branch tips requires another preview. Keep authorization
files outside every project. The browser hides roots containing an authorization file.

[Bot guides](README.md) · [Telegram](bot.md) · [Security boundaries](security.md)
