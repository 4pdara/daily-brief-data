"""Send the daily brief to the configured private Telegram chat."""

import argparse
import json
import os
import re
from hashlib import sha256
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
ISRAEL = ZoneInfo("Asia/Jerusalem")
# Fingerprint of the private chat verified through the bot setup run.
APPROVED_CHAT_FINGERPRINT = "322f81c2dc6a7be5f11540e6cde47a49fd28d88afcce7d198f1f6e1c27cf0ae1"


def render_brief(data, report_url):
    generated = datetime.fromisoformat(data["generated_at"]).astimezone(ISRAEL)
    stats = data["stats"]
    lines = [
        f"עודכן ב־{generated:%d/%m/%Y %H:%M} שעון ישראל",
        f"{stats['repos_total']} ריפוזיטוריז בסך הכול · "
        f"{stats['repos_active']} פעילים בשבוע האחרון",
        "",
        "פעילות אחרונה לפי ריפוזיטורי",
    ]

    for repo in data["active_repos"][:5]:
        commits = repo["commits"]
        lines.extend((
            "",
            f"{repo['name']} · {len(commits)} קומיטים שנאספו בחלון של 96 שעות",
            f"{len(repo['open_pull_requests'])} בקשות מיזוג פתוחות · "
            f"{len(repo['open_issues'])} Issues פתוחים",
            repo["html_url"],
        ))
        for commit in sorted(commits, key=lambda item: item["author_date"], reverse=True)[:3]:
            title, *_ = commit["message"].split("\n", 1)
            lines.append(f"- {title[:110]} ({commit['short_sha']})")

    if not data["active_repos"]:
        lines.append("לא נמצאה פעילות בשבוע האחרון.")

    if data["errors"]:
        lines.extend(("", "האיסוף היה חלקי. זוהו שגיאות בריפוזיטוריז הבאים"))
        lines.extend(f"- {error['repo']}" for error in data["errors"])

    heading = f"בריף GitHub יומי · {generated:%d/%m/%Y}"
    footer = f"\n\nהדוח המלא ב־GitHub\n{report_url}"
    message = "\n".join((heading, "", *lines))
    if len((message + footer).encode("utf-16-le")) > 8000:
        message = message.encode("utf-16-le")[: 7998 - len(footer.encode("utf-16-le"))].decode(
            "utf-16-le", errors="ignore"
        ).rstrip() + "…"
    return message + footer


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
                f"הנתונים של הריצה הזו לא פורסמו. פרטי הריצה ב־GitHub\n{run_url}"
            )

        telegram_request(token, "sendMessage", {
            "chat_id": int(chat_id),
            "text": message,
            "link_preview_options": {"is_disabled": True},
        })
    except HTTPError as error:
        print(f"::error::Telegram returned HTTP {error.code}. Check the token and private chat setup.")
        return 1
    except (OSError, RuntimeError) as error:
        print(f"::error::Telegram request failed ({type(error).__name__}).")
        return 1
    print("Telegram accepted the daily brief.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
