#!/usr/bin/env python3
"""Start-of-session digest for the doc session: live state first, memory second (firstmate: "a restart must be a
non-event because durable state, not conversation memory, is authoritative").

Usage: python3 -I session_digest.py
Runs as the doc session's SessionStart hook; its output lands in the new session's context. Read-only.
Sections: open decisions · your open PRs · agent worktrees (crew_state.py) · Copilot items
still pending · in-flight note (first lines) · reminders that a script can't check (timers).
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
TOOLS = os.path.dirname(os.path.abspath(__file__))
DECISIONS = CFG.get("decisions_file") or ""
IN_FLIGHT = CFG.get("in_flight_note") or ""
PENDING = os.path.join(HOME, ".cache/copilot-watch/pending.json")
REPO = CFG["repo"]


def run(*cmd, timeout=90):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.stdout.strip() or p.stderr.strip()
    except subprocess.TimeoutExpired:
        return "(timed out)"


def open_decisions():
    if not os.path.exists(DECISIONS):
        return ["(no decisions-open.md)"]
    rows = []
    for line in open(DECISIONS):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 5 and re.match(r"D\d+", cells[0]) and cells[4] == "open":
            rows.append(f"{cells[0]} ({cells[1]}): {cells[2][:150]}")
    return rows or ["none"]


def prs():
    out = run("gh", "pr", "list", "--repo", REPO, "--author", CFG["author"], "--state", "open", "--json",
              "number,title,isDraft,reviewDecision,mergeStateStatus,baseRefName")
    try:
        items = json.loads(out)
    except json.JSONDecodeError:
        return [f"(GitHub unavailable: {out[:120]})"]
    return [f"#{p['number']}{' draft' if p['isDraft'] else ''} → {p['baseRefName']} · {p['reviewDecision'] or '-'} · "
            f"{p['mergeStateStatus']} · {p['title'][:60]}" for p in items] or ["none"]


def pending_copilot():
    if not os.path.exists(PENDING):
        return "0"
    items = json.load(open(PENDING))
    return f"{len(items)} ({', '.join(list(items)[:6])})" if items else "0"


def in_flight_head(n=12):
    if not os.path.exists(IN_FLIGHT):
        return ["(no in-flight note)"]
    body = open(IN_FLIGHT).read().split("---", 2)[-1].strip().splitlines()
    return body[:n]


def main():
    # Tools that spawn headless Claude sessions in the main checkout (e.g. backpass via acpx) set this to skip the digest.
    if os.environ.get("SUPERVISOR_DIGEST_OFF"):
        return 0
    # The main checkout's local settings also apply in the agents' linked worktrees; the digest is for the doc session only.
    try:
        cwd = json.load(sys.stdin).get("cwd") or os.getcwd()
    except Exception:
        cwd = os.getcwd()
    if os.path.realpath(cwd) != os.path.realpath(CFG["main_checkout"]):
        return 0
    print("## Session digest (live state; trust this over memory)")
    print("\n### Open decisions")
    for r in open_decisions():
        print(f"- {r}")
    print("\n### Your open PRs")
    for r in prs():
        print(f"- {r}")
    print("\n### Agent worktrees (crew_state.py)")
    print(run("python3", "-I", os.path.join(TOOLS, "crew_state.py"), "--no-pr", timeout=120))
    print(f"\n### Copilot items still pending (not acked): {pending_copilot()}")
    print("\n### In-flight note (first lines)")
    for line in in_flight_head():
        print(line)
    print("\n### Check by hand (no script can see these)")
    print("- CronList: Copilot watch, merge watch and the daily check-in timers are session-only; re-create any missing.")
    print("- ListAgents: which coding-agent sessions are alive.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
