# Supervisor tools

Tools for the **supervisor session**: the one Claude Code session that reviews, commits and pushes for a crew of
coding agents, each working in its own git worktree. Adapted from the firstmate agent distro. Nothing here is
project-specific: paths, repo and GitHub login come from one config file.

| File | What it does |
| --- | --- |
| `supervisor_config.py` | Loads `~/.config/agent-supervisor/config.json` (or `$AGENT_SUPERVISOR_CONFIG`). |
| `doc_guard.py` | PreToolUse hook (Bash). Keeps the supervisor out of the agents' checkouts (no checkout/switch/reset/stash/merge/... in another session's worktree), and only lets a worktree be removed when it's clean, pushed and has nothing in progress. |
| `crew_state.py` | Live state of every agent worktree from git and GitHub. Run it instead of trusting an agent's status message. |
| `session_digest.py` | SessionStart hook. Opens each supervisor session with open decisions, open PRs, crew state, pending review-bot items and the in-flight note. |
| `copilot_watch.py` | Lists unhandled Copilot comments on your open PRs. Items stay pending until you `--ack` them after acting, so a session that dies mid-handling loses nothing. |

## Setup

1. Write the config:

   ```json
   {
     "main_checkout": "~/myproject",
     "worktree_prefix": "~/myproject-",
     "repo": "owner/name",
     "author": "my-github-login",
     "frozen_check": "~/.claude/agent-guard/frozen-check.sh",
     "decisions_file": "~/agent-rules/decisions-open.md",
     "in_flight_note": "~/.claude/projects/<project>/memory/in-flight.md"
   }
   ```

2. Test the guard before wiring it in. Expect a deny for the first and nothing for the second:

   ```sh
   echo '{"tool_input":{"command":"git -C ~/myproject-a stash"},"cwd":"'$HOME'/myproject"}' | python3 -I doc_guard.py
   echo '{"tool_input":{"command":"git stash"},"cwd":"'$HOME'/myproject-a"}' | python3 -I doc_guard.py
   ```

3. Add the hooks to the main checkout's `.claude/settings.local.json` (back it up first):

   ```json
   {
     "hooks": {
       "PreToolUse": [
         { "matcher": "Bash", "hooks": [ { "type": "command", "command": "python3 -I ~/dotfiles/claude/supervisor/doc_guard.py", "timeout": 20 } ] }
       ],
       "SessionStart": [
         { "hooks": [ { "type": "command", "command": "python3 -I ~/dotfiles/claude/supervisor/session_digest.py", "timeout": 180 } ] }
       ]
     }
   }
   ```

4. Run `python3 -I copilot_watch.py --init` once, then call it on a timer from the supervisor session and ack each
   item after handling it.

## Gotchas

- **The main checkout's local settings also apply in its linked worktrees.** That's why the guard lets a session
  work freely inside its own worktree, and the digest only prints when the cwd is the main checkout.
- Tools that start headless Claude sessions in the main checkout (e.g. backpass through acpx) should set
  `SUPERVISOR_DIGEST_OFF=1`.
- Override the guard for one command, only with the human's OK, by adding `# doc-guard: allow` to the command.
