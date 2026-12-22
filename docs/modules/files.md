# Send, retrieve and manage files

Use a normal attachment when you want the agent to read a document. Use
the private [file manager](operators.md#private-telegram-file-management)
when you want a file saved in an approved project without asking the model.

## Where incoming files go

| Source | Directory under `workspace/` |
| --- | --- |
| Telegram attachment | `telegram_files/YYYY-MM-DD/` |
| Matrix media | `matrix_files/YYYY-MM-DD/` |
| API upload | `api_files/YYYY-MM-DD/` |
| Generated output intended for the user | `output_to_user/` |

Ordinary uploads receive a sanitized name and a date-based destination.
A media prompt tells the agent where the file was stored and includes
the caption when supplied. Images may be resized or converted. The default
image settings specify a 2,000-pixel maximum dimension, WebP output and
quality 85. Keep an original outside the [cleanup directories](cleanup.md)
if exact bytes matter.

## Sending a file back

A response can contain a file directive such as
`<file:/absolute/path/to/report.pdf>`. The transport extracts the path and
attempts delivery. File paths and media captions can reveal information
about the host. Only send intended output.

| `file_access` | Scope |
| --- | --- |
| `workspace` | This agent's workspace. |
| `home` | The bot user's home directory. |
| `all` | No root restriction. This is the default. |
| Other values | Fall back to the workspace. |

The same choice affects API downloads. It does not grant Telegram management
permissions or limit which files an agent can access through its own tools.

## Browse safely

`/files` and `/showfiles` open a read-only directory listing by default.
An explicitly configured operator can use the private main bot chat to
review, transfer or manage project files. Each approval expires after two
minutes. See [operator setup and limits](operators.md#private-telegram-file-management).

## Troubleshoot a missing attachment

Check that the file exists, that the bot user can read it and that its
resolved path is inside the allowed roots. For a group download error,
inspect `group_media_error_notify`. For an older file, check retention.
[Storage](../../ductor_bot/files/storage.py) chooses a destination and
[`guess_mime`](../../ductor_bot/files/tags.py) looks at content before the
extension.

[Bot guides](README.md) · [Telegram](bot.md) · [Direct API](api.md)
