"""Send a daily Telegram digest at most once per brief day.

GitHub's schedule trigger for this repository fires many hours late or not at
all, so the digests are also started by workflow_dispatch from an external cron.
A brief day runs from 08:00 Israel time to 08:00 the next morning: a scheduled
run that GitHub delays past midnight still belongs to the day it was meant for,
and is skipped when that day's digest was already accepted by Telegram.
Only GitHub's own workflow-run metadata is read; nothing is stored.
"""

import json
import os
import sys
from datetime import datetime, time, timedelta, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ISRAEL = ZoneInfo("Asia/Jerusalem")
RECEIPT = "Receipt - Telegram accepted daily digest"
DAY_START = time(8, 0)


def brief_day_start(now):
    """UTC start of the brief day that `now` belongs to."""
    local = now.astimezone(ISRAEL)
    day = local.date() if local.time() >= DAY_START else local.date() - timedelta(days=1)
    return datetime.combine(day, DAY_START, tzinfo=ISRAEL).astimezone(timezone.utc)


def stamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def api_get(token, path):
    request = Request("https://api.github.com" + path, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
    })
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def already_sent(now, repo, workflow, token, run_id, get=api_get):
    start = brief_day_start(now)
    query = urlencode({"branch": "main", "created": ">=" + start.isoformat(), "per_page": 100})
    runs = get(token, f"/repos/{repo}/actions/workflows/{workflow}/runs?{query}")["workflow_runs"]
    for run in runs:
        if str(run["id"]) == str(run_id) or run.get("event") not in ("schedule", "workflow_dispatch"):
            continue
        jobs = get(token, f"/repos/{repo}/actions/runs/{int(run['id'])}/jobs?filter=all&per_page=100")["jobs"]
        for job in jobs:
            for step in job.get("steps", []):
                if step.get("name") == RECEIPT and step.get("conclusion") == "success":
                    completed = step.get("completed_at")
                    if completed and stamp(completed) >= start:
                        return True
    return False


def main():
    event = os.environ["GITHUB_EVENT_NAME"]
    if event == "push":
        decision = "test"
    elif event in ("schedule", "workflow_dispatch"):
        try:
            sent = already_sent(datetime.now(timezone.utc), os.environ["GITHUB_REPOSITORY"],
                                sys.argv[1], os.environ["RUN_READ_TOKEN"], os.environ["GITHUB_RUN_ID"])
        except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
            print(f"::error::Unable to check today's Telegram receipts ({type(error).__name__}).")
            return 1
        decision = "skip" if sent else "send"
    else:
        decision = "skip"
    print({"send": "Sending today's digest.", "test": "Sending a labeled test message.",
           "skip": "Today's digest was already accepted by Telegram; not sending again."}[decision])
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"mode={decision}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
