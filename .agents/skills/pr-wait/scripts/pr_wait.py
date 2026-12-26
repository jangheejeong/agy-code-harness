#!/usr/bin/env python3
"""Wait for something new on one pull request without spending model tokens.

Polls GitHub with `gh api` every few minutes and stays silent while nothing
changes. Exits with a short JSON report as soon as a comment, review, failed
check, or merge/close shows up, so the session that started it in the
background is woken up only when there is work to do.

While a review check-run (default name `review`) is queued or in progress on the
head commit, changes are held back and reported together once it finishes, or
after `--max-hold-minutes`. Merge or close is reported right away.

With `--approver` (repeatable) the wait also ends with `approved` once every
named account has approved the head commit, even if that is already true at the
start; the same hold applies. Only reviews on the head commit count, so a new
commit voids earlier approvals. GitHub does not let the PR author approve, so a
`COMMENTED` review by the author counts by the `판정:` on its first line: it
approves only when `APPROVE` (after an optional ✅) directly follows and nothing
but `(` or `*` comes next. An `approved` report lists every check that is failing
at that moment, not only new ones. `activity` and `max_hours` reports list who has
not approved yet in `waiting_for`.

Exit codes: 0 reported (change, approval, merge, timeout, or stop), 2 GitHub kept failing,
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
from typing import Dict, List, Optional, Sequence

STATE_DIR = Path.home() / ".gemini" / "config" / "pr-wait"
MAX_CONSECUTIVE_ERRORS = 3
POLL_ERRORS = (subprocess.SubprocessError, json.JSONDecodeError, KeyError, OSError)
FAILED_CONCLUSIONS = {"failure", "timed_out", "cancelled", "action_required"}
RUNNING_STATUSES = {"queued", "in_progress"}
DEFAULT_HOLD_CHECKS = ("review",)
DEFAULT_MAX_HOLD_MINUTES = 40.0
VERDICT_MARKER = "판정:"
# Text after the marker: "APPROVE 아님" or "NOT APPROVED" must not pass.
APPROVING_VERDICT = re.compile(r"\s*(?:✅\s*)?APPROVE\s*(?:$|\(|\*)")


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


def fetch_check_runs(repo: str, head: str, env: Dict[str, str]) -> List[Dict[str, object]]:
    runs = gh_json("repos/{}/commits/{}/check-runs?per_page=100".format(repo, head), env)
    if isinstance(runs, dict):
        return runs.get("check_runs", [])
    return [run for page in runs for run in page.get("check_runs", [])]


def login_of(item: Dict[str, object]) -> str:
    return (item.get("user") or {}).get("login", "")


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
            "author": login_of(pull),
            "reviews": [],
            "failed_checks": [],
            "failed_check_ids": {},
            "running_checks": [],
        }
    # Read check-runs before comments: a run seen as finished has already posted its reviews.
    check_runs = fetch_check_runs(repo, head, env)
    events = {}
    reviews = []
    for kind, path in (
        ("inline", "repos/{}/pulls/{}/comments?per_page=100".format(repo, pr)),
        ("comment", "repos/{}/issues/{}/comments?per_page=100".format(repo, pr)),
        ("review", "repos/{}/pulls/{}/reviews?per_page=100".format(repo, pr)),
    ):
        for item in gh_json(path, env):
            if kind == "review":
                if item.get("state") == "PENDING":
                    continue  # an unsubmitted draft review of the token owner
                reviews.append(item)
            key = "{}:{}".format(kind, item["id"])
            entry = {
                "kind": kind,
                "id": item["id"],
                "author": login_of(item),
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
        "author": login_of(pull),
        "reviews": reviews,
        "failed_checks": sorted(failed_ids),
        "failed_check_ids": failed_ids,
        "running_checks": sorted(
            {run["name"] for run in check_runs if run.get("status") in RUNNING_STATUSES}
        ),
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


def review_verdict(review: Dict[str, object], pr_author: str) -> Optional[bool]:
    """True if the review approves, False if it does not, None if it gives no verdict."""
    state = review.get("state")
    if state == "APPROVED":
        return True
    if state in ("CHANGES_REQUESTED", "DISMISSED"):
        return False
    if state == "COMMENTED" and login_of(review).lower() == pr_author.lower():
        return body_verdict(review.get("body") or "")
    return None


def body_verdict(body: str) -> Optional[bool]:
    """Read the verdict line a PR author writes instead of approving."""
    first_line = body.strip().partition("\n")[0]
    _, marker, verdict = first_line.partition(VERDICT_MARKER)
    return bool(APPROVING_VERDICT.match(verdict)) if marker else None


def pending_approvers(snapshot: Dict[str, object], approvers: Sequence[str]) -> List[str]:
    """Return the approvers whose latest verdict on the head commit is not an approval."""
    latest = {}
    for review in sorted(snapshot.get("reviews", []), key=lambda item: item.get("submitted_at") or ""):
        if review.get("commit_id") != snapshot["head"]:
            continue
        verdict = review_verdict(review, snapshot.get("author", ""))
        if verdict is not None:
            latest[login_of(review).lower()] = verdict
    return [name for name in approvers if not latest.get(name.lower())]


def waiting_field(snapshot: Dict[str, object], approvers: Sequence[str]) -> Dict[str, List[str]]:
    """The `waiting_for` part of a report; empty without `--approver`."""
    if not approvers:
        return {}
    return {"waiting_for": pending_approvers(snapshot, approvers)}


def describe_update(
    before: Dict[str, object], after: Dict[str, object], approvers: Sequence[str]
) -> Optional[Dict[str, object]]:
    """Return the report that should end the wait, or None to keep waiting."""
    change = describe_change(before, after)
    if not approvers or after["state"] != "open":
        return change
    waiting = pending_approvers(after, approvers)
    if not waiting:
        arrived = change or {}
        return {
            "reason": "approved",
            "events": arrived.get("events", []),
            "failed_checks": after["failed_checks"],
        }
    return None if change is None else dict(change, waiting_for=waiting)


def is_any_check_running(snapshot: Dict[str, object], names: Sequence[str]) -> bool:
    return not set(names).isdisjoint(snapshot.get("running_checks", []))


def is_held(
    change: Dict[str, object], snapshot: Dict[str, object], hold_checks: Sequence[str]
) -> bool:
    """A running review check holds a report back; merge and close are never held."""
    return change["reason"] not in ("merged", "closed") and is_any_check_running(
        snapshot, hold_checks
    )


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


def _persistable_state(snap: Dict[str, object]) -> Dict[str, object]:
    """Save only comparison metadata (never full review bodies)."""
    return {
        "state": snap.get("state"),
        "head": snap.get("head"),
        "events": snap.get("events", {}),
        "failed_checks": snap.get("failed_checks", []),
        "failed_check_ids": snap.get("failed_check_ids", {}),
    }


def save_state(repo: str, pr: int, snap: Dict[str, object]) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    path = state_path(repo, pr)
    fd, tmp = tempfile.mkstemp(prefix=".pr-wait-", dir=str(STATE_DIR))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(_persistable_state(snap), fh, ensure_ascii=False)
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
    hold_checks: Sequence[str] = DEFAULT_HOLD_CHECKS,
    max_hold_minutes: float = DEFAULT_MAX_HOLD_MINUTES,
    approvers: Sequence[str] = (),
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

    current = baseline
    compare_against = previous if previous is not None else baseline
    initial_change = describe_update(compare_against, current, approvers)
    if initial_change is not None and not is_held(initial_change, current, hold_checks):
        save_state(repo, pr, current)
        report(dict(initial_change, repo=repo, pr=pr, head=current["head"]))
        return 0
    if initial_change is None:
        save_state(repo, pr, current)
    else:
        # Held on initial check: keep `compare_against` as baseline so missed events stay visible.
        baseline = compare_against

    errors = 0
    hold_until = (
        min(deadline, time.monotonic() + max_hold_minutes * 60)
        if initial_change is not None
        else None
    )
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
        change = describe_update(baseline, current, approvers)
        if change is None:
            hold_until = None
            baseline = current
            save_state(repo, pr, baseline)
            continue
        if is_held(change, current, hold_checks):
            if hold_until is None:
                hold_until = min(deadline, time.monotonic() + max_hold_minutes * 60)
            if time.monotonic() < hold_until:
                continue
            change["held_timeout"] = True
        if current["state"] != "open":
            clear_state(repo, pr)
        else:
            save_state(repo, pr, current)
        report(dict(change, repo=repo, pr=pr, head=current["head"]))
        return 0
    save_state(repo, pr, baseline)
    report(dict(waiting_field(current, approvers), reason="max_hours", repo=repo, pr=pr))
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
    parser.add_argument(
        "--approver",
        action="append",
        default=[],
        metavar="LOGIN",
        help="end the wait once every one of these approved the head commit; repeatable",
    )
    holding = parser.add_mutually_exclusive_group()
    holding.add_argument(
        "--hold-while-running",
        action="append",
        metavar="NAME",
        help="check-run to wait for before reporting; repeatable (default: review)",
    )
    holding.add_argument(
        "--no-hold",
        action="store_const",
        const=[],
        dest="hold_while_running",
        help="report changes without waiting for any check-run",
    )
    parser.add_argument("--max-hold-minutes", type=float, default=DEFAULT_MAX_HOLD_MINUTES)
    args = parser.parse_args(argv)
    if args.pr < 1 or args.interval < 1 or args.max_hours <= 0 or args.max_hold_minutes <= 0:
        parser.error("--pr and --interval must be >= 1, --max-hours and --max-hold-minutes > 0")
    hold_checks = args.hold_while_running
    if hold_checks is None:
        hold_checks = DEFAULT_HOLD_CHECKS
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
        return watch(
            args.repo,
            args.pr,
            args.interval,
            args.max_hours,
            env,
            resume=args.resume,
            hold_checks=hold_checks,
            max_hold_minutes=args.max_hold_minutes,
            approvers=args.approver,
        )
    finally:
        lock.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
