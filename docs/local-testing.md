# Test Telegram locally

Run the [developer setup](developer_quickstart.md) first. Use the
loopback suite for development, including failures and unauthorized requests.

```sh
uv run --no-sync pytest -q tests/integration/test_telegram_e2e.py
```

The suite uses temporary profiles, a local HTTP server and a controlled
provider. It exercises polling, update handling, callbacks and outgoing
Telegram requests without contacting Telegram. Keep new scenarios deterministic.
Assert the resulting messages and that denied requests produce no host action.

## Optional live check

Use a **separate** BotFather bot, dedicated operating system account and
empty provider home. A different bot directory alone still shares installed
provider credentials. Never start a second poller on a live bot.

1. Set `DUCTOR_HOME` to a new private directory before running `ductor`.
   Confirm the home, allow only your own numeric user ID and decline service
   installation. Use a disposable project and credentials.
2. In your private chat send `/start`. Check the image, tap Help, return
   to the menu and check `/status`. Verify that old buttons cannot perform
   privileged actions after a restart.
3. If testing a provider, use one harmless request. Verify the model
   and that a second message continues the same conversation. Test `/stop`
   with a controlled task. Avoid real pushes, file deletions or account changes.
4. Stop the test instance. Revoke the test token if it was exposed.
   Keep credentials and full request logs out of the repository.

Record the tested version, operating system, scenarios and observed results.
Never include the token, Telegram IDs or conversation contents in a report.
