#!/usr/bin/env python3
"""Remove a sub-agent from agents.json.

The agent is stopped automatically (FileWatcher detects the removal).
The agent's workspace is preserved and can be reused.

Usage:
    python3 remove_agent.py NAME
"""

from __future__ import annotations

import sys

if __package__:
    from ._agent_paths import agents_path, load_agents, save_agents
else:
    from _agent_paths import agents_path, load_agents, save_agents


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python3 remove_agent.py NAME", file=sys.stderr)
        sys.exit(1)

    name = sys.argv[1].strip().lower()
    if name == "main":
        print("Error: Cannot remove the main agent.", file=sys.stderr)
        sys.exit(1)

    path = agents_path()
    if not path.is_file():
        print(f"Error: No agents.json found at {path}", file=sys.stderr)
        sys.exit(1)

    agents = load_agents(path)
    remaining = [a for a in agents if a.get("name") != name]
    if len(remaining) == len(agents):
        print(f"Error: Agent '{name}' not found.", file=sys.stderr)
        sys.exit(1)

    save_agents(path, remaining)
    print(f"Agent '{name}' removed from registry.")
    print("The agent will stop automatically within a few seconds.")
    print(f"Note: The workspace at agents/{name}/ is preserved.")


if __name__ == "__main__":
    main()
