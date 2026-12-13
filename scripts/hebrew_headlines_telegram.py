"""Send the public Tech-web Hebrew headlines snapshot to the existing private bot."""
import datetime as dt
import html
import json
import os
import re
import sys
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from telegram_brief import isolate_text, rtl_lines

SITE = "https://tech-web-pied.vercel.app/hebrew-news.html"
SNAPSHOT = "https://tech-web-pied.vercel.app/data/hebrew-headlines.json"
ZONE = ZoneInfo("Asia/Jerusalem")
CATEGORIES = {"economy": "כלכלה", "science": "מדע", "technology": "טכנולוגיה", "consumer": "צרכנות"}
ROOTS = ('ynet.co.il','hayadan.org.il','news.google.com')
MAX_BYTES = 300_000

def cleaned(s, cap):
    return ' '.join(str(s or '').split())[:cap].strip()

def accepted_link(s):
    try:
        p = urlsplit(s)
        host = (p.hostname or "").lower()
        return p.scheme == "https" and not p.username and not p.password and len(s) < 3000 and any(
            host == h or host.endswith('.'+h) for h in ROOTS)
    except (TypeError, ValueError):
        return False

def format_message(data, test=False):
    esc=html.escape
    stamp=dt.datetime.fromisoformat(data["checkedAt"]).astimezone(ZONE)
    date = isolate_text(stamp.strftime("%d.%m.%Y"))
    parts=[f"<b>חדשות בעברית | {date}</b>" + (" · הודעת ניסיון" if test else "")]
    count=0
    for key, label in CATEGORIES.items():
        parts.append(f"\n<b>{label}</b>")
        rows = [x for x in data["items"] if x.get("category") == key and
                isinstance(x.get("title"),str) and re.search('[א-ת]{2}',x["title"]) and accepted_link(x.get("url"))][:2]
        for x in rows:
            source=cleaned(x.get('source'),55)
            parts.append(f'• <a href="{esc(x["url"],quote=True)}">{isolate_text(cleaned(x["title"],185))}</a>'
                         + (f' · {isolate_text(source)}' if source else ''))
            count+=1
        if not rows:
            parts.append("לא נמצאו כותרות מתאימות באוסף.")
    if data.get("sourceFailures"):
        parts.append("\nחלק מהמקורות לא היו זמינים בבדיקה.")
    parts.append(f'\n<a href="{SITE}">כל הכותרות וסינון באתר</a>')
    if not count:
        raise ValueError("No eligible headlines")
    return rtl_lines("\n".join(parts)), count

# The morning cron starts Tech-web's collector together with this send, so a regular
# run waits up to about eight minutes for the new snapshot to reach the live site.
ATTEMPTS = {True: 4, False: 13}

def is_fresh(data, now, test):
    instant=dt.datetime.fromisoformat(data["checkedAt"]).astimezone(ZONE)
    return (dt.timedelta(minutes=-10) <= now-instant <= dt.timedelta(hours=36 if test else 3)
            and isinstance(data["items"],list))

def get_snapshot(test):
    attempts=ATTEMPTS[test]
    for attempt in range(attempts):
        now=dt.datetime.now(ZONE)
        req=Request(f"{SNAPSHOT}?t={int(time.time())}",
                    headers={"Cache-Control":"no-cache","User-Agent":"Tech-web-headlines-brief"})
        try:
            with urlopen(req,timeout=12) as r:
                body=r.read(MAX_BYTES+1)
            if len(body)>MAX_BYTES:
                raise ValueError("oversize")
            data=json.loads(body)
            if is_fresh(data, now, test):
                return data
        except (OSError,ValueError,KeyError,TypeError):
            pass
        if attempt<attempts-1:
            time.sleep(35 if test else 40)
    raise RuntimeError("No fresh public snapshot is available; not sending stale headlines")

def main():
    test="--test-send" in sys.argv[1:]
    token=os.environ.get("TELEGRAM_BOT_TOKEN","").strip()
    chat=os.environ.get("TELEGRAM_CHAT_ID","").strip()
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+",token) or not re.fullmatch(r"[1-9][0-9]*",chat):
        print("::error::Existing private Telegram bot secrets are not configured.")
        return 1
    try:
        data=get_snapshot(test)
        message, count=format_message(data,test)
    except (RuntimeError,ValueError,KeyError,TypeError):
        print("::error::There is no fresh Hebrew headline snapshot to send.")
        return 1
    try:
        body=json.dumps({"chat_id":int(chat),"text":message,"parse_mode":"HTML",
                         "link_preview_options":{"is_disabled":True}},ensure_ascii=False).encode()
        req=Request(f"https://api.telegram.org/bot{token}/sendMessage",
                    headers={"Content-Type":"application/json"},data=body,method="POST")
        with urlopen(req,timeout=25) as r:
            result=json.load(r)
        if not result.get("ok") or result.get("result",{}).get("chat",{}).get("type")!="private":
            raise RuntimeError("Unexpected Telegram confirmation")
    except (OSError,ValueError,RuntimeError):
        print("::error::Telegram delivery could not be confirmed.")
        return 1
    print(f"Telegram accepted the separate private Hebrew news message ({count} headlines).")
    return 0

if __name__=="__main__":
    sys.exit(main())
