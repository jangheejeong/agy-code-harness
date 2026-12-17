import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "pr_wait", ROOT / ".agents/skills/pr-wait/scripts/pr_wait.py"
)
pr_wait = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(pr_wait)


def snapshot(state="open", events=None, failed=()):
    return {
        "state": state,
        "head": "abc",
        "events": events or {},
        "failed_checks": list(failed),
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
        with mock.patch.object(pr_wait, "take_snapshot", side_effect=failures), \
                mock.patch.object(pr_wait.time, "sleep"), \
                mock.patch.object(pr_wait, "report") as report:
            self.assertEqual(pr_wait.watch("o/r", 1, 1, 1.0, {}), 2)
        self.assertEqual(report.call_args[0][0]["reason"], "error")

    def test_first_change_is_reported(self):
        changed = snapshot(events={"inline:1": event("t1")})
        with mock.patch.object(pr_wait, "take_snapshot", side_effect=[snapshot(), changed]), \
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
            if path.endswith("/pulls/1"):
                return {"head": {"sha": "abc"}, "state": "open", "merged": False}
            if path.endswith("/reviews"):
                return [{"id": 9, "state": "PENDING", "user": {"login": "me"}}]
            if path.endswith("/check-runs"):
                return {"check_runs": []}
            if path.endswith("/status"):
                return {"statuses": []}
            return []

        with mock.patch.object(pr_wait, "gh_json", side_effect=fake_gh):
            self.assertEqual(pr_wait.take_snapshot("o/r", 1, {})["events"], {})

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
        with mock.patch.object(pr_wait, "take_snapshot", side_effect=polls), \
                mock.patch.object(pr_wait.time, "sleep"), \
                mock.patch.object(pr_wait, "report") as report:
            self.assertEqual(pr_wait.watch("o/r", 1, 1, 1.0, {}), 0)
        self.assertEqual(report.call_args[0][0]["reason"], "merged")


if __name__ == "__main__":
    unittest.main()
