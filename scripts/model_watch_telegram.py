"""Send a separate, deterministic model-watch digest to the existing private bot."""
import datetime as dt
import email.utils
import html
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo
from telegram_brief import isolate_text, rtl_lines
from hebrew_headlines_telegram import site_link

ZONE=ZoneInfo("Asia/Jerusalem")
UTC=dt.timezone.utc
PILOT=Path(__file__).with_name("model_watch.py")
FEEDS=(
    ("NewsAI","https://newsai.co.il/feed/"),
    ("nVision AI","https://nvision.me/rss.xml"),
    ("זירת AI","https://ziratai.org/api/rss/news"),
)
SIGNAL={
    "publisher-date-only":"הכרזה עם תאריך, ללא שעת שחרור מאומתת",
    "publisher-announcement":"הכרזה של המפרסם",
    "weight-change":"עדכון משקולות",
    "weights-repository":"מאגר משקולות חדש; מועד שחרור ציבורי לא אומת",
    "gguf-repository":"מאגר GGUF",
    "github-prerelease":"גרסת ניסיון ב-GitHub",
}
NEWS_RE=re.compile(r'\b(?:AI|LLM|GPT|Gemini|Claude|Ideogram|Flux|Hugging Face|GGUF|Mistral|Nano Banana|HappyWan|Meta)\b|בינה מלאכותית|מודל|משקולות|נאנו בננה',re.I)
EXCLUDE=re.compile(r'ניצול חולש|פירוט מתקפה|חולשת יום אפס|הכנת נשק|ייצור נשק',re.I)
HOSTS={'huggingface.co','github.com','bfl.ai','ideogram.ai','openai.com','deepmind.google',
       'newsai.co.il','nvision.me','ziratai.org','www.newsai.co.il','www.nvision.me','www.ziratai.org'}

def clean(s):
    return ' '.join(re.sub(r'[\u202a-\u202e\u2066-\u2069]','',html.unescape(str(s or ''))).split())
def key(s):
    s=clean(s).lower().replace('נאנו בננה','nano banana')
    for k in ('nano banana','happywan','muse ember','flux','ideogram','litagent'):
        frag=re.search(r'\b'+k+r'(?:[ -]\d+(?:\.\d+)*)?',s)
        if frag:return frag.group()
    return ' '.join(re.findall(r'\w+',s))
def safe(u):
    try:
        x=urlsplit(u)
        return isinstance(u,str) and len(u)<1200 and x.scheme=='https' and x.hostname in HOSTS and not x.username and not x.password
    except (TypeError,ValueError,AttributeError):
        return False
def feed(worker, start, end):
    label, u=worker
    try:
        with urlopen(Request(u,headers={'User-Agent':'TechWeb-ModelWatch/1.0'}),timeout=12) as response:
            b=response.read(1_800_001)
        if len(b)>1_800_000 or re.search(br'<!\s*(?:DOCTYPE|ENTITY)',b,re.I):
            raise ValueError()
        tree=ET.fromstring(b)
        if tree.find('channel') is None:raise ValueError()
        rows=[]
        for x in tree.findall('./channel/item')[:75]:
            try:
                stamp=email.utils.parsedate_to_datetime(x.findtext('pubDate',''))
                if not stamp.tzinfo or not start<=stamp<end:continue
            except (ValueError,TypeError,AttributeError):continue
            title=clean(x.findtext('title'))
            link=clean(x.findtext('link'))
            if safe(link) and re.search('[א-ת]{2}',title) and NEWS_RE.search(title) and not EXCLUDE.search(title):
                rows.append((stamp,title,link,label))
        return rows,False
    except (OSError,ValueError,ET.ParseError):
        return [],True
def models(start,end):
    with tempfile.TemporaryDirectory() as t:
        p=subprocess.run([sys.executable,str(PILOT),start.isoformat(),end.isoformat()],cwd=t,
                         capture_output=True,text=True,timeout=150)
        if p.returncode:raise RuntimeError('Model source scan failed')
        result=json.loads((Path(t)/"model-watch-results.json").read_text(encoding="utf-8"))
    return result
