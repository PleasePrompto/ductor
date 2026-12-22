# When configuration changes take effect

Edit the active agent's `config/config.json` under its Ductor home. The main
agent normally uses `~/.ductor/config/config.json`. The watcher compares the
file contents every five seconds and validates the whole configuration.
An invalid edit leaves the running configuration in place. Correct the file
and save it again.

## Can I keep the bot running?

| Settings | When to expect a change |
| --- | --- |
| `provider`, `model`, `reasoning_effort`, `cli_parameters`, `cli_cwd`, `project_roots` | Future eligible requests. An existing session can retain its current provider and model. |
| `cli_timeout`, budget and turn limits, session age and reset policy | Future decisions. An already running command keeps its launch settings. |
| `language`, `streaming`, `scene`, `image`, `group_mention_only`, `group_quiet`, `group_media_error_notify` | Subsequent messages. |
| `permission_mode`, `file_access`, `user_timezone` | Reloaded automatically. Verify the resulting access before sharing a chat. |
| `heartbeat`, `cleanup` | Existing observers pick up settings on later cycles. Restart when enabling an observer that did not start. |
| `allowed_user_ids`, `allowed_group_ids` | Reload normally. A change involving [operator mode](operators.md) requires a restart. |
| Other top-level fields | Restart. This includes tokens, transport selection, Docker, the API, webhooks, `tasks`, `timeouts`, `memory_guard` and privileged controls. |

A valid save can contain both live and restart-required changes. While
entering, using or leaving operator mode, any restart-required change defers
the entire edit. This keeps new permissions away from previously authorized
users. Inspect the [logs](logging.md) for deferred field names. For an access change that spans
several settings, stop the bot first and restart with the complete configuration.

## Where to check the behavior

[ConfigReloader](../../ductor_bot/config_reload.py) compares top-level model
fields. A newly added field defaults to requiring a restart until explicitly
classified. [Cron jobs](cron.md), [webhook entries](webhook.md) and
[agent definitions](multiagent.md) each have separate watchers.

[Bot guides](README.md) · [Configuration reference](../config.md) · [Services](service_management.md)
