#!/usr/bin/env python3
"""Live state of every coding-agent worktree, read from git and GitHub, never from agent messages.

Usage: python3 -I crew_state.py [--no-pr]

An agent's "staged, not committed" message or an idle notice is a wake event, not current state (firstmate's rule).
Run this instead of trusting them. One row per agent worktree (config: worktree_prefix):
  branch · head · vs upstream (ahead/behind, or "no upstream") · staged / unstaged / untracked counts ·
  in progress (merge, rebase, cherry-pick: conflicted files shown) · stash entries for the branch ·
  frozen-test check · open PR (number, draft, review decision, merge state) unless --no-pr.
Read-only: git status/rev-list/stash list, gh pr list, frozen-check.sh.
"""

import json
import os
import re
import subprocess
import sys

HOME = os.path.expanduser("~")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import supervisor_config  # noqa: E402

CFG = supervisor_config.load()
MAIN = CFG["main_checkout"]
FROZEN_CHECK = CFG.get("frozen_check") or ""
REPO = CFG["repo"]


def run(*cmd, cwd=None, timeout=60):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except subprocess.TimeoutExpired:
        return 124, "", "timed out"


def git(root, *args):
    return run("git", "-C", root, *args)[1]


def agent_worktrees():
    out = git(MAIN, "worktree", "list", "--porcelain")
    trees, path = [], None
    for line in out.splitlines():
        if line.startswith("worktree "):
            path = line.split(" ", 1)[1]
            if re.match(re.escape(CFG["worktree_prefix"]) + r"[^/]+$", path):
                trees.append(path)
    return trees


def in_progress(root):
    gitdir = git(root, "rev-parse", "--git-dir")
    gitdir = gitdir if os.path.isabs(gitdir) else os.path.join(root, gitdir)
    states = [label for marker, label in (("MERGE_HEAD", "MERGE"), ("rebase-merge", "REBASE"),
                                          ("rebase-apply", "REBASE"), ("CHERRY_PICK_HEAD", "CHERRY-PICK"))
              if os.path.exists(os.path.join(gitdir, marker))]
    if not states:
        return ""
    conflicted = git(root, "diff", "--name-only", "--diff-filter=U").splitlines()
    return states[0] + (f" ({len(conflicted)} conflicted: {', '.join(conflicted[:3])})" if conflicted else "")


def status_counts(root):
    staged = unstaged = untracked = 0
    for line in git(root, "status", "--porcelain").splitlines():
        x, y = line[:1], line[1:2]
        if line.startswith("??"):
            untracked += 1
            continue
        staged += x not in (" ", "?")
        unstaged += y not in (" ", "?")
    return staged, unstaged, untracked


def upstream_state(root, branch):
    if not branch:
        return "detached"
    code, up, _ = run("git", "-C", root, "rev-parse", "--abbrev-ref", f"{branch}@{{upstream}}")
    if code != 0:
        # Pushed under another name (local "split/x" -> origin/me/feature)? Match by commit.
        same = [r.strip() for r in git(root, "branch", "-r", "--points-at", "HEAD").splitlines() if "->" not in r]
        if same:
            return f"= {same[0]} (pushed under that name, no upstream set)"
        return "no upstream; HEAD is on no origin branch (not pushed)"
    counts = git(root, "rev-list", "--left-right", "--count", f"{up}...HEAD").split()
    behind, ahead = (counts + ["?", "?"])[:2]
    if ahead == "0" and behind == "0":
        return f"= {up}"
    return f"{up}: +{ahead} unpushed / -{behind} behind"


def frozen(root):
    if not os.path.exists(FROZEN_CHECK):
        return "n/a"
    code, out, _ = run(FROZEN_CHECK, root)
    if "All frozen tests unchanged" in out:
        return "ok"
    if "no frozen" in out.lower() or not out:
        return "none"
    bad = [l for l in out.splitlines() if not l.startswith("ok")]
    return "CHANGED: " + "; ".join(bad[:2])


def prs_by_branch():
    code, out, err = run("gh", "pr", "list", "--repo", REPO, "--state", "open", "--limit", "100", "--json",
                         "number,headRefName,isDraft,reviewDecision,mergeStateStatus,baseRefName")
    if code != 0:
        return None
    return {p["headRefName"]: p for p in json.loads(out or "[]")}


def main(argv):
    prs = None if "--no-pr" in argv else prs_by_branch()
    rows = []
    for root in agent_worktrees():
        branch = git(root, "branch", "--show-current")
        head = git(root, "log", "-1", "--format=%h %s")[:70]
        staged, unstaged, untracked = status_counts(root)
        stashes = len([l for l in git(root, "stash", "list").splitlines() if branch and f"on {branch}:" in l])
        row = {
            "worktree": os.path.basename(root),
            "branch": branch or "(detached)",
            "head": head,
            "upstream": upstream_state(root, branch),
            "files": f"staged {staged} / unstaged {unstaged} / untracked {untracked}",
            "in_progress": in_progress(root) or "-",
            "stash": stashes,
            "frozen": frozen(root),
        }
        if prs is not None:
            remote = re.sub(r"^= origin/(\S+).*$", r"\1", row["upstream"])
            pr = prs.get(branch) or prs.get(remote)
            row["pr"] = (f"#{pr['number']}{' draft' if pr['isDraft'] else ''} → {pr['baseRefName']} · "
                         f"{pr['reviewDecision'] or 'no decision'} · {pr['mergeStateStatus']}") if pr else "no open PR"
        rows.append(row)
    for r in rows:
        flag = "⚠ " if (r["in_progress"] != "-" or r["frozen"].startswith("CHANGED")) else ""
        print(f"{flag}{r['worktree']}  [{r['branch']}]  {r['head']}")
        print(f"    upstream: {r['upstream']}")
        print(f"    files: {r['files']} · in progress: {r['in_progress']} · stash: {r['stash']} · frozen: {r['frozen']}")
        if "pr" in r:
            print(f"    PR: {r['pr']}")
    if prs is None and "--no-pr" not in argv:
        print("WARN: GitHub unavailable; PR column skipped")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
