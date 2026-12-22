# Select a provider and model

Ductor starts an installed CLI for each request. Sign in as the same user
that runs the bot. Use `/status` to see the current selection, `/model` to
choose another model and `/effort` to change supported reasoning settings.

| `provider` | Executable | Useful checks |
| --- | --- | --- |
| `claude` | `claude` | Check account access and the selected model. [Operator profiles](operators.md#switch-claude-code-accounts) apply to new requests. |
| `codex` | `codex` | Check the selected model and supported effort levels. Configured local aliases can also appear in the picker. |
| `gemini` | `gemini` | Check local authentication and discovered models. |
| `antigravity` | `agy` | Check the current command's output. Ductor uses only its stdout and treats an empty reply as an error. |
| `grok` | `grok` | Check the Grok Build login and whether the selected model accepts the requested effort. |
| `opencode` | `opencode` | Use a provider-qualified model ID. The sandbox pins OpenCode 1.19.6. |
| `omp` | `omp` | Configure an [Oh My Pi](omp.md) alias. Tools are off by default. |

Set `provider` and `model` separately. The configured provider takes
precedence for the default model. An existing chat can retain a previous
selection. Use [`/new`](session.md) to return to the configured default.
A provider's session ID cannot resume a different provider's history.

## Use a local model through Codex

First test it using the provider settings of the installed Codex CLI.
Map a short alias such as `local-dev` to the model ID under
[`codex_local_models`](../config.md#use-a-local-model-through-codex).
Restart Ductor and select the alias under Codex in `/model`. Ductor sends
the mapped model ID without a cloud reasoning preset. The Codex settings
determine the actual endpoint. Ductor does not start a model server.

## Antigravity

Use a CLI supporting [stream-json input and output](https://antigravity.google/docs/cli/headless/).
Check `agy --help` for both flags, run `agy login` and check `agy models`.
Use `"provider": "antigravity"` with `"model": "antigravity-default"`
or a discovered model. Use `/effort` to choose a reasoning level. A fixed
`--effort` in the CLI parameters takes precedence. The adapter sends one user message over stdin, streams
matching assistant text and resumes only an explicit conversation ID.
Remove session, prompt and input/output options from `cli_parameters.antigravity`.
If the CLI is too old, update it before retrying. No request is replayed
through the legacy text interface.

For Docker, provide an image with an authenticated `agy` executable.
The standard image omits it. A missing executable never redirects the
interactive request to the host. AGY automation requires a host installation.

## Check the execution path

- Interactive and named sessions use [CLIService](../../ductor_bot/cli/service.py).
  Provider wrappers build arguments and normalize responses and stream events.
  Model output can contain tool indicators and partial text before a final result.
- [Cron](cron.md) and webhook `cron_task` runs use a separate
  [task resolver](../../ductor_bot/cli/param_resolver.py). These support
  Claude, Codex, Gemini, Grok and OpenCode. Host jobs can also use an
  approved [Oh My Pi](omp.md) alias with tools disabled or Antigravity.
- Review `cli_parameters` per provider. Flags can change approval behavior.
  Keep credentials out of arguments and logs.

## Diagnose a stopped request

Check `timeouts.normal` for foreground work, `timeouts.background` for
named sessions and `tasks.timeout_seconds` for delegated work. One-shot
jobs also use `cli_timeout`. An activity extension can increase the actual
elapsed time. An unsupported model needs a different selection. A network
or provider error usually leaves the current session available to retry.

[Bot guides](README.md) · [Conversation state](session.md) · [Containers](infra.md)
