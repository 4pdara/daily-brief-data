"""Offline tests for the once-per-brief-day guard of the news and model digests."""
import datetime as dt
import unittest

import telegram_daily_once as once

UTC = dt.timezone.utc


def history(runs, jobs):
    def get(token, path):
        if "/workflows/" in path:
            return {"workflow_runs": runs}
        return {"jobs": jobs.get(int(path.split("/runs/")[1].split("/")[0]), [])}
    return get


def receipt(when, conclusion="success"):
    return [{"name": "send", "steps": [{"name": once.RECEIPT, "conclusion": conclusion,
                                         "completed_at": when.isoformat()}]}]


class BriefDayTests(unittest.TestCase):
    def test_late_night_run_belongs_to_previous_morning(self):
        # 00:40 Israel on Dec 14 is still the Dec 13 brief day (starts 06:00 UTC in winter).
        late = dt.datetime(2026, 12, 13, 22, 40, tzinfo=UTC)
        self.assertEqual(once.brief_day_start(late), dt.datetime(2026, 12, 13, 6, 0, tzinfo=UTC))

    def test_morning_run_starts_new_day(self):
        morning = dt.datetime(2026, 12, 14, 6, 31, tzinfo=UTC)
        self.assertEqual(once.brief_day_start(morning), dt.datetime(2026, 12, 14, 6, 0, tzinfo=UTC))

    def test_summer_time(self):
        morning = dt.datetime(2026, 7, 1, 5, 5, tzinfo=UTC)  # 08:05 Israel summer time
        self.assertEqual(once.brief_day_start(morning), dt.datetime(2026, 7, 1, 5, 0, tzinfo=UTC))


class ReceiptTests(unittest.TestCase):
    def check(self, now, runs, jobs):
        return once.already_sent(now, "owner/repo", "wf.yml", "token", "9", history(runs, jobs))

    def test_delayed_schedule_after_morning_dispatch_is_skipped(self):
        sent = dt.datetime(2026, 12, 13, 6, 31, tzinfo=UTC)
        runs = [{"id": 1, "event": "workflow_dispatch"}, {"id": 9, "event": "schedule"}]
        self.assertTrue(self.check(dt.datetime(2026, 12, 13, 22, 40, tzinfo=UTC), runs, {1: receipt(sent)}))

    def test_next_morning_sends_again(self):
        sent = dt.datetime(2026, 12, 13, 6, 31, tzinfo=UTC)
        runs = [{"id": 1, "event": "workflow_dispatch"}]
        self.assertFalse(self.check(dt.datetime(2026, 12, 14, 6, 31, tzinfo=UTC), runs, {1: receipt(sent)}))

    def test_tests_failures_and_current_run_do_not_count(self):
        now = dt.datetime(2026, 12, 13, 7, tzinfo=UTC)
        sent = dt.datetime(2026, 12, 13, 6, 31, tzinfo=UTC)
        runs = [{"id": 1, "event": "push"}, {"id": 2, "event": "schedule"}, {"id": 9, "event": "workflow_dispatch"}]
        jobs = {1: receipt(sent), 2: receipt(sent, "skipped"), 9: receipt(sent)}
        self.assertFalse(self.check(now, runs, jobs))


if __name__ == "__main__":
    unittest.main()
