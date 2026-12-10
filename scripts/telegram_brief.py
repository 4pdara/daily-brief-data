"""Send the daily brief to the configured private Telegram chat."""

import argparse
import json
import os
import re
from hashlib import sha256
from datetime import datetime, timedelta
from html import escape, unescape
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
ISRAEL = ZoneInfo("Asia/Jerusalem")
# Fingerprint of the private chat verified through the bot setup run.
APPROVED_CHAT_FINGERPRINT = "322f81c2dc6a7be5f11540e6cde47a49fd28d88afcce7d198f1f6e1c27cf0ae1"


# Each rule turns a recurring change description into a short Hebrew update.
WORK_TOPICS = (
    (r"(publish|digest|edition).*(ai model|news|digest|reporting window)|ai model.*news", "פורסמו עדכוני חדשות ומודלים"),
    (r"scan marks|hide the writing", "שופרו סימוני הסריקה כדי להשאיר את הכתב קריא"),
    (r"doubtful.word|proofreading|berel suggestions|doubt marks", "שופרו הצעות התיקון למילים לא ודאיות"),
    (r"placement:|fix.placement|columns:|find (the gap|columns)", "שופר השיוך של הטקסט לשורות ולטורים הנכונים"),
    (r"gpu frame|gpu path|gpu crash|gpu selected|shader", "נבדקו ביצועי התצוגה בכרטיס המסך"),
    (r"media milestone|nuplayer|audiotrack|surfaceview", "התקדמה עבודת הניגון של אודיו ווידאו"),
    (r"book cards|book screen|page table with thumbnails", "עודכן מסך הספרים והעמודים"),
    (r"editor:|more actions|bulk.approve|approve.the.page", "שופרו פעולות העריכה ואישור העמודים"),
    (r"back/forward|mobile navigation|bottom navigation", "שופר הניווט באתר"),
    (r"accessib", "שופרה הנגישות"),
    (r"guide voice|guided conversation|speech:|text.to.speech", "התקדמה עבודת ההדרכה הקולית"),
    (r"security|permission|authentication|access control", "התקדמה עבודת האבטחה וההרשאות"),
    (r"deploy|release|publish", "התקדמה הכנת עדכון לפרסום"),
    (r"\b(?:tests?|testing|verify|verified|verification|validation)\b", "עודכנו בדיקות"),
    (r"\b(?:fix(?:ed|es|ing)?|correct(?:ed|s|ing)?|resolve(?:d|s)?|prevent(?:ed|s|ing)?)\b", "בוצעו תיקונים"),
)


def last_scheduled_cutoff(generated):
    """Use run metadata only. No need to store a previous brief in Git."""
    fallback = generated - timedelta(days=1)
    token = os.environ.get("BRIEF_RUN_READ_TOKEN", "")
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if not token or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        return fallback
    q = urlencode({"event": "schedule", "status": "success", "branch": "main", "per_page": 10})
    req = Request(
        f"https://api.github.com/repos/{repository}/actions/workflows/collect.yml/runs?{q}",
        headers={"Authorization": f"Bearer {token}", "Accept":"application/vnd.github+json"},
    )
    try:
        with urlopen(req, timeout=8) as response:
            runs = json.load(response).get("workflow_runs", [])
        stamps = []
        for run in runs:
            if str(run.get("id")) == run_id or run.get("conclusion") != "success":
                continue
            stamp = datetime.fromisoformat(run["run_started_at"].replace("Z", "+00:00"))
            if stamp.tzinfo is not None and generated-timedelta(hours=96)<=stamp<generated:
                stamps.append(stamp)
        return max(stamps, default=fallback)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return fallback


def report_cutoff(generated, history_dir):
    if os.environ.get("BRIEF_DATA_DIR"):
        return last_scheduled_cutoff(generated)
    for path in sorted(history_dir.glob("????-??-??.json"), reverse=True):
        if path.stem >= generated.astimezone(ISRAEL).date().isoformat():
            continue
        with path.open(encoding="utf-8") as previous:
            return datetime.fromisoformat(json.load(previous)["generated_at"])
    return generated - timedelta(days=1)


def short_hebrew(text, limit=105):
    text = " ".join(text.split())
    words = re.findall(r"[^\W\d_]+", text)
    hebrew_words = sum(bool(re.fullmatch(r"[א-ת]+", word)) for word in words)
    if not hebrew_words or hebrew_words * 2 <= len(words):
        return ""
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def repo_progress(commits):
    descriptions = []
    for commit in commits:
        if commit.get("is_merge"):
            continue
        title = commit["message"].split("\n", 1)[0]
        description = next(
            (description for pattern, description in WORK_TOPICS if re.search(pattern, title, re.I)),
            None,
        )
        if description and description not in descriptions:
            descriptions.append(description)
        if len(descriptions) == 3:
            break
    if descriptions:
        return ". ".join(descriptions)
    paths = [file["path"].lower() for commit in commits for file in commit["files"]]
    if paths and all(path.startswith("docs/") or path.endswith(".md") for path in paths):
        return "עודכנו מסמכי הפרויקט"
    if any(path.startswith(("app/", "web/")) or path.endswith(".html") for path in paths):
        return "עודכנו חלקים באתר או בממשק"
    if any(re.search(r"(?:^|/)tests?(?:/|_)|\.(?:test|spec)\.", path) for path in paths):
        return "עודכנו בדיקות בפרויקט"
    return "בוצעו שינויים בפרויקט"


