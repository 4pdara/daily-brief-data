"""Offline schedule, Telegram receipt, and no-duplicate regression tests."""
import datetime as dt
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import telegram_brief as sender
import telegram_delivery_state as state

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 13, 7, tzinfo=UTC)  # Sunday in Israel
THURSDAY = dt.datetime(2026, 12, 10, 6, 7, tzinfo=UTC)
ROOT = Path(__file__).resolve().parent.parent


def history_for(runs, jobs):
    def get(token, path):
        if "/workflows/" in path:
            return {"workflow_runs": runs}
        return {"jobs": jobs.get(int(path.split("/runs/")[1].split("/")[0]), [])}
    return get


def job(when, receipt=state.FULL, conclusion="success"):
    return {"name": "collect", "steps": [
        {"name": state.COLLECT, "started_at": when.isoformat(), "conclusion": "success"},
        {"name": receipt, "completed_at": (when + dt.timedelta(seconds=30)).isoformat(), "conclusion": conclusion},
    ]}


class ReceiptTests(unittest.TestCase):
    def plan(self, runs, jobs, now=NOW):
        return state.plan(now, "owner/repo", "not-a-real-token", "9", history_for(runs, jobs))

    def test_thursday_receipt_survives_weekend_and_missed_runs(self):
        runs = [{"id": 1, "event": "schedule"}, {"id": 2, "event": "workflow_dispatch"}]
        self.assertEqual(self.plan(runs, {1: [job(THURSDAY)], 2: [job(NOW, conclusion="skipped")]}), THURSDAY)
        self.assertEqual(self.plan(runs, {1: [job(THURSDAY)]}, NOW+dt.timedelta(days=1)), THURSDAY)

    def test_manual_receipt_and_same_day_duplicates(self):
        runs = [{"id": 9, "event": "schedule"}, {"id": 2, "event": "workflow_dispatch"}]
        prior = NOW-dt.timedelta(minutes=10)
        self.assertIsNone(self.plan(runs, {2: [job(prior), job(prior, conclusion="failure")]}))
        self.assertEqual(self.plan(runs, {2: [job(prior)]}, NOW+dt.timedelta(days=1)), prior)

    def test_green_without_receipt_is_not_delivery(self):
        runs = [{"id": 2, "event": "schedule", "conclusion": "success"}]
        self.assertEqual(self.plan(runs, {2: [job(THURSDAY, "Commit and push if changed")]}), NOW-dt.timedelta(days=7))

    def test_partial_dedupes_but_does_not_advance_watermark(self):
        runs = [{"id": 2, "event": "schedule"}, {"id": 1, "event": "schedule", "updated_at": THURSDAY.isoformat()}]
        jobs = {1: [job(THURSDAY)], 2: [job(NOW-dt.timedelta(minutes=2), state.PARTIAL)]}
        self.assertIsNone(self.plan(runs, jobs))
        self.assertEqual(self.plan(runs, jobs, NOW+dt.timedelta(days=1)), THURSDAY)

    def test_http_error_does_not_assume_no_previous_delivery(self):
        with self.assertRaises(OSError):
            state.plan(NOW,"owner/repo","not-a-real-token","9",lambda *_: (_ for _ in ()).throw(OSError()))

    def test_one_shot_is_bounded_and_out_of_hours_is_blocked(self):
        at = NOW.isoformat()
        args = ("schedule", "0 7 13 12 *", "0 7 13 12 *", at)
        self.assertTrue(state.eligible(NOW, *args))
        self.assertFalse(state.eligible(NOW-dt.timedelta(minutes=1), *args))
        self.assertFalse(state.eligible(NOW.replace(year=2027), *args))
        self.assertFalse(state.eligible(NOW+dt.timedelta(hours=5), *args))
        self.assertFalse(state.eligible(NOW-dt.timedelta(days=1), "schedule", "", "", ""))
        self.assertFalse(state.eligible(NOW-dt.timedelta(hours=2), "schedule", "", "", ""))
        self.assertTrue(state.eligible(NOW, "schedule", "", "", ""))
        self.assertFalse(state.eligible(NOW, "push", "", "", ""))

    def test_sender_requires_actual_telegram_response_for_receipt(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p/"latest.json").write_text(json.dumps({"generated_at": NOW.isoformat(), "active_repos": []}))
            output = p/"output"
            env = {"TELEGRAM_BOT_TOKEN":"1:fixture","TELEGRAM_CHAT_ID":"1234",
                   "BRIEF_DATA_DIR":tmp,"BRIEF_CUTOFF":THURSDAY.isoformat(),
                   "GITHUB_SERVER_URL":"https://github.com","GITHUB_REPOSITORY":"owner/repo",
                   "GITHUB_RUN_ID":"9","GITHUB_OUTPUT":str(output)}
            def telegram(token, method, body):
                if method == "getChat":
                    return {"id":1234,"type":"private"}
                if method == "sendMessage":
                    return {"text":sender.visible_text(body["text"])}
                raise AssertionError(method)
            with patch.dict(os.environ,env,clear=True), patch.object(sys,"argv",["telegram_brief.py"]), patch.object(sender,"APPROVED_CHAT_FINGERPRINT",sha256(b"1234").hexdigest()), patch.object(sender,"telegram_request",side_effect=telegram) as mocked:
                self.assertEqual(sender.main(),0)
                self.assertEqual(output.read_text(),"receipt=complete\n")
                mocked.side_effect = [{"id":1234,"type":"private"},OSError("mock")]
                output.unlink()
                self.assertEqual(sender.main(),1)
                self.assertFalse(output.exists())

    def test_job_gates_collection_and_uses_matching_receipt_names(self):
        workflow = (ROOT/".github/workflows/collect.yml").read_text()
        self.assertIn(state.FULL,workflow)
        self.assertIn(state.PARTIAL,workflow)
        self.assertIn(state.COLLECT,workflow)
        self.assertIn("group: collect",workflow)
        self.assertIn("cancel-in-progress: false",workflow)
        self.assertEqual(workflow.count("if: steps.plan.outputs.send == 'true'"),3)
        self.assertNotIn("push:", workflow)
