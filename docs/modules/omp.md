# Oh My Pi

Oh My Pi is an optional CLI provider. The adapter targets the JSON print
protocol in [Oh My Pi](https://github.com/can1357/oh-my-pi)
(`@oh-my-pi/pi-coding-agent`, version 19.8.9). Install and authenticate a
trusted `omp` executable separately under the account running Ductor. Use
`omp models ls --json` on that host to find the exact model selector.

## Enable a model

Add the following entries to `~/.ductor/config/config.json`. Replace
`lab/model-1` with a selector your CLI supports, then restart Ductor.

```json
{
  "provider": "omp",
  "model": "omp-lab",
  "omp_models": {"omp-lab": "lab/model-1"},
  "omp_allow_tools": false
}
```

To keep another provider as the default, add only `omp_models`. Choose an
alias under **Oh My Pi** in `/model` or send `/session @omp-lab <request>`.
The shortcut `@omp` selects the first configured OMP alias. Up to 20 aliases
are supported. Use lowercase letters, digits, dots, underscores or hyphens
after `omp-`. Raw `provider/model` IDs still select OpenCode.

The picker checks executable availability. Credentials and remote model
access are checked by the CLI when it runs. The bot never uses another
provider's environment keys or the existence of an OMP database as proof
of login. It does not install OMP, enumerate user credentials, auto-import
skills or add credentials to Docker. The standard Docker image does not
include OMP. A custom image needs the CLI and its own authorization.

## Execution and troubleshooting

- Each new conversation gets an explicit UUID. Only that ID may be resumed.
  Ductor never asks OMP to continue the most recent session.
- The prompt and context travel as text on stdin. Extension discovery is
  disabled. Tools are off unless both `omp_allow_tools` is true and
  `permission_mode` is `bypassPermissions`. That combination enables
  automatic approval. Use it only with trusted users and a trusted workspace.
- Host-side OMP cron jobs require a configured alias and run without tools.
  Docker-based OMP cron jobs and arbitrary extra CLI flags are unsupported.
- Ductor waits for a successful process exit and a terminal reply bound to
  the correct session, including in streaming chats. It skips interim pauses.
  A timeout, malformed output, failed command or missing final response
  produces an error without retrying the prompt or forwarding the transcript.
- If a request fails, check `omp --version`, the selected alias and the
  provider login on the host. A missing saved session may require `/new`.
  Never paste login keys into Telegram.

The offline checks run with
`pytest tests/cli/test_omp_provider.py tests/integration/test_telegram_e2e.py`.
They use a temporary CLI stand-in and the loopback Bot API. A live provider
account is unnecessary.

[Bot guides](README.md) · [Provider CLIs](cli.md) · [Telegram](bot.md)
