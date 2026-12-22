# Telegram operators

Host access includes an agent capable of running commands as the bot's user.
Only give this access to people you trust with that account, its files and credentials.

Set `telegram_operator_ids` to positive numeric Telegram user IDs in
`config/config.json`. While operator mode is on, `allowed_user_ids` must
contain exactly these IDs. Restart after changing users, groups or operators.
Anonymous senders and other bots cannot act as operators. Privileged commands
and their buttons work only in the operator's own private chat with the main bot.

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
