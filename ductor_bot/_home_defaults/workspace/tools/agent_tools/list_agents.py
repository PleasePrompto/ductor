#!/usr/bin/env python3
"""List all registered sub-agents and their configuration.

Usage:
    python3 list_agents.py
"""

from __future__ import annotations

import sys

if __package__:
    from ._agent_paths import agents_path, check_agent_home, is_agent_name, load_agents
else:
    from _agent_paths import agents_path, check_agent_home, is_agent_name, load_agents


def main() -> None:
    path = agents_path()
    if not path.is_file():
        print("No agents.json found. No sub-agents configured.")
        return

    agents = load_agents(path)

    if not agents:
        print("No sub-agents configured.")
        return

    print(f"Registered sub-agents ({len(agents)}):\n")
    for agent in agents:
        name = agent.get("name")
        if not isinstance(name, str) or not is_agent_name(name):
            print("  Invalid agent name, skipping.", file=sys.stderr)
            continue
        users = agent.get("allowed_user_ids", [])
        provider = agent.get("provider", "(inherited)")
        model = agent.get("model", "(inherited)")

        # Check if workspace exists
        home = path.parent / "agents" / name
        try:
            check_agent_home(home)
        except ValueError:
            workspace_status = "invalid"
        else:
            workspace_status = "exists" if home.is_dir() else "not created"

        print(f"  {name}")
        print(f"    Users:     {users}")
        print(f"    Provider:  {provider}")
        print(f"    Model:     {model}")
        print(f"    Workspace: {workspace_status}")
        print()


if __name__ == "__main__":
    main()
