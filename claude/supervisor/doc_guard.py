#!/usr/bin/env python3
"""PreToolUse guard for the doc session's Bash tool (the session that supervises the coding agents).

Two seatbelts, adapted from the firstmate agent distro:

1. Hands off the agents' checkouts. Refuses git commands that change a coding agent's working tree, index or
   current branch: checkout, switch, reset, stash, clean, restore, rebase, merge, cherry-pick, revert, am, when
   they run inside an agent worktree (config: worktree_prefix), by cwd, `cd`, or `git -C`. Committing, pushing, adding and
   read-only git are fine: that's the doc session's job. Use a temp worktree of your own for merges.
2. Safe cleanup. Refuses `git worktree remove` on an agent worktree, and `git branch -D/-d` of a branch an agent
   worktree has checked out, unless that worktree is clean: nothing staged, unstaged or untracked, no merge or
   rebase in progress, no stash entries for its branch, and nothing committed that isn't on its upstream.

Override for one command, only with the human's OK: put `# doc-guard: allow` in the command.
Reads the hook JSON on stdin. Prints a deny decision, or nothing to allow. Fails open on its own errors.
"""

import json
import os
import re
import shlex
import subprocess
import sys

HOME = os.path.expanduser("~")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import supervisor_config  # noqa: E402

CFG = supervisor_config.load()
AGENT_WORKTREE = re.compile(r"^" + re.escape(CFG["worktree_prefix"]) + r"[^/]+$")
TREE_CHANGING = {"checkout", "switch", "reset", "stash", "clean", "restore", "rebase", "merge",
                 "cherry-pick", "revert", "am"}
OVERRIDE = "# doc-guard: allow"


def deny(reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": f"Blocked by the doc-session guard: {reason} "
                                    f"Override only with the human's OK: add '{OVERRIDE}' to the command."}}))
    sys.exit(0)


def agent_root(path):
    """The agent worktree a path sits in, or None."""
    path = os.path.realpath(os.path.expanduser(path))
    home = os.path.realpath(HOME)
    rel = os.path.relpath(path, home)
    if rel.startswith(".."):
        return None
    top = os.path.join(HOME, rel.split(os.sep)[0])
    return top if AGENT_WORKTREE.match(top) and os.path.isdir(top) else None


def segments(command):
    """Split a shell line on ;, &&, ||, | and newlines, keeping each piece's words."""
    for piece in re.split(r"&&|\|\||[;|\n]", command):
        try:
            words = shlex.split(piece, comments=True)
        except ValueError:
            words = piece.split()
        if words:
            yield words


def git(root, *args):
    return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, timeout=20)


def dirty_reasons(root):
    reasons = []
    status = git(root, "status", "--porcelain").stdout.strip()
    if status:
        reasons.append(f"{len(status.splitlines())} changed or untracked files")
    gitdir = git(root, "rev-parse", "--git-dir").stdout.strip()
    gitdir = gitdir if os.path.isabs(gitdir) else os.path.join(root, gitdir)
    for marker, label in (("MERGE_HEAD", "a merge in progress"), ("rebase-merge", "a rebase in progress"),
                          ("rebase-apply", "a rebase in progress"), ("CHERRY_PICK_HEAD", "a cherry-pick in progress")):
        if os.path.exists(os.path.join(gitdir, marker)):
            reasons.append(label)
    branch = git(root, "branch", "--show-current").stdout.strip()
    if branch:
        stashes = git(root, "stash", "list").stdout
        if re.search(rf"\bon {re.escape(branch)}:", stashes):
            reasons.append(f"stash entries for {branch}")
        upstream = git(root, "rev-parse", "--abbrev-ref", f"{branch}@{{upstream}}")
        if upstream.returncode != 0:
            reasons.append(f"{branch} has no upstream, so its commits may exist only here")
        else:
            ahead = git(root, "rev-list", "--count", f"{upstream.stdout.strip()}..HEAD").stdout.strip()
            if ahead and ahead != "0":
                reasons.append(f"{ahead} commits not on {upstream.stdout.strip()}")
    return reasons


def worktree_for_branch(branch):
    out = git(CFG["main_checkout"], "worktree", "list", "--porcelain").stdout
    path = None
    for line in out.splitlines():
        if line.startswith("worktree "):
            path = line.split(" ", 1)[1]
        elif line == f"branch refs/heads/{branch}" and path and AGENT_WORKTREE.match(path):
            return path
    return None


def check(command, cwd):
    if OVERRIDE in command:
        return
    # Claude Code applies the main checkout's local settings to its linked worktrees too, so this hook also runs in the coding
    # agents' sessions. An agent working inside its own worktree is doing its job: only a session based elsewhere
    # (the supervisor session, in the main checkout) is kept out of an agent's checkout.
    own_root = agent_root(cwd)
    here = cwd
    for words in segments(command):
        if words[0] == "cd" and len(words) > 1:
            here = os.path.join(here, os.path.expanduser(words[1]))
            continue
        if words[0] != "git":
            continue
        target, rest = here, words[1:]
        while rest and rest[0] in ("-C", "-c"):
            if rest[0] == "-C" and len(rest) > 1:
                target = os.path.join(target, os.path.expanduser(rest[1]))
            rest = rest[2:]
        if not rest:
            continue
        sub, args = rest[0], rest[1:]
        root = agent_root(target)
        if root and own_root and os.path.realpath(root) == os.path.realpath(own_root):
            continue
        if sub in TREE_CHANGING and root:
            if sub == "stash" and args[:1] == ["list"]:
                continue
            deny(f"'git {sub}' would change the coding agent's checkout in {root}. "
                 "Ask the agent to do it, or use a temp worktree of your own (git worktree add <scratchpad>/wt-x <branch>).")
        if sub == "worktree" and args[:1] == ["remove"]:
            paths = [a for a in args[1:] if not a.startswith("-")]
            for p in paths:
                root = agent_root(os.path.join(target, os.path.expanduser(p)))
                if root:
                    reasons = dirty_reasons(root)
                    if reasons:
                        deny(f"{root} isn't safe to remove: " + "; ".join(reasons) + ".")
        if sub == "branch" and any(a in ("-D", "-d", "--delete") for a in args):
            for b in [a for a in args if not a.startswith("-")]:
                root = worktree_for_branch(b)
                if root:
                    deny(f"branch {b} is checked out in the agent worktree {root}. Remove the worktree first.")


def main():
    try:
        data = json.load(sys.stdin)
        command = (data.get("tool_input") or {}).get("command") or ""
        cwd = data.get("cwd") or os.getcwd()
        check(command, cwd)
    except SystemExit:
        raise
    except Exception:
        return 0  # fail open: a guard bug must not stop the session
    return 0


if __name__ == "__main__":
    sys.exit(main())
