# Running ductor safely

Each allowlisted user can ask an agent to run commands. Use a dedicated operating system account and trusted chats. Keep the bot home private. Do not mount an SSH directory, production credentials or the Docker socket in untrusted environments. Treat incoming files, forwarded posts, web content and agent output as untrusted.

Telegram requires both the sender and group to be allowlisted. Matrix rooms configured for mention-only access can accept requests from other room members. Use private rooms with trusted members. Anyone with access to a bot's runtime account or writable workspace tools is inside its trust boundary.

## Operator and guest access

[Operator mode](docs/modules/operators.md) restricts the normal Telegram
agent to explicit operators. It requires Telegram alone, with the direct API
and webhooks disabled. Each guest topic needs a separate Linux account and
a restricted worker. Check service isolation and outbound network policy
on the deployment host before granting guest access.

An operator-approved project may contain executable code and CLI instructions.
Only configure trusted project roots and HTTPS Git endpoints. A preview
confirms the selected action. It cannot determine whether a commit is safe.
Review incoming code independently. One-shot automation and configured host
tools can run on the host even when interactive agents use Docker.

## Internal API

From 0.20.2 every task, agent and health request requires an Authorization header containing `Bearer <token>`. The supervisor rotates `config/internal.token` at startup. The included tools and `ductor agents` read it automatically. Restart the supervisor and allow the managed workspace tools to refresh. Custom tools must read the current token on each run. Never send it in query strings or chat messages.

The listener uses loopback by default. Docker mode also listens on other interfaces to reach the host from the container. Restrict the port (default 8799) to the trusted container network with a firewall. Traffic is HTTP. All agents of one supervisor share its privileges. Docker administrators can inspect container settings.

## Dependency checks

GitHub requires the bot checks and owner review on contributions to main.
The repository owner retains a direct integration path. Changes to package
manifests, locks, installers, container builds and workflows require approval
of the proposed revision before the normal PR workflow installs dependencies.
Review the workflow diff itself and any new shell or subprocess paths. A
filename check cannot recognize every custom downloader.

The optional sandbox locks npm tarballs with SHA-512 integrity values and
disables lifecycle scripts. Registry metadata and checksums authenticate
the selected package bytes. They do not establish that a native executable
is harmless. The system package mirrors and optional extras have separate
update mechanisms.

CI audits the complete Python lockfile. [GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) affects Pillow ImageMath. ductor does not import it. CI blocks use of that module and limits the exception to the period before a fixed version is available. Review every dependency change, even after a clean scan.

Report sensitive issues privately to the maintainers. Omit tokens, chat histories and personal paths from public reports.
