"""Shared config for the supervisor-session tools.

Reads ~/.config/agent-supervisor/config.json (override with AGENT_SUPERVISOR_CONFIG). Nothing project-specific is
hard-coded in these scripts; it all lives in that file. Example:

{
  "main_checkout": "~/myproject",             # where the supervisor session runs
  "worktree_prefix": "~/myproject-",          # agent worktrees are <prefix><anything>
  "repo": "owner/name",                        # GitHub repo for PR lookups
  "author": "my-github-login",                 # whose PRs to watch
  "frozen_check": "~/.claude/agent-guard/frozen-check.sh",   # optional
  "decisions_file": "~/agent-rules/decisions-open.md",       # optional
  "in_flight_note": "~/.claude/projects/<project>/memory/in-flight.md"  # optional
}
"""

import json
import os

DEFAULT_PATH = "~/.config/agent-supervisor/config.json"


def load():
    path = os.path.expanduser(os.environ.get("AGENT_SUPERVISOR_CONFIG", DEFAULT_PATH))
    with open(path) as f:
        cfg = json.load(f)
    for key in ("main_checkout", "worktree_prefix", "frozen_check", "decisions_file", "in_flight_note"):
        if cfg.get(key):
            cfg[key] = os.path.expanduser(cfg[key])
    return cfg
