# Media retention

Ductor enables automatic cleanup by default. Keep durable reports and project
files outside the temporary output and media directories.

| Workspace directory | Setting under `cleanup` | Default |
| --- | --- | --- |
| `telegram_files/` and `matrix_files/` | `media_files_days` | 30 days |
| `output_to_user/` | `output_to_user_days` | 30 days |
| `api_files/` | `api_files_days` | 30 days |

## Change the retention period

For example, retain incoming media for seven days while keeping outgoing
reports for sixty days.

```json
{
  "cleanup": {
    "enabled": true,
    "media_files_days": 7,
    "output_to_user_days": 60,
    "api_files_days": 30,
    "check_hour": 3
  }
}
```

The [cleanup observer](../../ductor_bot/cleanup/observer.py) checks hourly.
It runs once when a check falls in the configured hour, using `user_timezone`.
A bot that is offline during that hour may miss the day's cleanup.
The cutoff uses each file's modification time. Empty subdirectories are removed.

**Deletion is permanent.** To disable cleanup, set `cleanup.enabled` to
`false` and restart. Zero retention days can make existing files immediately
eligible for deletion. Older configurations can still use `telegram_files_days`.
When both names appear, `media_files_days` takes precedence.

[Task retention](tasks.md), [log rotation](logging.md) and the [operator
trash directory](operators.md) have separate lifecycles.

[Bot guides](README.md) · [Workspace](workspace.md) · [Files](files.md)