def isolate_text(text):
    # Treat external names and titles as separate bidirectional runs.
    clean = re.sub(r"[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", text)
    return f"\u2068{escape(clean)}\u2069"


def telegram_link(label, url):
    return f'<a href="{escape(url, quote=True)}">{isolate_text(label)}</a>'


def rtl_lines(message):
    # Telegram HTML has no dir attribute. A right-to-left mark sets each line's direction.
    return "\n".join(f"\u200f{line}" if line else "" for line in message.split("\n"))


def latest_commit_line(repo):
    commit = repo.get("latest_commit") or max(
        repo["commits"],
        key=lambda item: datetime.fromisoformat(item["author_date"]),
        default=None,
    )
    if commit is None:
        return "לא נמצא קומיט."
    title = " ".join(commit["message"].split("\n", 1)[0].split()) or "לפרטי הקומיט"
    if len(title) > 240:
        title = title[:239].rsplit(" ", 1)[0] + "…"
    link = telegram_link(title, f"{repo['html_url']}/commit/{commit['sha']}")
    timestamp = commit.get("committed_at") or commit.get("author_date")
    return f"{link} · {display_date(timestamp)}" if timestamp else link


def display_date(timestamp):
    value = datetime.fromisoformat(timestamp)
    if value.tzinfo:
        value = value.astimezone(ISRAEL)
    return isolate_text(value.strftime("%d.%m.%Y"))


def plan_description(text):
    if re.search(r"^s-\d+\.\s*next action.*house requests and profile", text, re.I):
        return "להמשיך לשלב בקשות בתי המכירות ועדכון הפרופיל"
    if re.search(r"portable lexical model|integrate real /system", text, re.I):
        return "לחבר את הגישה לקובצי המערכת ולבדוק אותה ב־Windows"
    if re.search(r"\b(?:booting it in|import into) wsl2\b", text, re.I):
        return "לבדוק על מחשב Windows שהמערכת עולה ב־WSL2 ושהקונטיינר מתחיל לפעול"
    if text.startswith("תנאי קבלה לשיעור הראשון"):
        return "כשהמימוש זמין, לבדוק ששיעור שלם עובד, מהקלטה ועד תרגום ומשוב"
    if "צריך עוד כתבי יד מתועתקים" in text:
        return "לאסוף עוד כתבי יד מתועתקים עם הרשאה, ואז לאמן מחדש את המודל הכללי"
    return short_hebrew(text, limit=160)


def documented_work(repo):
    fallback = ""
    for note in repo.get("work_plan", []):
        text = note["text"]
        # A merged PR can still appear in the latest written plan.
        if not repo.get("open_pull_requests") and re.match(r"^(?:למזג|merge\b)", text, re.I):
            continue
        url = f"{repo['html_url']}/blob/{note['revision']}/{quote(note['path'])}#L{note['line']}"
        description = plan_description(text)
        source = telegram_link("מקור", url)
        if note.get("source_date"):
            source += f" · {display_date(note['source_date'])}"
        if description:
            return f"{isolate_text(description)} · {source}"
        fallback = fallback or f"לעיין בצעד הבא במסמך העבודה · {source}"
    return fallback


def open_work(repo, cutoff):
    work = []
    plan = documented_work(repo)
    if plan:
        work.append(plan)

    completed = set()
    runs = sorted(repo.get("actions_runs", []), key=lambda item: item["created_at"], reverse=True)
    for run in runs:
        key = (run["workflow"], run["branch"])
        if key in completed or run["conclusion"] not in ("success", "failure", "timed_out"):
            continue
        completed.add(key)
        if run["conclusion"] != "success" and datetime.fromisoformat(run["created_at"]) > cutoff:
            detail = "לברר למה הבדיקה האוטומטית נכשלה"
            if "windows" in (run["workflow"] or "").lower():
                detail = "לברר למה הבדיקה ב־Windows נכשלה"
            work.append(f"{telegram_link(detail, run['url'])} · {display_date(run['created_at'])}")
            break

    if not work:
        pulls = repo.get("open_pull_requests", [])
        issues = repo.get("open_issues", [])
        if pulls:
            pull = next((item for item in pulls if not item.get("draft")), pulls[0])
            detail = "להמשיך לעבוד על טיוטה פתוחה" if pull.get("draft") else "לעבור על שינוי שמחכה למיזוג"
            link = telegram_link(short_hebrew(pull["title"]) or detail, pull["url"])
            work.append(f"{link} · {display_date(pull['updated_at'])}" if pull.get("updated_at") else link)
        elif issues:
            issue = issues[0]
            link = telegram_link(short_hebrew(issue["title"]) or "לעבור על משימה פתוחה", issue["url"])
            work.append(f"{link} · {display_date(issue['updated_at'])}" if issue.get("updated_at") else link)
    return work or ["לא נמצא צעד עדכני מתועד."]


