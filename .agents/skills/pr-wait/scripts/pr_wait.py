#!/usr/bin/env python3
"""Wait for something new on one pull request without spending model tokens.

Polls GitHub with `gh api` every few minutes and stays silent while nothing
changes. Exits with a short JSON report as soon as a comment, review, failed
check, or merge/close shows up, so the session that started it in the
background is woken up only when there is work to do.

Exit codes: 0 reported (change, merge, timeout, or stop), 2 GitHub kept failing,
3 already watching this PR.
"""

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

STATE_DIR = Path.home() / ".gemini" / "config" / "pr-wait"
MAX_CONSECUTIVE_ERRORS = 3
POLL_ERRORS = (subprocess.SubprocessError, json.JSONDecodeError, KeyError, OSError)
FAILED_CONCLUSIONS = {"failure", "timed_out", "cancelled", "action_required"}


def gh_json(path: str, env: Dict[str, str]) -> object:
    """Return the parsed JSON of one paginated `gh api` GET."""
    output = subprocess.run(
        ["gh", "api", "--paginate", "--slurp", path],
        check=True,
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    ).stdout
    pages = json.loads(output)
    if pages and isinstance(pages[0], list):
        return [item for page in pages for item in page]
    return pages[0] if len(pages) == 1 else pages


def take_snapshot(repo: str, pr: int, env: Dict[str, str]) -> Dict[str, object]:
    """Collect what can change on the PR, keyed so two snapshots can be diffed."""
    pull = gh_json("repos/{}/pulls/{}".format(repo, pr), env)
    head = pull["head"]["sha"]
    state = "merged" if pull.get("merged") else pull["state"]
    if state != "open":
        return {"state": state, "head": head, "events": {}, "failed_checks": []}
    events = {}
    for kind, path in (
        ("inline", "repos/{}/pulls/{}/comments?per_page=100".format(repo, pr)),
        ("comment", "repos/{}/issues/{}/comments?per_page=100".format(repo, pr)),
        ("review", "repos/{}/pulls/{}/reviews?per_page=100".format(repo, pr)),
    ):
        for item in gh_json(path, env):
            if kind == "review" and item.get("state") == "PENDING":
                continue  # an unsubmitted draft review of the token owner
            key = "{}:{}".format(kind, item["id"])
            events[key] = {
                "kind": kind,
                "id": item["id"],
                "author": (item.get("user") or {}).get("login", ""),
                "version": item.get("updated_at") or item.get("submitted_at") or "",
                "path": item.get("path"),
                "state": item.get("state"),
            }
    runs = gh_json("repos/{}/commits/{}/check-runs?per_page=100".format(repo, head), env)
    check_runs = runs.get("check_runs", []) if isinstance(runs, dict) else [
        run for page in runs for run in page.get("check_runs", [])
    ]
    failed = {
        run["name"] for run in check_runs if run.get("conclusion") in FAILED_CONCLUSIONS
    }
    status = gh_json("repos/{}/commits/{}/status?per_page=100".format(repo, head), env)
    for page in status if isinstance(status, list) else [status]:
        failed.update(
            item["context"]
            for item in page.get("statuses", [])
            if item.get("state") in ("failure", "error")
        )
    return {
        "state": state,
        "head": head,
        "events": events,
        "failed_checks": sorted(failed),
    }


def _event_signature(event: Dict[str, object]) -> tuple:
    """Reviews have no `updated_at`; a dismissal only changes `state`."""
    return (event.get("version"), event.get("state"))


def describe_change(before: Dict[str, object], after: Dict[str, object]) -> Optional[Dict[str, object]]:
    """Return what is new in `after`, or None when nothing a reviewer did changed."""
    if after["state"] != "open":
        return {"reason": after["state"]}
    new_events = [
        event
        for key, event in after["events"].items()
        if _event_signature(before["events"].get(key, {})) != _event_signature(event)
    ]
    # A new head reruns the checks, so a check failing again under the same name is new.
    known_failures = set(before["failed_checks"]) if after["head"] == before["head"] else set()
    new_failures = sorted(set(after["failed_checks"]) - known_failures)
    if not new_events and not new_failures:
        return None
    return {"reason": "activity", "events": new_events, "failed_checks": new_failures}


