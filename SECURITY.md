# Running ductor safely

Each allowlisted user can ask an agent to run commands. Use a dedicated operating system account and trusted chats. Keep the bot home private. Do not mount an SSH directory, production credentials or the Docker socket in untrusted environments. Treat incoming files, forwarded posts, web content and agent output as untrusted.

Telegram requires both the sender and group to be allowlisted. Matrix rooms configured for mention-only access can accept requests from other room members. Use private rooms with trusted members. Anyone with access to a bot's runtime account or writable workspace tools is inside its trust boundary.

## Internal API

From 0.20.2 every task, agent and health request requires an Authorization header containing `Bearer <token>`. The supervisor rotates `config/internal.token` at startup. The included tools and `ductor agents` read it automatically. Restart the supervisor and allow the managed workspace tools to refresh. Custom tools must read the current token on each run. Never send it in query strings or chat messages.

The listener uses loopback by default. Docker mode also listens on other interfaces to reach the host from the container. Restrict the port (default 8799) to the trusted container network with a firewall. Traffic is HTTP. All agents of one supervisor share its privileges. Docker administrators can inspect container settings.

## Dependency checks

CI audits the complete lockfile. [GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) affects Pillow ImageMath. ductor does not import it. CI blocks use of that module and limits the exception to the period before a fixed version is available. Review every dependency change, even after a clean scan.

Report sensitive issues privately to the maintainers. Omit tokens, chat histories and personal paths from public reports.
