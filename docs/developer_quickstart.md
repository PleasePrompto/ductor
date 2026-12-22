# Work on the bot

Use Python 3.11+ and uv. Python 3.13 matches the main quality checks.
Use a dedicated checkout without provider logins or a production bot profile.

```sh
git clone https://github.com/PleasePrompto/ductor.git
cd ductor
uv sync --locked --extra dev --python 3.13
uv run --no-sync pytest -q tests/integration/test_telegram_e2e.py
```

The [Telegram suite](../tests/integration/test_telegram_e2e.py) runs the actual
aiogram dispatcher against a local Bot API and controlled provider processes.
It needs no Telegram credentials. See [local testing](local-testing.md)
for a separate live smoke test.

## Before submitting

```sh
uv run --no-sync ruff format --check .
uv run --no-sync ruff check .
uv run --no-sync mypy ductor_bot
uv run --no-sync python -m ductor_bot.i18n.check
uv run --no-sync pytest -q
uv lock --check
uv build --python 3.13
bash .github/scripts/check-upgrade.sh "$(uv version --short)"
```

The last command installs published 0.20.1 and 0.20.2 in independent
temporary environments. It upgrades each with the locally built wheel,
checks optional integrations and loads the same home twice. It needs
package index access. Inspect [the upgrade assertions](../tests/upgrade_check.py)
when changing configuration, workspace deployment or session storage.

## Submit a change

1. Reproduce the problem with a small deterministic regression test.
   Check the [architecture](architecture.md) and relevant [module guide](modules/README.md).
2. Keep transport code, orchestration, provider commands and storage separate.
   Update configuration examples, translations and user guidance alongside behavior.
3. Explain any new dependency, source, permission or network destination.
   Include the version, provenance, install behavior and alternatives considered.
   The [review gate](../.github/scripts/review-dependencies.sh) checks sensitive
   PR paths before installing dependencies. The repository owner must approve
   that PR revision. Re-run checks after approval. An additional commit requires
   a fresh review when the PR still changes those paths.
4. Never include chat transcripts, credentials, personal home paths or live profiles.
   See the [security guide](../SECURITY.md) for private reporting.

## Release checks

[Bot checks](../.github/workflows/security-audit.yml) runs the dependency audit,
source scan, translations, types, Linux regression tests for Python 3.11–3.15,
Telegram simulations and desktop smoke tests on Windows and macOS. The
distribution job builds the source archive and wheel and exercises upgrades.

A version tag must match the package and point to the current main commit.
The [publishing workflow](../.github/workflows/publish.yml) repeats the checks,
publishes the tested distributions to TestPyPI and then sends those same files
to PyPI. Verify the hashes in both indexes before announcing the release.

[Documentation home](README.md)
