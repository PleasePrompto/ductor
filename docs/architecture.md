# Bot architecture

One asyncio process supervises the main agent and optional sub-agents. Each
agent has an orchestrator, provider service, sessions and workspace. Enabled
transports share that agent's runtime.

```mermaid
flowchart TD
    TG[Telegram] --> Auth[Sender and destination checks]
    MS[Matrix or Slack] --> Auth
    Auth --> O[Orchestrator]
    API[Optional direct API] --> O
    O <--> S[Sessions and workspace]
    O --> CLI[Provider CLI]
    CLI --> O
    O --> Reply[Chat reply or stream]
    Jobs[Tasks and observers] --> Bus[Message bus]
    Bus --> Reply
    TG --> Guest[Reserved guest group]
    Guest --> Worker[Separate Linux worker]
```

## From update to reply

1. A [transport](modules/messenger.md) authenticates the sender and resolves
   the conversation. Telegram middleware handles duplicate events, group
   rules, queueing and private operator controls. Reserved guest groups
   take a separate path.
2. The [orchestrator](modules/orchestrator.md) routes commands and builds
   context for normal messages. A [session key](modules/session.md) includes
   transport, chat and optional topic. Provider sessions are stored separately.
   The [direct API](modules/api.md) can address Telegram conversation keys.
   Only trusted clients should have access.
3. [CLIService](modules/cli.md) selects the provider and working directory.
   The wrapper starts a subprocess and normalizes its output. The transport
   can stream updates or send a completed response. The workspace stays
   anchored even when the working directory is a separate repository.
4. [Named sessions](modules/background.md), [delegated tasks](modules/tasks.md)
   and [automation](automation.md) can finish after the originating request.
   The [message bus](modules/bus.md) routes results to compatible transports.
   Check the destination and fallback rules before sending private reports.

## Boundaries that matter

- [Sub-agents](modules/multiagent.md) have separate bot identities and files.
  They share the supervisor's system privileges, internal authentication
  token and optional shared knowledge. The [internal HTTP bridge](../SECURITY.md)
  is distinct from the direct client API.
- [Docker](modules/infra.md) covers configured provider execution. Automation
  and file operations can still run on the host. A working directory, a
  session key and a prompt instruction each serve a different purpose. None
  is an operating system access control.
- [Operator mode](modules/operators.md) restricts normal host access to
  explicitly named Telegram users. A guest topic sends plain text to a
  pre-provisioned worker under a separate UID. Failure leaves that topic
  unavailable. Other transports and the direct API are disabled in this mode.
- The [workspace](modules/workspace.md) preserves user content and updates
  framework-owned tools on startup. Keep configuration, backups and logs
  private.

[Implementation guides](modules/README.md) · [Developer setup](developer_quickstart.md)
