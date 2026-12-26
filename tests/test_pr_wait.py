import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "pr_wait", ROOT / ".agents/skills/pr-wait/scripts/pr_wait.py"
)
pr_wait = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pr_wait)


def snapshot(
    state="open",
    events=None,
    failed=(),
    failed_ids=None,
    running=(),
    author="owner",
    reviews=(),
    head="abc",
):
    if failed_ids is None:
        failed_ids = {name: [] for name in failed}
    return {
        "state": state,
        "head": head,
        "events": events or {},
        "author": author,
        "reviews": list(reviews),
        "failed_checks": list(failed),
        "failed_check_ids": failed_ids,
        "running_checks": list(running),
    }


def event(version):
    return {"kind": "inline", "id": 1, "author": "bot", "version": version}


class DescribeChangeTests(unittest.TestCase):
    def test_nothing_new_stays_silent(self):
        before = snapshot(events={"inline:1": event("t1")})
        self.assertIsNone(pr_wait.describe_change(before, before))

    def test_new_or_edited_comment_wakes_up(self):
        before = snapshot(events={"inline:1": event("t1")})
        edited = snapshot(events={"inline:1": event("t2")})
        added = snapshot(events={"inline:1": event("t1"), "inline:2": event("t1")})
        self.assertEqual(pr_wait.describe_change(before, edited)["reason"], "activity")
        self.assertEqual(len(pr_wait.describe_change(before, added)["events"]), 1)

    def test_new_failed_check_wakes_up_but_old_one_does_not(self):
        before = snapshot(failed=["lint"])
        self.assertIsNone(pr_wait.describe_change(before, snapshot(failed=["lint"])))
        change = pr_wait.describe_change(before, snapshot(failed=["lint", "test"]))
        self.assertEqual(change["failed_checks"], ["test"])

    def test_merge_or_close_ends_the_wait(self):
        self.assertEqual(
            pr_wait.describe_change(snapshot(), snapshot(state="merged")),
            {"reason": "merged"},
        )


class LockTests(unittest.TestCase):
    def test_second_live_watcher_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(pr_wait, "STATE_DIR", Path(tmp)):
                lock = pr_wait.claim_lock("o/r", 1)
                self.assertIsNotNone(lock)
                self.assertIsNone(pr_wait.claim_lock("o/r", 1))
                lock.write_text("999999999")
                self.assertIsNotNone(pr_wait.claim_lock("o/r", 1))


class GhJsonTests(unittest.TestCase):
    def run_with(self, stdout):
        completed = mock.Mock(stdout=stdout)
        with mock.patch.object(pr_wait.subprocess, "run", return_value=completed):
            return pr_wait.gh_json("x", {})

    def test_list_pages_are_flattened(self):
        self.assertEqual(self.run_with("[[1, 2], [3]]"), [1, 2, 3])
        self.assertEqual(self.run_with("[[]]"), [])

    def test_single_object_is_returned_as_is(self):
        self.assertEqual(self.run_with('[{"a": 1}]'), {"a": 1})


class WatchTests(unittest.TestCase):
    def test_three_failed_polls_in_a_row_end_with_error(self):
        quiet = snapshot()
        failures = [quiet] + [pr_wait.subprocess.SubprocessError()] * 3
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(pr_wait, "STATE_DIR", Path(tmp)), \
                mock.patch.object(pr_wait, "take_snapshot", side_effect=failures), \
                mock.patch.object(pr_wait.time, "sleep"), \
                mock.patch.object(pr_wait, "report") as report:
            self.assertEqual(pr_wait.watch("o/r", 1, 1, 1.0, {}), 2)
        self.assertEqual(report.call_args[0][0]["reason"], "error")

    def test_first_change_is_reported(self):
        changed = snapshot(events={"inline:1": event("t1")})
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(pr_wait, "STATE_DIR", Path(tmp)), \
                mock.patch.object(pr_wait, "take_snapshot", side_effect=[snapshot(), changed]), \
                mock.patch.object(pr_wait.time, "sleep"), \
                mock.patch.object(pr_wait, "report") as report:
            self.assertEqual(pr_wait.watch("o/r", 1, 1, 1.0, {}), 0)
        self.assertEqual(report.call_args[0][0]["reason"], "activity")


