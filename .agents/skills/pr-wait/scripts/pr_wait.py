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
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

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


def _body_hash(item: Dict[str, object]) -> str:
    body = item.get("body")
    if not isinstance(body, str):
        return ""
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def take_snapshot(repo: str, pr: int, env: Dict[str, str]) -> Dict[str, object]:
    """Collect what can change on the PR, keyed so two snapshots can be diffed."""
    pull = gh_json("repos/{}/pulls/{}".format(repo, pr), env)
    head = pull["head"]["sha"]
    state = "merged" if pull.get("merged") else pull["state"]
    if state != "open":
        return {
            "state": state,
            "head": head,
            "events": {},
            "failed_checks": [],
            "failed_check_ids": {},
        }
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
            entry = {
                "kind": kind,
                "id": item["id"],
                "author": (item.get("user") or {}).get("login", ""),
                "version": item.get("updated_at") or item.get("submitted_at") or "",
                "path": item.get("path"),
                "state": item.get("state"),
            }
            if kind == "review":
                entry["body_hash"] = _body_hash(item)
            events[key] = entry

    failed_ids: Dict[str, List[str]] = {}

    def record_failure(name: str, item_id: object) -> None:
        ids = failed_ids.setdefault(name, [])
        token = str(item_id) if item_id is not None else ""
        if token and token not in ids:
            ids.append(token)

    runs = gh_json("repos/{}/commits/{}/check-runs?per_page=100".format(repo, head), env)
    check_runs = runs.get("check_runs", []) if isinstance(runs, dict) else [
        run for page in runs for run in page.get("check_runs", [])
    ]
    for run in check_runs:
        if run.get("conclusion") in FAILED_CONCLUSIONS:
            record_failure(run["name"], run.get("id"))

    status = gh_json("repos/{}/commits/{}/status?per_page=100".format(repo, head), env)
    for page in status if isinstance(status, list) else [status]:
        for item in page.get("statuses", []):
            if item.get("state") in ("failure", "error"):
                record_failure(item["context"], item.get("id"))

    for name in failed_ids:
        failed_ids[name].sort()

    return {
        "state": state,
        "head": head,
        "events": events,
        "failed_checks": sorted(failed_ids),
        "failed_check_ids": failed_ids,
    }


def _event_signature(event: Dict[str, object]) -> tuple:
    """Reviews have no `updated_at`; a dismissal changes `state`, and a body edit changes `body_hash`."""
    return (event.get("version"), event.get("state"), event.get("body_hash"))


def _public_event(event: Dict[str, object]) -> Dict[str, object]:
    """Strip internal comparison fields (such as `body_hash`) before reporting."""
    return {k: v for k, v in event.items() if k != "body_hash"}


def _new_failed_checks(before: Dict[str, object], after: Dict[str, object]) -> List[str]:
    if after["head"] != before["head"]:
        return sorted(set(after.get("failed_checks", [])))
    before_ids = before.get("failed_check_ids") or {}
    after_ids = after.get("failed_check_ids") or {}
    before_names = set(before.get("failed_checks", []))
    newly_failed = set()
    for name in after.get("failed_checks", []):
        if name not in before_names:
            newly_failed.add(name)
            continue
        prev = set(before_ids.get(name, []))
        curr = set(after_ids.get(name, []))
        if curr - prev:
            newly_failed.add(name)
    return sorted(newly_failed)


def describe_change(before: Dict[str, object], after: Dict[str, object]) -> Optional[Dict[str, object]]:
    """Return what is new in `after`, or None when nothing a reviewer did changed."""
    if after["state"] != "open":
        return {"reason": after["state"]}
    new_events = [
        _public_event(event)
        for key, event in after["events"].items()
        if _event_signature(before["events"].get(key, {})) != _event_signature(event)
    ]
    new_failures = _new_failed_checks(before, after)
    if not new_events and not new_failures:
        return None
    return {"reason": "activity", "events": new_events, "failed_checks": new_failures}


def lock_path(repo: str, pr: int) -> Path:
    return STATE_DIR / "{}__{}.pid".format(repo.replace("/", "__"), pr)


def state_path(repo: str, pr: int) -> Path:
    return STATE_DIR / "{}__{}.state.json".format(repo.replace("/", "__"), pr)


def load_saved_state(repo: str, pr: int) -> Optional[Dict[str, object]]:
    path = state_path(repo, pr)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "events" in data and "state" in data:
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return None


def save_state(repo: str, pr: int, snap: Dict[str, object]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    path = state_path(repo, pr)
    fd, tmp = tempfile.mkstemp(prefix=".pr-wait-", dir=str(STATE_DIR))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(snap, fh, ensure_ascii=False)
        os.replace(tmp, str(path))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def clear_state(repo: str, pr: int) -> None:
    try:
        state_path(repo, pr).unlink(missing_ok=True)
    except OSError:
        pass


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
        env.pop("GITHUB_TOKEN", None)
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


def watch(
    repo: str,
    pr: int,
    interval: int,
    max_hours: float,
    env: Dict[str, str],
    resume: bool = False,
) -> int:
    deadline = time.monotonic() + max_hours * 3600
    previous = load_saved_state(repo, pr) if resume else None
    baseline = None
    for attempt in range(MAX_CONSECUTIVE_ERRORS):
        try:
            baseline = take_snapshot(repo, pr, env)
            break
        except POLL_ERRORS as error:
            if attempt + 1 == MAX_CONSECUTIVE_ERRORS:
                report(error_report(error))
                return 2
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                report({"reason": "max_hours", "repo": repo, "pr": pr})
                return 0
            time.sleep(min(interval, 30, remaining))
    if baseline["state"] != "open":
        clear_state(repo, pr)
        report({"reason": baseline["state"], "repo": repo, "pr": pr})
        return 0
    if previous is not None:
        missed = describe_change(previous, baseline)
        if missed is not None:
            save_state(repo, pr, baseline)
            report(dict(missed, repo=repo, pr=pr, head=baseline["head"]))
            return 0
    save_state(repo, pr, baseline)
    errors = 0
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(interval, remaining))
        if time.monotonic() >= deadline:
            break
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
            if current["state"] != "open":
                clear_state(repo, pr)
            else:
                save_state(repo, pr, current)
            report(dict(change, repo=repo, pr=pr, head=current["head"]))
            return 0
        baseline = current
        save_state(repo, pr, baseline)
    save_state(repo, pr, baseline)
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
    parser.add_argument(
        "--resume",
        action="store_true",
        help="compare first snapshot against last saved state to catch events missed during restart",
    )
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
        return watch(args.repo, args.pr, args.interval, args.max_hours, env, resume=args.resume)
    finally:
        lock.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
