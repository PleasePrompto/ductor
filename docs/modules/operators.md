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

## Switch Claude Code accounts

Provision one private [Claude Code configuration directory](https://code.claude.com/docs/en/authentication#log-in-with-multiple-accounts)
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
`claude auth status` before saving its alias. No credentials enter Telegram.
Changing profiles affects new Claude requests from the main bot, including
scheduled work. Running processes and other providers keep their existing
environment. The bot strips inherited Claude and Anthropic overrides from
profile-based launches. Docker and API key routing are unsupported in this mode.

The bot's workspace and memory remain shared across profiles. Treat all operators
and both accounts as one trust domain. Start a fresh conversation with `/new`
when switching to a profile without the previous CLI session.
