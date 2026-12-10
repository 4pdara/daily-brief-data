"""Email the latest daily brief to the configured Gmail inbox."""

import json
import os
import smtplib
import ssl
from contextlib import closing
from datetime import datetime
from email.headerregistry import Address
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
ISRAEL = ZoneInfo("Asia/Jerusalem")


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

    for repo in data["active_repos"][:6]:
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
            lines.append(f"- {title[:180]} ({commit['short_sha']})")

    if not data["active_repos"]:
        lines.append("לא נמצאה פעילות בשבוע האחרון.")

    if data["errors"]:
        lines.extend(("", "האיסוף היה חלקי. זוהו שגיאות בריפוזיטוריז הבאים:"))
        lines.extend(f"- {error['repo']}" for error in data["errors"])

    lines.extend(("", "הדוח המלא ב־GitHub", report_url, ""))
    return f"בריף GitHub יומי · {generated:%d/%m/%Y}", "\n".join(lines)


def connect_to_gmail(address, password):
    context = ssl.create_default_context()
    for port in (465, 587):
        smtp = None
        try:
            if port == 465:
                smtp = smtplib.SMTP_SSL("smtp.gmail.com", port, timeout=30, context=context)
            else:
                smtp = smtplib.SMTP("smtp.gmail.com", port, timeout=30)
                smtp.starttls(context=context)
            smtp.login(address, password)
        except smtplib.SMTPAuthenticationError:
            smtp.close()
            raise
        except OSError as error:
            if smtp is not None:
                smtp.close()
            print(f"::warning::Gmail connection on port {port} failed ({type(error).__name__}).")
            if port == 587:
                raise
        else:
            return smtp


def main():
    address = os.environ.get("BRIEF_GMAIL_ADDRESS", "").strip()
    password = "".join(os.environ.get("BRIEF_GMAIL_APP_PASSWORD", "").split())
    if not address and not password:
        print("::notice::Daily email is disabled until both BRIEF_GMAIL secrets are configured.")
        return 0
    if not address or not password:
        print("::error::Configure both BRIEF_GMAIL_ADDRESS and BRIEF_GMAIL_APP_PASSWORD.")
        return 1

    server = os.environ["GITHUB_SERVER_URL"]
    repository = os.environ["GITHUB_REPOSITORY"]
    run_url = f"{server}/{repository}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    report_url = f"{server}/{repository}/blob/main/data/latest.md"

    if os.environ["BRIEF_JOB_STATUS"] == "success":
        with (ROOT / "data" / "latest.json").open(encoding="utf-8") as source:
            subject, body = render_brief(json.load(source), report_url)
    else:
        subject = "בריף GitHub יומי · האיסוף נכשל"
        body = f"הנתונים של הריצה הזו לא פורסמו. פרטי הריצה ב־GitHub:\n{run_url}\n"

    mailbox = Address(addr_spec=address)
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = mailbox
    message["To"] = mailbox
    message.set_content(body)

    try:
        with closing(connect_to_gmail(address, password)) as smtp:
            smtp.send_message(message)
    except smtplib.SMTPAuthenticationError:
        print("::error::Gmail rejected SMTP authentication. Check the account and app password.")
        return 1
    except OSError as error:
        print(f"::error::Gmail delivery failed ({type(error).__name__}).")
        return 1
    print("Gmail accepted the daily brief.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