def render_brief(data, report_url, history_dir=ROOT / "data" / "history"):
    generated = datetime.fromisoformat(data["generated_at"])
    cutoff = report_cutoff(generated, history_dir)
    sections = []
    for repo in data["active_repos"]:
        recent = [
            commit for commit in repo["commits"]
            if datetime.fromisoformat(commit["author_date"]) > cutoff
        ]
        progress = repo_progress(recent) if recent else "לא נמצא שינוי מאז הבריף הקודם"
        work = open_work(repo, cutoff)
        project = telegram_link(repo["name"], repo["html_url"])
        sections.append("\n".join((
            f"<b>{project}</b>",
            f"<b>מה נעשה</b> — {escape(progress.rstrip('.'))}.",
            f"<b>קומיט אחרון</b> — {latest_commit_line(repo)}",
            f"<b>מה היום</b> — {work[0]}",
            *(f"• {item}" for item in work[1:]),
        )))

    if not sections:
        sections.append("לא נמצאו פרויקטים פעילים באיסוף האחרון.")
    if data.get("errors"):
        sections.append(telegram_link("לפרטי האיסוף החלקי ב־GitHub", report_url))

    date = generated.astimezone(ISRAEL).strftime("%d.%m")
    heading = f"<b>בריף עבודה · {isolate_text(date)}</b>"
    message = heading
    messages = []
    for section in sections:
        candidate = f"{message}\n\n{section}"
        if len(visible_text(rtl_lines(candidate)).encode("utf-16-le")) > 7800:
            messages.append(rtl_lines(message))
            message = f"{heading} · המשך\n\n{section}"
        else:
            message = candidate
    return [*messages, rtl_lines(message)]


def visible_text(message):
    return unescape(re.sub(r"<[^>]+>", "", message))


def telegram_request(token, method, payload):
    request = Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=30) as response:
        data = json.load(response)
    if not data["ok"]:
        raise RuntimeError("Telegram rejected the request.")
    return data["result"]


def show_chat_id(token):
    updates = telegram_request(token, "getUpdates", {"allowed_updates": ["message"]})
    chat_ids = set()
    for update in updates:
        message = update.get("message", {})
        chat = message.get("chat", {})
        if chat.get("type") == "private" and message.get("text") == "/start":
            chat_ids.add(chat["id"])

    if len(chat_ids) != 1:
        print("::error::Expected exactly one private chat with a recent /start message.")
        return 1
    print(f"Private Telegram chat ID: {chat_ids.pop()}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show-chat-id", action="store_true")
    args = parser.parse_args()
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

    if not args.show_chat_id and not token and not chat_id:
        print("::notice::Telegram delivery is disabled until its repository secrets are configured.")
        return 0
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        print("::error::Configure a valid TELEGRAM_BOT_TOKEN from BotFather.")
        return 1

    try:
        if args.show_chat_id:
            return show_chat_id(token)

        if not re.fullmatch(r"[1-9][0-9]*", chat_id):
            print("::error::Set TELEGRAM_CHAT_ID to the numeric ID of your private chat.")
            return 1

        if sha256(chat_id.encode("ascii")).hexdigest() != APPROVED_CHAT_FINGERPRINT:
            print("::error::The configured destination does not match the approved private chat.")
            return 1

        chat = telegram_request(token, "getChat", {"chat_id": int(chat_id)})
        if chat.get("type") != "private" or chat.get("id") != int(chat_id):
            print("::error::Telegram did not verify the approved destination as a private chat.")
            return 1

        repository_url = f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}"
        run_url = f"{repository_url}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
        if os.environ["BRIEF_JOB_STATUS"] == "success":
            with (Path(os.environ["BRIEF_DATA_DIR"]) / "latest.json").open(encoding="utf-8") as source:
                messages = render_brief(json.load(source), run_url)
        else:
            messages = [rtl_lines(
                "בריף GitHub יומי · האיסוף נכשל\n\n"
                f"לא הצלחנו לעדכן את הבריף. {telegram_link('לפרטי הריצה ב־GitHub', run_url)}"
            )]

        delivered_as_expected = True
        for message in messages:
            sent = telegram_request(token, "sendMessage", {
                "chat_id": int(chat_id),
                "text": message,
                "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True},
            })
            delivered_as_expected &= sent.get("text") == visible_text(message)
    except HTTPError as error:
        print(f"::error::Telegram returned HTTP {error.code}. Check the token and private chat setup.")
        return 1
    except (OSError, RuntimeError) as error:
        print(f"::error::Telegram request failed ({type(error).__name__}).")
        return 1
    if delivered_as_expected:
        print("Telegram accepted the daily brief and returned the expected text.")
    else:
        print("::warning::Telegram accepted the message but changed its displayed text.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
