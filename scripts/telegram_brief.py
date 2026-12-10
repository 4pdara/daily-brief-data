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


def report_cutoff(generated, history_dir):
    for path in sorted(history_dir.glob("????-??-??.json"), reverse=True):
        if path.stem >= generated.date().isoformat():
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


def latest_commit_line(repos):
    candidates = ((repo, commit) for repo in repos for commit in repo["commits"])
    latest = max(candidates, key=lambda pair: datetime.fromisoformat(pair[1]["author_date"]), default=None)
    if latest is None:
        return "לא נמצא קומיט באיסוף האחרון."

    repo, commit = latest
    title = " ".join(commit["message"].split("\n", 1)[0].split())
    if len(title) > 145:
        title = title[:144].rsplit(" ", 1)[0] + "…"
    title = title or "לפרטי הקומיט"
    url = f"{repo['html_url']}/commit/{commit['sha']}"
    time = datetime.fromisoformat(commit["author_date"]).astimezone(ISRAEL).strftime("%d.%m %H:%M")
    return f"{isolate_text(repo['name'])} · {isolate_text(time)}\n{telegram_link(title, url)}"


def open_work(repos, cutoff):
    candidates = []
    for repo in repos:
        completed = set()
        for run in sorted(repo.get("actions_runs", []), key=lambda item: item["created_at"], reverse=True):
            key = (run["workflow"], run["branch"])
            if key in completed or run["conclusion"] not in ("success", "failure", "timed_out"):
                continue
            completed.add(key)
            if run["conclusion"] != "success" and datetime.fromisoformat(run["created_at"]) > cutoff:
                detail = "לברר למה הבדיקה האוטומטית נכשלה"
                if "windows" in (run["workflow"] or "").lower():
                    detail = "לברר למה הבדיקה ב־Windows נכשלה"
                candidates.append((0, repo["name"], detail, run["url"]))
        for item in repo.get("open_pull_requests", []):
            title = short_hebrew(item["title"])
            draft = item.get("draft")
            detail = "להמשיך לעבוד על טיוטה פתוחה" if draft else "לעבור על שינוי שמחכה למיזוג"
            if title:
                detail = f"{detail} — {title}"
            candidates.append((2 if draft else 1, repo["name"], detail, item["url"]))
        for item in repo.get("open_issues", []):
            title = short_hebrew(item["title"])
            detail = f"לטפל בנושא פתוח — {title}" if title else "לעבור על משימה פתוחה"
            candidates.append((3, repo["name"], detail, item["url"]))

    work = []
    seen = set()
    for _, name, detail, url in sorted(candidates, key=lambda row: row[0]):
        if name not in seen:
            work.append(f"• {telegram_link(name, url)} — {escape(detail)}.")
            seen.add(name)
        if len(work) == 4:
            break
    return work


def render_brief(data, report_url, history_dir=ROOT / "data" / "history"):
    generated = datetime.fromisoformat(data["generated_at"])
    cutoff = report_cutoff(generated, history_dir)
    repos = data["active_repos"]
    progress = []
    for repo in repos:
        recent = [
            commit for commit in repo["commits"]
            if datetime.fromisoformat(commit["author_date"]) > cutoff
        ]
        if recent:
            description = repo_progress(recent)
            progress.append(f"• {telegram_link(repo['name'], repo['html_url'])} — {escape(description.rstrip('.'))}.")
        if len(progress) == 5:
            break

    work = open_work(repos, cutoff)
    if data.get("errors"):
        work = work[:3] + [f"• {telegram_link('לבדוק את פרטי האיסוף החלקי', report_url)}."]

    date = generated.astimezone(ISRAEL).strftime("%d.%m")
    return "\n".join((
        f"<b>בריף עבודה · {isolate_text(date)}</b>",
        "",
        "<b>מה נעשה</b>",
        *(progress or ["לא נמצאו שינויים חדשים מאז העדכון הקודם."]),
        "",
        "<b>מה לעבודה היום</b>",
        *(work or ["לא נמצאו כרגע משימות או בדיקות שמצריכות טיפול."]),
        "",
        "<b>הקומיט האחרון</b>",
        latest_commit_line(repos),
    ))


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
        if os.environ["BRIEF_JOB_STATUS"] == "success":
            with (ROOT / "data" / "latest.json").open(encoding="utf-8") as source:
                message = render_brief(json.load(source), f"{repository_url}/blob/main/data/latest.md")
        else:
            run_url = f"{repository_url}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
            message = (
                "בריף GitHub יומי · האיסוף נכשל\n\n"
                f"לא הצלחנו לעדכן את הבריף. {telegram_link('לפרטי הריצה ב־GitHub', run_url)}"
            )

        message = rtl_lines(message)
        sent = telegram_request(token, "sendMessage", {
            "chat_id": int(chat_id),
            "text": message,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        })
    except HTTPError as error:
        print(f"::error::Telegram returned HTTP {error.code}. Check the token and private chat setup.")
        return 1
    except (OSError, RuntimeError) as error:
        print(f"::error::Telegram request failed ({type(error).__name__}).")
        return 1
    expected_text = unescape(re.sub(r"<[^>]+>", "", message))
    if sent.get("text") == expected_text:
        print("Telegram accepted the daily brief and returned the expected text.")
    else:
        print("::warning::Telegram accepted the message but changed its displayed text.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
