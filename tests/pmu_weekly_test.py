"""Tests for Cyclemeter's weekly PMU fallback and measurement claim."""

from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import pmu_weekly


# Parse explicit ISO times for deterministic boundary checks independent of the system clock.
def instant(value):
    return datetime.fromisoformat(value)


# Test the shared weekly measurement policy with temporary state and simulated workflow responses.
class WeeklyPmuTest(unittest.TestCase):
    # Give each case an isolated reservation directory and a known slot, then register cleanup so
    # markers cannot leak between tests.
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name)
        self.slot = pmu_weekly.weekly_slot(instant("2026-12-22T11:13:00+00:00"))

    # Check Tuesday boundaries across daylight-saving changes to catch scheduling based on a fixed
    # UTC offset.
    def test_sarajevo_calendar_slot_through_daylight_saving(self):
        for utc, local in (
            ("2026-12-22T11:13:00+00:00", "2026-12-22T12:13:00+01:00"),
            ("2027-06-15T10:13:00+00:00", "2027-06-15T12:13:00+02:00"),
            ("2026-12-22T11:12:59+00:00", "2026-12-15T12:13:00+01:00"),
        ):
            with self.subTest(utc=utc):
                self.assertEqual(
                    pmu_weekly.weekly_slot(instant(utc)).isoformat(), local
                )

    # Simulate an existing scheduled run and check that the fallback sends no dispatch for that
    # slot.
    def test_existing_native_schedule_suppresses_fallback(self):
        request = Mock(return_value={"total_count": 1})
        pmu_weekly.dispatch_if_missing(self.slot, self.state, request)
        request.assert_called_once()
        self.assertEqual(
            parse_qs(urlsplit(request.call_args.args[0]).query),
            {
                "branch": ["main"],
                "event": ["schedule"],
                "per_page": ["1"],
                "created": [">=2026-12-22T11:13:00+00:00"],
            },
        )
        self.assertFalse(list(self.state.iterdir()))

    # Simulate an uncertain dispatch outcome, then retry and verify the reservation prevents a
    # second POST.
    def test_ambiguous_dispatch_cannot_post_twice(self):
        request = Mock(side_effect=[{"total_count": 0}, TimeoutError("no response")])
        with self.assertRaises(TimeoutError):
            pmu_weekly.dispatch_if_missing(self.slot, self.state, request)
        self.assertEqual(
            request.call_args.args,
            (
                "/actions/workflows/ci.yml/dispatches",
                {
                    "ref": "main",
                    "inputs": {"linux_pmu": "true", "linux_pmu_week": "2026-12-22"},
                },
            ),
        )
        request.reset_mock()
        pmu_weekly.dispatch_if_missing(self.slot, self.state, request)
        request.assert_not_called()

    # Reject the first dispatch explicitly and verify a later attempt can reuse the slot after its
    # marker is cleared.
    def test_rejected_dispatch_can_be_retried(self):
        error = HTTPError(
            "https://api.github.com", 422, "Validation failed", None, None
        )
        self.addCleanup(error.close)
        request = Mock(
            side_effect=[
                {"total_count": 0},
                error,
                {"total_count": 0},
                {"workflow_run_id": 42},
            ]
        )
        with self.assertRaises(HTTPError):
            pmu_weekly.dispatch_if_missing(self.slot, self.state, request)
        pmu_weekly.dispatch_if_missing(self.slot, self.state, request)
        self.assertEqual(request.call_count, 4)
        self.assertTrue((self.state / "2026-12-22").is_file())

    # Supply matching workflow metadata and environment values to exercise the claim path without
    # contacting GitHub.
    def claim(self, run_id, event, directory, week=""):
        request = Mock(
            return_value={
                "id": run_id,
                "event": event,
                "head_branch": "main",
                "path": ".github/workflows/ci.yml",
                "created_at": "2026-12-22T11:37:00Z",
            }
        )
        return pmu_weekly.claim_job(
            {
                "GITHUB_RUN_ID": str(run_id),
                "GITHUB_EVENT_NAME": event,
                "CYCLEMETER_PMU_WEEK": week,
            },
            directory,
            request,
        )

    # Exercise scheduled and fallback runs for the same week and check that only one receives the
    # measurement claim.
    def test_native_and_fallback_share_one_measurement(self):
        native = (1, "schedule", "")
        fallback = (2, "workflow_dispatch", "2026-12-22")
        for first, second in ((native, fallback), (fallback, native)):
            with self.subTest(first=first):
                directory = self.state / str(first[0])
                self.assertTrue(self.claim(first[0], first[1], directory, first[2]))
                self.assertFalse(self.claim(second[0], second[1], directory, second[2]))
                self.assertEqual(
                    (directory / "2026-12-22").read_text(), f"{first[0]}\n"
                )

    # Verify a manually requested measurement without a fallback date can proceed independently of
    # weekly reservations.
    def test_ordinary_manual_dispatch_has_no_weekly_claim(self):
        request = Mock()
        self.assertTrue(
            pmu_weekly.claim_job(
                {"GITHUB_EVENT_NAME": "workflow_dispatch"}, self.state, request
            )
        )
        request.assert_not_called()
        self.assertFalse(list(self.state.iterdir()))

    # Pass a fallback date from a different week and expect rejection before reserving the run's
    # slot.
    def test_fallback_cannot_claim_a_different_week(self):
        with self.assertRaisesRegex(ValueError, "does not match"):
            self.claim(2, "workflow_dispatch", self.state, "2026-12-15")
        self.assertFalse(list(self.state.iterdir()))


if __name__ == "__main__":
    unittest.main()
