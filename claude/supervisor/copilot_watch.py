#!/usr/bin/env python3
"""Report Copilot review comments on your open PRs that haven't been seen yet.

Usage: python3 -I copilot_watch.py [--init | --ack KEY... | --ack-all]

Prints one block per Copilot line comment and review summary that hasn't been handled yet, each tagged with its
[key]. A new item goes to "pending", not "seen": it is printed again on every run (marked "still pending") until it
is acked with --ack KEY (or --ack-all), so a session that dies mid-handling can't lose it. Ack an item only after
acting on it (fix sent, thread replied, or the human told). Prints "NONE" when nothing is pending. --init marks
everything that exists now as seen, without printing it. State: ~/.cache/review-watch/seen.json, pending.json.
"""

import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import supervisor_config  # noqa: E402

CFG = supervisor_config.load()
REPO = CFG["repo"]
AUTHOR = CFG["author"]
STATE = os.path.expanduser("~/.cache/review-watch/seen.json")
PENDING = os.path.expanduser("~/.cache/review-watch/pending.json")


def gh(*args):
    # GitHub sometimes fails or hangs on one call; retry before giving up.
    for attempt in range(3):
        try:
            out = subprocess.run(["gh", *args], check=True, capture_output=True, text=True, timeout=60).stdout
            return json.loads(out) if out.strip() else []
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))


def is_copilot(user):
    return "copilot" in (user or {}).get("login", "").lower()


def load(path, default):
    return json.load(open(path)) if os.path.exists(path) else default


def save(seen, pending):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, "w") as f:
        json.dump(sorted(seen), f)
    with open(PENDING, "w") as f:
        json.dump(pending, f, indent=1)


def ack(argv, seen, pending):
    keys = list(pending) if "--ack-all" in argv else argv[argv.index("--ack") + 1:]
    unknown = [k for k in keys if k not in pending]
    for k in keys:
        if k in pending:
            seen.add(k)
            del pending[k]
    save(seen, pending)
    print(f"acked {len(keys) - len(unknown)}; still pending {len(pending)}")
    if unknown:
        print("WARN: not pending: " + ", ".join(unknown))
    return 0


def main(argv):
    init = "--init" in argv
    seen = set(load(STATE, []))
    pending = load(PENDING, {})
    if "--ack" in argv or "--ack-all" in argv:
        return ack(argv, seen, pending)
    still_pending = dict(pending)

    prs = gh("pr", "list", "--repo", REPO, "--author", AUTHOR, "--state", "open", "--json", "number,title,headRefOid")
    found = []
    failed = []
    for pr in prs:
        n = pr["number"]
        try:
            comments = gh("api", "--paginate", f"repos/{REPO}/pulls/{n}/comments")
            reviews = gh("api", "--paginate", f"repos/{REPO}/pulls/{n}/reviews")
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            failed.append(n)  # nothing marked seen for this PR, so the next run picks it up
            continue
        for c in comments:
            key = f"c{c['id']}"
            if is_copilot(c.get("user")) and key not in seen and key not in pending:
                pending[key] = (f"#{n} line comment {c['path']}:{c.get('line') or c.get('original_line')} "
                                f"{c['html_url']}\n  {c['body'].strip()[:1200]}")
        for r in reviews:
            key = f"r{r['id']}"
            if is_copilot(r.get("user")) and key not in seen and key not in pending:
                head = "current head" if r.get("commit_id") == pr["headRefOid"] else "older commit"
                verdict = next((l.lstrip("# ").strip() for l in (r.get("body") or "").splitlines()
                                if l.startswith("###")), "no verdict")
                pending[key] = (f"#{n} review on {r.get('commit_id', '')[:9]} ({head}): {verdict} {r.get('html_url', '')}")

    if init:
        seen.update(pending)
        pending = {}
        save(seen, pending)
        print(f"initialized: {len(seen)} items marked seen across {len(prs)} open PRs")
    else:
        save(seen, pending)
        for key, text in pending.items():
            again = " (still pending)" if key in still_pending else ""
            found.append(f"[{key}]{again} {text}")
        print("\n".join(found) if found else "NONE")
        if found:
            print(f"Ack each after handling: python3 {__file__} --ack KEY ...")
        if failed:
            print("WARN: GitHub failed for " + ", ".join(f"#{n}" for n in failed) + "; checked again next run")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