def lock_path(repo: str, pr: int) -> Path:
    return STATE_DIR / "{}__{}.pid".format(repo.replace("/", "__"), pr)


def claim_lock(repo: str, pr: int) -> Optional[Path]:
    """Write a pid file for this PR; return None if a live watcher already owns it.

    Two watchers starting in the same instant can both pass; that is rare enough
    to accept here."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    lock = lock_path(repo, pr)
    try:
        pid = int(lock.read_text().strip())
        if pid > 0:
            os.kill(pid, 0)
            return None
    except (FileNotFoundError, ValueError, ProcessLookupError, PermissionError):
        pass
    lock.write_text(str(os.getpid()))
    return lock


def gh_env(gh_user: Optional[str]) -> Dict[str, str]:
    """Environment for `gh`, switched to another logged-in account when asked."""
    env = dict(os.environ)
    if gh_user:
        token = subprocess.run(
            ["gh", "auth", "token", "-u", gh_user],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout.strip()
        if not token:
            raise OSError("empty gh token")
        env["GH_TOKEN"] = token
    return env


def error_report(error: BaseException) -> Dict[str, object]:
    """Name the failure; for `gh` add its exit code and first stderr line (never the token)."""
    payload = {"reason": "error", "detail": type(error).__name__}
    if isinstance(error, subprocess.CalledProcessError):
        lines = (error.stderr or "").strip().splitlines()
        payload.update(returncode=error.returncode, stderr=lines[0][:200] if lines else "")
    return payload


def report(payload: Dict[str, object]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def watch(repo: str, pr: int, interval: int, max_hours: float, env: Dict[str, str]) -> int:
    deadline = time.monotonic() + max_hours * 3600
    baseline = None
    for attempt in range(MAX_CONSECUTIVE_ERRORS):
        try:
            baseline = take_snapshot(repo, pr, env)
            break
        except POLL_ERRORS as error:
            if attempt + 1 == MAX_CONSECUTIVE_ERRORS:
                report(error_report(error))
                return 2
            time.sleep(min(interval, 30))
    if baseline["state"] != "open":
        report({"reason": baseline["state"], "repo": repo, "pr": pr})
        return 0
    errors = 0
    while time.monotonic() < deadline:
        time.sleep(interval)
        try:
            current = take_snapshot(repo, pr, env)
        except POLL_ERRORS as error:
            errors += 1
            if errors >= MAX_CONSECUTIVE_ERRORS:
                report(error_report(error))
                return 2
            continue
        errors = 0
        change = describe_change(baseline, current)
        if change is not None:
            report(dict(change, repo=repo, pr=pr, head=current["head"]))
            return 0
    report({"reason": "max_hours", "repo": repo, "pr": pr})
    return 0


def _stop_on_sigterm(*_: object) -> None:
    report({"reason": "terminated"})
    sys.exit(0)


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="owner/name")
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--interval", type=int, default=300, help="seconds between polls")
    parser.add_argument("--max-hours", type=float, default=24.0)
    parser.add_argument("--gh-user", help="logged-in gh account to use for this repo")
    args = parser.parse_args(argv)
    if args.pr < 1 or args.interval < 1 or args.max_hours <= 0:
        parser.error("--pr and --interval must be >= 1 and --max-hours > 0")
    parts = args.repo.split("/")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", args.repo) or any(
        part in (".", "..") for part in parts
    ):
        parser.error("--repo must be owner/name")

    # Stopping the background task sends SIGTERM; exit normally so `finally` removes the lock.
    signal.signal(signal.SIGTERM, _stop_on_sigterm)
    lock = claim_lock(args.repo, args.pr)
    if lock is None:
        try:
            owner = lock_path(args.repo, args.pr).read_text().strip()
        except OSError:
            owner = ""
        report({"reason": "already_watching", "repo": args.repo, "pr": args.pr, "pid": owner})
        return 3
    try:
        try:
            env = gh_env(args.gh_user)
        except POLL_ERRORS as error:
            report(error_report(error))
            return 2
        return watch(args.repo, args.pr, args.interval, args.max_hours, env)
    finally:
        lock.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
