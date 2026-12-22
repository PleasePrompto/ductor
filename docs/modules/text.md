# Understand message formatting

Ductor sends assistant text, files, controls and status updates through
different parts of each messaging adapter. A response can appear in
several messages when it is long or spans a tool call.

## Control what users see

| Setting | Effect |
| --- | --- |
| `scene.status_reaction` | Shows stage-based reactions on Telegram. Takes precedence over the simple seen reaction. |
| `scene.seen_reaction` | Marks a message as seen when stage reactions are off. |
| `scene.technical_footer` | Adds available technical metadata to supported responses. Off by default. |
| `group_quiet` | Controls Telegram group progress and final replies. See [quiet groups](bot.md#add-a-group-deliberately). |
| `language` | Selects built-in labels and status messages. The provider chooses the language of generated text separately. |

Telegram converts Markdown to supported HTML and splits long messages.
When formatting fails, the sender can retry unsent chunks as plain text.
Matrix sends formatted messages and uses numbered choices. See
[room controls](matrix.md) for reaction handling.

## Keep content separate from actions

File tags can send attachments and button markers can produce controls.
Untrusted directory names, paths and external text must stay out of automatic
directive parsing. A visible button label alone does not authorize an action.
Administrative callbacks check the current sender and the original message.

## Follow an error

A timeout can produce warning or extension events before the final result.
Check [provider limits](cli.md) and [session state](session.md) before
starting over. Raw provider output can contain private text.

[Response formatting](../../ductor_bot/text/response_format.py) builds shared
messages. [Telegram delivery](../../ductor_bot/messenger/telegram/sender.py)
handles splitting, buttons and attachments.

[Bot guides](README.md) · [Files](files.md) · [Localization files](../../ductor_bot/i18n/)
