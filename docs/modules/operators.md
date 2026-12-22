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
