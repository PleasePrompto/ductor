<p align="center">
  <img src="https://raw.githubusercontent.com/PleasePrompto/ductor/main/ductor_bot/messenger/telegram/ductor_images/logo_text.png" alt="ductor" width="100%" />
</p>

# Run AI coding agents from Telegram

Send a task from your phone. ductor runs the coding CLI on your computer, streams the reply into chat and remembers the conversation.

> Find the failing test in this project. Explain why it fails and wait for me before editing anything.

Use a separate Telegram topic for each project, switch models mid-conversation or send a longer task to the background.

## Get started

1. On the computer that will run ductor, install **Python 3.11+** and [pipx](https://pipx.pypa.io/stable/installation/). Sign in to a [supported coding CLI](https://github.com/PleasePrompto/ductor/blob/main/docs/modules/cli.md) such as Claude Code or Codex.
2. Open [@BotFather](https://t.me/BotFather) in Telegram. Send `/newbot` and keep the token private.
3. Run these commands on your computer.

```sh
pipx install ductor
ductor
```

Choose Telegram in the setup wizard, enter the token and allow only your own numeric Telegram user ID. Open your new bot and send **`/start`**.

**Anyone you allow can ask the agent to read files and run commands as your computer account.** Read the [security guide](https://github.com/PleasePrompto/ductor/blob/main/SECURITY.md) before sharing access.

## In the chat

| Send | To |
| --- | --- |
| `/menu` | Open the controls for this chat or topic |
| `/model` | Choose an agent and model |
| `/stop` | Stop the current request and clear its queue |
| `/help` | See the available commands |

[First conversation](https://github.com/PleasePrompto/ductor/blob/main/docs/system_overview.md) · [Install or upgrade](https://github.com/PleasePrompto/ductor/blob/main/docs/installation.md) · [All guides](https://github.com/PleasePrompto/ductor/blob/main/docs/README.md) · [Matrix](https://github.com/PleasePrompto/ductor/blob/main/docs/matrix-setup.md) · [Slack](https://github.com/PleasePrompto/ductor/blob/main/docs/slack-setup.md)

[Contribute](https://github.com/PleasePrompto/ductor/blob/main/docs/developer_quickstart.md) · [Contributors](https://github.com/PleasePrompto/ductor/blob/main/CONTRIBUTORS.md) · [MIT license](https://github.com/PleasePrompto/ductor/blob/main/LICENSE)
