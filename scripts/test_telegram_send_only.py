"""Offline tests for the temporary Telegram-only handoff."""
import datetime as dt
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import collect
import telegram_brief as sender

UTC=dt.timezone.utc
NOW=dt.datetime(2026,12,10,6,tzinfo=UTC)
ROOT=Path(__file__).resolve().parent.parent

class SendOnlyTests(unittest.TestCase):
    def test_writer_creates_only_one_private_temporary_file(self):
        with TemporaryDirectory() as temp, patch.object(collect,"DATA_DIR",temp):
            doc={"generated_at":NOW.isoformat(),"active_repos":[]}
            collect.write_outputs(doc,NOW)
            entries=list(Path(temp).iterdir())
            self.assertEqual([p.name for p in entries],["latest.json"])
            self.assertEqual(entries[0].stat().st_mode & 0o777,0o600)
            self.assertEqual(json.loads(entries[0].read_text()),doc)
            with self.assertRaises(FileExistsError):
                collect.write_outputs(doc,NOW)
    def test_previous_success_is_read_without_legacy_report(self):
        prior=NOW-dt.timedelta(days=2)
        data={"workflow_runs":[{"id":10,"conclusion":"success","run_started_at":prior.isoformat()},
                               {"id":11,"conclusion":"failure","run_started_at":NOW.isoformat()}]}
        with patch.dict(os.environ,{"BRIEF_DATA_DIR":"/tmp/fixture","BRIEF_RUN_READ_TOKEN":"fixture",
                                    "GITHUB_REPOSITORY":"owner/repo","GITHUB_RUN_ID":"11"}):
            from io import BytesIO
            with patch.object(sender,"urlopen",return_value=BytesIO(json.dumps(data).encode())) as fetch:
                self.assertEqual(sender.report_cutoff(NOW,Path("/missing")),prior)
            self.assertIn("event=schedule",fetch.call_args.args[0].full_url)
    def test_no_persistence_or_write_permissions(self):
        wf=(ROOT/".github/workflows/collect.yml").read_text()
        self.assertIn("contents: read",wf)
        self.assertNotIn("contents: write",wf)
        for excluded in ("git push","git commit","upload-artifact","actions/cache"):
            self.assertNotIn(excluded,wf)
        self.assertIn("Remove temporary brief data",wf)
