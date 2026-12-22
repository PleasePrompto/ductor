# Run Ductor as a service

Use a service for a bot that should keep running after you close the shell.
Stop any foreground instance first. Two pollers sharing a Telegram token
will interfere with each other.

```sh
ductor service install
ductor service status
ductor service logs
```

Send a private message and verify the corresponding activity in the logs.
A process can be running while its provider CLI still needs a login.

## Change or stop a service

Use `ductor service stop` before maintenance, then `ductor service start`
and `ductor service status`. `ductor service uninstall` removes the service
registration. Package removal has a separate `ductor uninstall` command.

| Platform | Registration | Troubleshooting |
| --- | --- | --- |
| Linux | User systemd unit at `~/.config/systemd/user/ductor.service` | Check `systemctl --user status ductor`. If the process stops on logout, check whether user lingering is enabled. Installation may request elevation to enable lingering. |
| macOS | Launch Agent at `~/Library/LaunchAgents/dev.ductor.plist` | Check `launchctl list dev.ductor` and `~/.ductor/logs/service.log` or `service.err`. The agent runs in the login session. |
| Windows | Task Scheduler entry named `ductor` | Check the task's last run result after logon. It normally uses `pythonw.exe` and has no visible console. Check permissions if registration fails. |

## The terminal works but the service fails

1. Check that the service runs under the same account, with the intended home.
2. Verify that the service can find the chosen provider executable. An interactive
   shell can add paths that a background service never sees.
3. Inspect the [runtime log](logging.md) for authentication errors and duplicate
   polling. After replacing a Python environment, verify that the registered
   executable still exists.

The backends in [the runtime package](../../ductor_bot/infra/) manage platform
registration. The [agent supervisor](supervisor.md) manages assistants inside
that process.

[Bot guides](README.md) · [Terminal commands](cli_commands.md)