def fmt(data, articles, failed, test, start, end):
    esc=html.escape
    date=end.astimezone(ZONE)
    short_date=isolate_text(date.strftime("%d.%m.%Y"))
    range_text=isolate_text(f"{start.astimezone(ZONE):%d.%m %H:%M}–{date:%d.%m %H:%M}")
    lines=[f"<b>מעקב מודלי {isolate_text('AI')} | {short_date}</b>"+(" · הודעת ניסיון" if test else ""),
           f"חלון בדיקה: {range_text}, שעון ישראל.",
           "", "<b>מה אותר במקורות הרשמיים</b>"]
    seen=set();n=0
    for x in data.get('candidates',[]):
        title=clean(x.get('name')); kind=x.get("kind");url=x.get("url")
        # A code release is not automatically a model.
        if kind not in SIGNAL or not title or not safe(url) or EXCLUDE.search(title):continue
        if kind=="publisher-date-only" and x.get("date")!=start.astimezone(ZONE).date().isoformat():
            continue
        unique=key(title)
        if unique in seen:continue
        seen.add(unique)
        lines.append(f'• <a href="{esc(url,quote=True)}">{isolate_text(title[:125])}</a> · {SIGNAL[kind]}')
        n+=1
        if n==4:break
    if n==0:lines.append("לא אותר עדכון מודל מתאים במקורות שנבדקו.")
    lines+=["","<b>כותרות ממקורות בעברית</b>"]
    h=0;seen=set()
    for _,title,url,label in sorted(articles,reverse=True):
        unique=key(title)
        if unique in seen:continue
        seen.add(unique)
        lines.append(f'• <a href="{esc(url,quote=True)}">{isolate_text(title[:165])}</a> · {isolate_text(label)}')
        h+=1
        if h==4:break
    if h==0:lines.append("לא נמצאו כותרות מתאימות בפידים שנבדקו.")
    if failed or data.get("sourceFailures"):
        lines+=["","חלק מהמקורות לא היו זמינים; הכיסוי חלקי."]
    lines+=["","איתור אוטומטי ללא מודל AI. זו רשימת עדכונים, לא אימות מלא של שחרור או ביצועים.",
            *([f'<a href="{esc(site_link()+"/",quote=True)}">יומן המודלים של Tech-web</a>'] if site_link() else [])]
    return rtl_lines("\n".join(lines)), n, h
def main():
    mode=sys.argv[1] if len(sys.argv)>1 else ""
    test=mode=="--test"
    if mode not in ("","--test"):return 1
    end=(dt.datetime(2026,12,10,8,tzinfo=ZONE) if test
         else dt.datetime.now(ZONE).replace(hour=8,minute=0,second=0,microsecond=0))
    end=end.astimezone(UTC);start=end-dt.timedelta(hours=24)
    token=os.environ.get('TELEGRAM_BOT_TOKEN','').strip()
    chat=os.environ.get('TELEGRAM_CHAT_ID','').strip()
    if not re.fullmatch(r'\d+:[A-Za-z0-9_-]+',token) or not re.fullmatch(r'[1-9]\d*',chat):
        print("::error::Existing private Telegram settings are unavailable.")
        return 1
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs=[pool.submit(feed,x,start,end) for x in FEEDS]
        scan=pool.submit(models,start,end)
        articles=[]; failed=0
        for f in jobs:
            rows,err=f.result();articles+=rows;failed+=int(err)
        try:data=scan.result()
        except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired):
            data={"candidates":[],"sourceFailures":["scan failed"]}
    body,n,h=fmt(data,articles,failed,test,start,end)
    if not data.get('sourcesOK') and failed==len(FEEDS):
        print("::error::No usable source; not sending an empty brief.")
        return 1
    try:
        packet={"chat_id":int(chat),"text":body,"parse_mode":"HTML","link_preview_options":{"is_disabled":True}}
        req=Request(f"https://api.telegram.org/bot{token}/sendMessage",data=json.dumps(packet,ensure_ascii=False).encode(),
                    headers={"Content-Type":"application/json"},method="POST")
        with urlopen(req,timeout=25) as r:
            response=json.load(r)
        if not response.get("ok") or response.get("result",{}).get("chat",{}).get("type")!="private":
            raise ValueError()
    except (OSError,ValueError):
        print("::error::Telegram delivery could not be confirmed.")
        return 1
    print(f"Telegram accepted private model digest: {n} model signals and {h} Hebrew headlines; test={test}.")
    return 0

if __name__=="__main__":
    sys.exit(main())