class ReviewFixTests(unittest.TestCase):
    def test_same_check_failing_on_a_new_head_wakes_up(self):
        before = snapshot(failed=["test"])
        after = dict(snapshot(failed=["test"]), head="def")
        self.assertEqual(pr_wait.describe_change(before, after)["failed_checks"], ["test"])

    def test_pending_review_draft_is_ignored(self):
        def fake_gh(path, env):
            route = urlsplit(path).path
            if route.endswith("/pulls/1"):
                return {"head": {"sha": "abc"}, "state": "open", "merged": False}
            if route.endswith("/reviews"):
                return [
                    {"id": 9, "state": "PENDING", "user": {"login": "me"}, "body": "draft"},
                    {"id": 10, "state": "COMMENTED", "submitted_at": "t1", "user": {"login": "bot"}, "body": "ok"},
                ]
            if route.endswith("/check-runs"):
                return {"check_runs": []}
            if route.endswith("/status"):
                return {"statuses": []}
            return []

        with mock.patch.object(pr_wait, "gh_json", side_effect=fake_gh):
            events = pr_wait.take_snapshot("o/r", 1, {})["events"]
        self.assertEqual(list(events.keys()), ["review:10"])

    def test_broken_lock_file_does_not_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(pr_wait, "STATE_DIR", Path(tmp)):
                (Path(tmp) / "o__r__1.pid").write_text("0")
                self.assertIsNotNone(pr_wait.claim_lock("o/r", 1))

    def test_bad_arguments_are_refused(self):
        for argv in (["--repo", "o/r", "--pr", "1", "--interval", "0"], ["--repo", "../x", "--pr", "1"]):
            with self.subTest(argv=argv), mock.patch("sys.stderr"), \
                    tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(pr_wait, "STATE_DIR", Path(tmp)), \
                    mock.patch.object(pr_wait, "gh_json") as gh:
                with self.assertRaises(SystemExit) as raised:
                    pr_wait.main(argv)
                self.assertEqual(raised.exception.code, 2)
                gh.assert_not_called()

    def test_already_watching_exits_3(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(pr_wait, "STATE_DIR", Path(tmp)), \
                    mock.patch.object(pr_wait, "report") as report:
                pr_wait.claim_lock("o/r", 1)
                self.assertEqual(pr_wait.main(["--repo", "o/r", "--pr", "1"]), 3)
        self.assertEqual(report.call_args[0][0]["reason"], "already_watching")


class SecondRoundTests(unittest.TestCase):
    def test_dismissed_review_wakes_up(self):
        review = {"kind": "review", "id": 1, "author": "bot", "version": "t1", "state": "APPROVED"}
        before = snapshot(events={"review:1": review})
        after = snapshot(events={"review:1": dict(review, state="DISMISSED")})
        self.assertEqual(pr_wait.describe_change(before, after)["reason"], "activity")

    def test_merged_pr_skips_the_other_calls(self):
        pull = {"head": {"sha": "abc"}, "state": "closed", "merged": True}
        with mock.patch.object(pr_wait, "gh_json", return_value=pull) as gh:
            self.assertEqual(pr_wait.take_snapshot("o/r", 1, {})["state"], "merged")
        self.assertEqual(gh.call_count, 1)

    def test_gh_error_report_has_exit_code_and_first_stderr_line(self):
        error = pr_wait.subprocess.CalledProcessError(1, ["gh"], stderr="HTTP 404: Not Found\nmore")
        self.assertEqual(
            pr_wait.error_report(error),
            {"reason": "error", "detail": "CalledProcessError", "returncode": 1, "stderr": "HTTP 404: Not Found"},
        )

    def test_one_failed_poll_then_recovery_does_not_end_the_wait(self):
        polls = [snapshot(), pr_wait.subprocess.SubprocessError(), snapshot(),
                 pr_wait.subprocess.SubprocessError(), snapshot(state="merged")]
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(pr_wait, "STATE_DIR", Path(tmp)), \
                mock.patch.object(pr_wait, "take_snapshot", side_effect=polls), \
                mock.patch.object(pr_wait.time, "sleep"), \
                mock.patch.object(pr_wait, "report") as report:
            self.assertEqual(pr_wait.watch("o/r", 1, 1, 1.0, {}), 0)
        self.assertEqual(report.call_args[0][0]["reason"], "merged")


class ThirdRoundReviewTests(unittest.TestCase):
    def test_same_commit_check_refailure_after_rerun_wakes_up(self):
        initial_fail = snapshot(failed=["lint"], failed_ids={"lint": ["101"]})
        rerunning = snapshot(failed=[], failed_ids={})
        refail = snapshot(failed=["lint"], failed_ids={"lint": ["102"]})
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(pr_wait, "STATE_DIR", Path(tmp)), \
                mock.patch.object(pr_wait, "take_snapshot", side_effect=[initial_fail, rerunning, refail, snapshot(state="closed")]), \
                mock.patch.object(pr_wait.time, "sleep"), \
                mock.patch.object(pr_wait, "report") as report:
            self.assertEqual(pr_wait.watch("o/r", 1, 1, 1.0, {}), 0)
        payload = report.call_args[0][0]
        self.assertEqual(payload["reason"], "activity")
        self.assertEqual(payload["failed_checks"], ["lint"])

    def test_same_commit_new_check_run_id_between_polls_wakes_up_once(self):
        before = snapshot(failed=["lint"], failed_ids={"lint": ["101"]})
        same = snapshot(failed=["lint"], failed_ids={"lint": ["101"]})
        new_id = snapshot(failed=["lint"], failed_ids={"lint": ["102"]})
        self.assertIsNone(pr_wait.describe_change(before, same))
        change = pr_wait.describe_change(before, new_id)
        self.assertEqual(change["failed_checks"], ["lint"])

    def test_resume_reports_review_arrived_during_restart_once(self):
        initial = snapshot()
        review_event = {"kind": "review", "id": 5, "author": "bot", "version": "t2", "state": "CHANGES_REQUESTED"}
        with_review = snapshot(events={"review:5": review_event})
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(pr_wait, "STATE_DIR", Path(tmp)):
            # First run ends on max_hours, saving baseline state
            clock = iter([0.0, 0.0, 10.0, 10.0])
            with mock.patch.object(pr_wait, "take_snapshot", return_value=initial), \
                    mock.patch.object(pr_wait.time, "monotonic", side_effect=lambda: next(clock)), \
                    mock.patch.object(pr_wait.time, "sleep"), \
                    mock.patch.object(pr_wait, "report") as r1:
                self.assertEqual(pr_wait.watch("o/r", 1, 300, 0.001, {}), 0)
            self.assertEqual(r1.call_args[0][0]["reason"], "max_hours")

            # Restart with --resume catches review that arrived during gap
            with mock.patch.object(pr_wait, "take_snapshot", return_value=with_review), \
                    mock.patch.object(pr_wait, "report") as r2:
                self.assertEqual(pr_wait.watch("o/r", 1, 300, 1.0, {}, resume=True), 0)
            self.assertEqual(r2.call_args[0][0]["reason"], "activity")
            self.assertEqual(r2.call_args[0][0]["events"][0]["id"], 5)

            # Second resume with same snapshot does not report again
            clock2 = iter([0.0, 0.0, 10.0, 10.0])
            with mock.patch.object(pr_wait, "take_snapshot", return_value=with_review), \
                    mock.patch.object(pr_wait.time, "monotonic", side_effect=lambda: next(clock2)), \
                    mock.patch.object(pr_wait.time, "sleep"), \
                    mock.patch.object(pr_wait, "report") as r3:
                self.assertEqual(pr_wait.watch("o/r", 1, 300, 0.001, {}, resume=True), 0)
            self.assertEqual(r3.call_args[0][0]["reason"], "max_hours")

    def test_edited_review_body_wakes_up_without_leaking_body(self):
        def make_gh(body_text):
            def fake_gh(path, env):
                route = urlsplit(path).path
                if route.endswith("/pulls/1"):
                    return {"head": {"sha": "abc"}, "state": "open", "merged": False}
                if route.endswith("/reviews"):
                    return [{"id": 7, "state": "COMMENTED", "submitted_at": "t1", "user": {"login": "bot"}, "body": body_text}]
                if route.endswith("/check-runs"):
                    return {"check_runs": []}
                if route.endswith("/status"):
                    return {"statuses": []}
                return []
            return fake_gh

        with mock.patch.object(pr_wait, "gh_json", side_effect=make_gh("summary v1")):
            snap1 = pr_wait.take_snapshot("o/r", 1, {})
        with mock.patch.object(pr_wait, "gh_json", side_effect=make_gh("summary v2")):
            snap2 = pr_wait.take_snapshot("o/r", 1, {})
        change = pr_wait.describe_change(snap1, snap2)
        self.assertIsNotNone(change)
        self.assertEqual(change["reason"], "activity")
        ev = change["events"][0]
        self.assertNotIn("body", ev)
        self.assertNotIn("body_hash", ev)

    def test_watch_caps_sleep_to_remaining_deadline_and_skips_extra_poll(self):
        now = [0.0]

        def fake_monotonic():
            return now[0]

        def fake_sleep(seconds):
            now[0] += seconds

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(pr_wait, "STATE_DIR", Path(tmp)), \
                mock.patch.object(pr_wait, "take_snapshot", return_value=snapshot()) as snap_mock, \
                mock.patch.object(pr_wait.time, "monotonic", side_effect=fake_monotonic), \
                mock.patch.object(pr_wait.time, "sleep", side_effect=fake_sleep) as sleep_mock, \
                mock.patch.object(pr_wait, "report") as report:
            self.assertEqual(pr_wait.watch("o/r", 1, 300, 0.01, {}), 0)
        self.assertEqual(snap_mock.call_count, 1)
        sleep_mock.assert_called_once_with(36.0)
        self.assertEqual(report.call_args[0][0]["reason"], "max_hours")


class HoldAndApproverTests(unittest.TestCase):
    def test_activity_is_held_while_review_check_runs_then_reported(self):
        quiet = snapshot()
        during = snapshot(events={"inline:1": event("t1")}, running=["review"])
        finished = snapshot(events={"inline:1": event("t1"), "review:2": event("t2")}, running=[])
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(pr_wait, "STATE_DIR", Path(tmp)), \
                mock.patch.object(pr_wait, "take_snapshot", side_effect=[quiet, during, finished]), \
                mock.patch.object(pr_wait.time, "sleep"), \
                mock.patch.object(pr_wait, "report") as report:
            self.assertEqual(pr_wait.watch("o/r", 1, 1, 1.0, {}), 0)
        payload = report.call_args[0][0]
        self.assertEqual(payload["reason"], "activity")
        self.assertEqual(len(payload["events"]), 2)
        self.assertNotIn("held_timeout", payload)

    def test_merge_is_never_held_even_when_review_check_runs(self):
        self.assertFalse(
            pr_wait.is_held({"reason": "merged"}, snapshot(state="merged", running=["review"]), ("review",))
        )

    def test_hold_timeout_reports_anyway_with_flag(self):
        now = [0.0]

        def fake_monotonic():
            return now[0]

        def fake_sleep(seconds):
            now[0] += seconds

        quiet = snapshot()
        running_change = snapshot(events={"inline:1": event("t1")}, running=["review"])
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(pr_wait, "STATE_DIR", Path(tmp)), \
                mock.patch.object(pr_wait, "take_snapshot", side_effect=[quiet, running_change, running_change]), \
                mock.patch.object(pr_wait.time, "monotonic", side_effect=fake_monotonic), \
                mock.patch.object(pr_wait.time, "sleep", side_effect=fake_sleep), \
                mock.patch.object(pr_wait, "report") as report:
            self.assertEqual(pr_wait.watch("o/r", 1, 60, 1.0, {}, max_hold_minutes=0.5), 0)
        payload = report.call_args[0][0]
        self.assertEqual(payload["reason"], "activity")
        self.assertTrue(payload["held_timeout"])

    def test_author_verdict_parsing_and_approvers(self):
        self.assertTrue(pr_wait.body_verdict("> **판정: ✅ APPROVE (LGTM)**\nrest"))
        self.assertTrue(pr_wait.body_verdict("판정: APPROVE"))
        self.assertFalse(pr_wait.body_verdict("판정: APPROVE 아님"))
        self.assertFalse(pr_wait.body_verdict("판정: 💬 변경 요청 (COMMENT)"))
        self.assertIsNone(pr_wait.body_verdict("LGTM without marker"))

        reviews = [
            {"user": {"login": "alice"}, "state": "APPROVED", "commit_id": "abc", "submitted_at": "2026-12-26T01:00:00Z"},
            {"user": {"login": "owner"}, "state": "COMMENTED", "commit_id": "abc", "submitted_at": "2026-12-26T02:00:00Z", "body": "> **판정: ✅ APPROVE (LGTM)**"},
        ]
        snap = snapshot(author="owner", reviews=reviews, failed=["lint"])
        update = pr_wait.describe_update(snapshot(), snap, approvers=("alice", "owner"))
        self.assertEqual(update["reason"], "approved")
        self.assertEqual(update["failed_checks"], ["lint"])

        # Missing approver appears in waiting_for
        partial = pr_wait.describe_update(
            snapshot(),
            snapshot(author="owner", reviews=[reviews[0]], events={"inline:1": event("t1")}),
            approvers=("alice", "owner"),
        )
        self.assertEqual(partial["reason"], "activity")
        self.assertEqual(partial["waiting_for"], ["owner"])

        # Approval on old commit does not count on new head
        stale = snapshot(author="owner", head="def", reviews=reviews)
        self.assertEqual(pr_wait.pending_approvers(stale, ("alice", "owner")), ["alice", "owner"])

    def test_held_event_survives_max_hours_and_reports_on_resume(self):
        now = [0.0]

        def fake_monotonic():
            return now[0]

        def fake_sleep(seconds):
            now[0] += seconds

        quiet = snapshot()
        held_event = snapshot(events={"inline:1": event("t1")}, running=["review"])
        finished_event = snapshot(events={"inline:1": event("t1")}, running=[])
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(pr_wait, "STATE_DIR", Path(tmp)):
            # First run: event arrives while `review` is running, then max_hours expires before hold finishes.
            with mock.patch.object(pr_wait, "take_snapshot", side_effect=[quiet, held_event]), \
                    mock.patch.object(pr_wait.time, "monotonic", side_effect=fake_monotonic), \
                    mock.patch.object(pr_wait.time, "sleep", side_effect=fake_sleep), \
                    mock.patch.object(pr_wait, "report") as r1:
                self.assertEqual(pr_wait.watch("o/r", 1, 10, 0.005, {}, max_hold_minutes=40.0), 0)
            self.assertEqual(r1.call_args[0][0]["reason"], "max_hours")

            # Resume run: review check finished, held event must be reported immediately.
            with mock.patch.object(pr_wait, "take_snapshot", return_value=finished_event), \
                    mock.patch.object(pr_wait, "report") as r2:
                self.assertEqual(pr_wait.watch("o/r", 1, 10, 1.0, {}, resume=True), 0)
            payload = r2.call_args[0][0]
            self.assertEqual(payload["reason"], "activity")
            self.assertEqual(len(payload["events"]), 1)
            self.assertEqual(payload["events"][0]["id"], 1)


if __name__ == "__main__":
    unittest.main()
