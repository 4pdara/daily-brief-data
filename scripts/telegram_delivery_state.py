"""Plan a work brief using only GitHub's existing workflow-run metadata."""

import json
import os
import re
from datetime import datetime, time, timedelta, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ISRAEL = ZoneInfo("Asia/Jerusalem")
FULL = "Receipt - Telegram accepted complete work brief"
PARTIAL = "Receipt - Telegram accepted partial work brief"
COLLECT = "Collect data from all repos (read-only token)"
MAX_AGE = timedelta(days=30)


def stamp(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Missing time zone")
    return result


def eligible(now, event, cron, once_cron, once_at):
    if event == "workflow_dispatch":
        return True
    if event != "schedule":
        return False
    local = now.astimezone(ISRAEL)
    if once_cron and cron == once_cron:
        target = stamp(once_at)
        return target <= now < target + timedelta(hours=4) and local.date() == target.astimezone(ISRAEL).date()
    return local.weekday() in (6, 0, 1, 2, 3) and local.time() >= time(8, 7)


def api_get(token, path):
    request = Request("https://api.github.com" + path, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
    })
    with urlopen(request, timeout=8) as response:
        return json.load(response)


def inspect_jobs(jobs):
    for job in jobs:
        if job.get("name") != "collect":
            continue
        steps = job["steps"]
        receipts = [s for s in steps if s["name"] in (FULL, PARTIAL) and s["conclusion"] == "success"]
        for receipt in receipts:
            collected = next(s for s in steps if s["name"] == COLLECT and s["conclusion"] == "success")
            yield stamp(collected["started_at"]), stamp(receipt["completed_at"]), receipt["name"] == FULL


def plan(now, repo, token, run_id, get=api_get):
    if not token or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError("Missing workflow-history credentials")
    today = now.astimezone(ISRAEL).date()
    lower = now - MAX_AGE
    last_complete = None
    for page in range(1, 6):
        query = urlencode({"branch": "main", "created": ">=" + lower.isoformat(), "per_page": 100, "page": page})
        runs = get(token, f"/repos/{repo}/actions/workflows/collect.yml/runs?{query}")["workflow_runs"]
        for run in runs:
            if str(run["id"]) == run_id or run["event"] not in ("schedule", "workflow_dispatch"):
                continue
            if last_complete and run.get("updated_at") and stamp(run["updated_at"]) < last_complete:
                continue
            # Read attempts explicitly. A successful receipt survives a later failed rerun.
            for job_page in range(1, 6):
                jobs = get(token, f'/repos/{repo}/actions/runs/{int(run["id"])}/jobs?filter=all&per_page=100&page={job_page}')["jobs"]
                for collected, delivered, full in inspect_jobs(jobs):
                    if not lower <= collected <= delivered <= now:
                        continue
                    if delivered.astimezone(ISRAEL).date() == today:
                        return None
                    if full:
                        last_complete = max(last_complete, collected) if last_complete else collected
                if len(jobs) < 100:
                    break
            else:
                raise RuntimeError("Workflow job history exceeded the checked limit")
        if len(runs) < 100:
            break
    else:
        raise RuntimeError("Workflow history exceeded the checked limit")
    # A conservative initial window covers Thursday-to-Sunday and a missed weekday.
    return last_complete or (now - timedelta(days=7))


def main():
    now = datetime.now(timezone.utc)
    try:
        if not eligible(now, os.environ["GITHUB_EVENT_NAME"], os.environ.get("BRIEF_CRON", ""),
                        os.environ.get("BRIEF_ONCE_CRON", ""), os.environ.get("BRIEF_ONCE_AT", "")):
            print("No work brief: outside the approved delivery window.")
            return 0
        if os.environ["GITHUB_EVENT_NAME"] == "schedule" and os.environ.get("BRIEF_ONCE_CRON") and os.environ.get("BRIEF_CRON") == os.environ["BRIEF_ONCE_CRON"]:
            print("One-time work-brief schedule matched.")
        cutoff = plan(now, os.environ["GITHUB_REPOSITORY"], os.environ["BRIEF_RUN_READ_TOKEN"],
                      os.environ["GITHUB_RUN_ID"])
        if cutoff is None:
            print("No work brief: Telegram already accepted a work brief on this Israel date.")
            return 0
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            output.write(f"send=true\ncutoff={cutoff.isoformat()}\n")
        print("Work brief is due; delivery history was checked.")
        return 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, StopIteration) as error:
        # If we cannot check for duplicates, don't send blindly; a later scheduled attempt can retry.
        print(f"::error::Unable to verify work-brief delivery history ({type(error).__name__}).")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
