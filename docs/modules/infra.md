# Runtime recovery and Docker

Ductor keeps process identity and recovery files under its active home.
Use `ductor status` and [service status](service_management.md) before
starting another instance or changing any state files.

## Recover after an interruption

- `bot.pid` identifies the running instance. `ductor stop` first stops a
  managed service so its supervisor cannot immediately respawn the process.
- `startup_state.json` and `inflight_turns.json` help distinguish a restart
  from an interrupted request. Review the recovery notice and check for
  side effects before repeating a command that might have completed.
- Named conversation metadata can survive a restart. A delegated worker
  recorded as running becomes failed when the registry reloads. See
  [task recovery](tasks.md) before retrying.
- The [restart protocol](../../ductor_bot/infra/restart.py) uses exit code 42
  to request a restart from the surrounding runtime. A terminal
  `ductor restart` stops and relaunches the process directly.

## Understand what Docker covers

With `docker.enabled`, container-backed provider calls require an available
container. If setup or recovery fails, Ductor blocks that execution path.
Check the Docker daemon, image, mount permissions and startup logs before
retrying. Do not disable Docker just to work around an outage.

**The host still runs the bot.** One-shot cron and webhook execution,
preflight scripts, configured host tools, file management, Git operations
and service controls can run on the host. Limit the bot user's privileges
independently of the container.

| Setting | What to review |
| --- | --- |
| `docker.mounts` | Expose only necessary project paths. Inspect the result with `ductor docker mounts`. |
| `docker.published_ports` | Check the bind addresses and who can reach each service. |
| `docker.mount_host_cache` | Disabled by default. A host cache can contain data from other projects. |
| `docker.mount_grok_home`, `docker.mount_opencode_home` | Both require opt-in. Mounting a provider home can give the container access to credentials. |
| `docker.extras` | Review extra packages, build time and disk use before rebuilding. |

The [Docker manager](../../ductor_bot/infra/docker.py) prepares the container.
The [internal agent bridge](multiagent.md) can bind all host interfaces in
Docker mode. Keep that port off public networks. Protect the Ductor home
and credentials on both sides of any mount.

[Bot guides](README.md) · [Provider CLIs](cli.md) · [Security boundaries](security.md)
