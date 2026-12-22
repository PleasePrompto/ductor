# What's new in ductor 0.30

You can start with one Telegram chat and expand to a project per topic.
The menu opens from the welcome image or `/menu`. Existing commands
remain available from [the command reference](commands.md).

## 0.30.1 startup fix for Python 3.11 and 3.12

Python 3.11.0–3.11.8 and 3.12.0–3.12.2 could exit while importing
aiogram with a Pydantic `FailFast` error. If the bot cannot start, use
the terminal to upgrade. Back up the entire bot home, stop any instance
sharing the installation and run these commands for a manual pipx setup.

```sh
pipx upgrade ductor
ductor
```

If a service manages the bot, restart the service after the upgrade
instead of starting a second instance. Check `ductor --version`,
`/status` and an existing conversation. For other installation methods,
see the [upgrade instructions](installation.md#upgrade-and-uninstall).

The fix preserves aiogram's validation of nested rich text. It requires
no Python changes or dependency downgrades. Starting with 0.30.1,
Telegram checks that the installed bot loads in a fresh Python process
before restarting after `/upgrade`.

## Try these changes

- Choose a [project](modules/operators.md#choose-a-project-in-a-forum-topic)
  for a forum topic. Use `/repo` or `/folder` to change it later.
- Switch between [Claude accounts](modules/operators.md#switch-claude-code-accounts),
  choose an approved [persona](modules/personas.md) and browse [skills](modules/skill_system.md).
- Manage project files in a private operator chat and review a specific
  branch update before a [Git pull or push](modules/operators.md#reviewing-a-git-update).
- Try OpenCode, [Oh My Pi](modules/omp.md), a [local model through Codex](config.md#use-a-local-model-through-codex)
  or [Antigravity streaming](modules/cli.md#antigravity).
- Limit group noise, inspect [task progress](modules/tasks.md) and ask a
  follow-up about a [scheduled report](automation.md).
- Configure a [memory size guard](modules/workspace.md) to receive a warning
  or bound the copy injected into prompts.

## Upgrade from 0.20

If `ductor upgrade` on 0.20.2 reports an unsupported `--upgrade-strategy`
option under pipx, stop the bot, run `pipx upgrade ductor` and restart as
usual. Version 0.30 reads the pipx environment's backend before choosing
upgrade options. Check any extra integrations after a manual upgrade.

1. Back up your entire bot home and follow the [upgrade instructions](installation.md#upgrade-and-uninstall).
   No 0.21 installation is needed. The wheel is tested directly against
   0.20.1, 0.20.2 and 0.30.0 profiles.
2. Check the service, active model and an existing conversation after restart.
   User files and session references stay in the bot home. Review any
   `.bak` copies of modified managed tools.
3. For upgrades from before 0.20.2, update custom clients of the
   [internal agent API](../SECURITY.md) to read the rotating token.
4. Review sub-agent names, paths and allowlists. Each assistant uses its
   own transport identity. Unsafe or redirected home paths are rejected.
   Configure each agent's sender and group permissions explicitly.
5. Update old AGY installations for stream-json input and output.
   With Docker enabled, AGY no longer runs outside the container.
   Supply an image with the CLI and its login if needed. Back up container-only
   files before rebuilding your image with BuildKit. Review mounts separately.
6. Enable [operator mode](modules/operators.md) only after checking every
   host user. Normal host access then belongs exclusively to operators.
   Restricted guests require separate Linux accounts, groups and workers.
   The bot never creates system accounts or deletes old topics automatically.

The release leaves desktop history import, interactive Claude terminals,
Copilot and tiered memory for separate work. The
[review record](review-0.30.md) explains the individual decisions.

[Documentation home](README.md) · [Contributors](../CONTRIBUTORS.md)
