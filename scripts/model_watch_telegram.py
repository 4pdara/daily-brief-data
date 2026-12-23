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
from model_rules import host_allowed
from model_sources import LINK_DOMAINS

ZONE=ZoneInfo("Asia/Jerusalem")
UTC=dt.timezone.utc
PILOT=Path(__file__).with_name("model_watch.py")
FEEDS=(
    ("NewsAI","https://newsai.co.il/feed/"),
    ("nVision AI","https://nvision.me/rss.xml"),
    ("זירת AI","https://ziratai.org/api/rss/news"),
)
NEWS_RE=re.compile(r'\b(?:AI|LLM|GPT|Gemini|Claude|Ideogram|Flux|Hugging Face|GGUF|Mistral|Nano Banana|HappyWan|Meta)\b|בינה מלאכותית|מודל|משקולות|נאנו בננה',re.I)
EXCLUDE=re.compile(r'ניצול חולש|פירוט מתקפה|חולשת יום אפס|הכנת נשק|ייצור נשק',re.I)
HEBREW_HOSTS=('newsai.co.il','nvision.me','ziratai.org')
KIND_SHORT={"announcement":"הכרזה רשמית","hf-new":"כרטיס מודל ב-Hugging Face","hf-weights":"משקולות חדשות ב-Hugging Face",
            "github-release":"release ב-GitHub","api-catalog":"קטלוג API","changelog":"יומן שינויים רשמי",
            "leaderboard":"חדש בטבלה עצמאית","press":"דיווחים בתקשורת"}
SKIP_TEXT={"quantization only":"quantization","adapter or LoRA":"LoRA","merge":"merge","community fine-tune":"fine-tune קהילתי",
           "adapter, merge or community variant":"גרסה קהילתית","not an official organisation":"לא מארגון רשמי",
           "model card without weight files":"כרטיס בלי משקולות","code release without a model":"release של קוד בלי מודל","dataset":"dataset"}
MAX_MODELS=8
LIMIT=3900

def clean(s):
    return ' '.join(re.sub(r'[\u202a-\u202e\u2066-\u2069]','',html.unescape(str(s or ''))).split())
def key(s):
    s=clean(s).lower().replace('נאנו בננה','nano banana')
    for k in ('nano banana','happywan','muse ember','flux','ideogram','litagent'):
        frag=re.search(r'\b'+k+r'(?:[ -]\d+(?:\.\d+)*)?',s)
        if frag:return frag.group()
    return ' '.join(re.findall(r'\w+',s))
def safe(u, domains=None):
    """https link to an official source (announcement, model card, repo, docs) or a Hebrew news site."""
    return host_allowed(u, domains if domains is not None else LINK_DOMAINS | set(HEBREW_HOSTS))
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
                         capture_output=True,text=True,timeout=330)
        print(p.stdout[-6000:])
        if p.returncode:raise RuntimeError('Model source scan failed')
        raw=(Path(t)/"model-watch-results.json").read_text(encoding="utf-8")
        result=json.loads(raw)
    keep=os.environ.get("MODEL_RESULT_OUT","").strip()
    if keep:Path(keep).write_text(raw,encoding="utf-8")  # the site feed step reads this copy
    return result
def human(n):
    try:n=float(n)
    except (TypeError,ValueError):return None
    for div,unit in ((1e12,"T"),(1e9,"B"),(1e6,"M")):
        if n>=div:return f"{n/div:.1f}".rstrip("0").rstrip(".")+unit
    return None
def card_text(card):
    if not card:return []
    out=[]
    if human(card.get("params")):out.append(f"{isolate_text(human(card['params']))} פרמטרים")
    if card.get("active"):out.append(f"{isolate_text(card['active'])} פעילים")
    if isinstance(card.get("moe"),list) and len(card["moe"])==2:
        out.append(f"{isolate_text('MoE')}: {isolate_text(str(card['moe'][0]))} מתוך {isolate_text(str(card['moe'][1]))} מומחים")
    ctx=card.get("context")
    if isinstance(ctx,int) and ctx>=1024:out.append(f"הקשר {isolate_text(str(round(ctx/1024))+'K')}")
    if card.get("license"):out.append(f"רישיון {isolate_text(card['license'])}")
    if card.get("gated"):out.append("גישה בבקשה")
    return out
def model_lines(c):
    esc=html.escape
    title=clean(c.get("name"))[:110]
    url=c.get("url")
    head=f'<a href="{esc(url,quote=True)}">{isolate_text(title)}</a>' if url and safe(url) else isolate_text(title)
    more=f" ({isolate_text(str(c['variants']))} גרסאות)" if (c.get("variants") or 0)>1 else ""
    lines=[f"• {head}{more} · {esc(c.get('status',''))}"]
    kinds=[KIND_SHORT[k] for k in c.get("kinds",[]) if k in KIND_SHORT]
    details=["מקור: "+" + ".join(kinds)] if kinds else []
    details+=card_text(c.get("card"))
    press=(c.get("extra") or {}).get("press")
    if press:details.append("דיווחו: "+isolate_text(", ".join(clean(o) for o,_ in press[:3])))
    paper=c.get("paper")
    if paper and len(paper)==2 and safe(paper[1],{"arxiv.org","huggingface.co"}):
        details.append(f'<a href="{esc(paper[1],quote=True)}">דוח טכני</a> ({isolate_text(paper[0])})')
    quant=c.get("quant") or {}
    local=[]
    if quant.get("gguf"):local.append("GGUF: "+", ".join(quant["gguf"][:3]))
    if quant.get("mlx"):local.append("MLX")
    local+=list(c.get("local") or [])[:3]
    if local:details.append(f"הרצה מקומית: {isolate_text('; '.join(local))} (קבצים קיימים, הרצה לא נבדקה)")
    if c.get("bench"):details.append("בדיקה עצמאית: "+isolate_text(", ".join(c["bench"][:3])))
    if c.get("news"):details.append("דווח גם ב: "+isolate_text(", ".join(c["news"][:3])))
    if details:lines.append("↳ "+" · ".join(details))
    return lines
def fmt(data, articles, failed, test, start, end):
    esc=html.escape
    date=end.astimezone(ZONE)
    short_date=isolate_text(date.strftime("%d.%m.%Y"))
    range_text=isolate_text(f"{start.astimezone(ZONE):%d.%m %H:%M}–{date:%d.%m %H:%M}")
    head=[f"<b>מעקב מודלי {isolate_text('AI')} | {short_date}</b>"+(" · הודעת ניסיון" if test else ""),
          f"חלון בדיקה: {range_text}, שעון ישראל.",
          "", "<b>מודלים חדשים</b>"]
    models=[]
    for c in data.get('candidates',[]):
        if not clean(c.get('name')) or EXCLUDE.search(clean(c.get('name'))):continue
        if not set(c.get("kinds",[]))&set(KIND_SHORT):continue
        models.append(model_lines(c))
    lines_h=["","<b>כותרות ממקורות בעברית</b>"]
    h=0;seen=set()
    for _,title,url,label in sorted(articles,reverse=True):
        unique=key(title)
        if unique in seen:continue
        seen.add(unique)
        lines_h.append(f'• <a href="{esc(url,quote=True)}">{isolate_text(title[:165])}</a> · {isolate_text(label)}')
        h+=1
        if h==4:break
    if h==0:lines_h.append("לא נמצאו כותרות מתאימות בפידים שנבדקו.")
    sources=data.get("sources") or []
    total=len(sources) or len(data.get("sourcesOK",[]))+len(data.get("sourceFailures",[]))
    ok=len(data.get("sourcesOK",[]))
    foot=[""]
    if total:
        foot.append(f"נבדקו {isolate_text(str(ok))} מתוך {isolate_text(str(total))} מקורות: הכרזות, {isolate_text('Hugging Face')}, {isolate_text('GitHub')}, קטלוגי {isolate_text('API')}, מאמרים, בנצ'מרקים, הרצה מקומית וחדשות.")
    skipped=data.get("skipped") or {}
    if skipped:
        parts=sorted({SKIP_TEXT.get(k,k) for k in skipped})
        foot.append(f"סוננו {isolate_text(str(sum(skipped.values())))} פריטים ({esc(', '.join(parts))}).")
    if failed or data.get("sourceFailures"):
        foot.append("חלק מהמקורות לא היו זמינים; הכיסוי חלקי.")
    foot+=["אין כאן נתוני ביצועים של יצרנים. \"בדיקה עצמאית\" = שם המודל מופיע בטבלת בנצ'מרק חיצונית. קישורים רק למקור רשמי.",
           *([f'<a href="{esc(site_link()+"/",quote=True)}">יומן המודלים של Tech-web</a>'] if site_link() else [])]
    for count in range(min(len(models),MAX_MODELS),-1,-1):
        body=list(head)
        for m in models[:count]:body+=m
        if count==0:body.append("לא אותר מודל חדש בחלון הזה.")
        if len(models)>count:body.append(f"ועוד {isolate_text(str(len(models)-count))} פריטים ביומן הריצה.")
        text=rtl_lines("\n".join(body+lines_h+foot))
        if len(text)<=LIMIT:return text,count,h
    return text,0,h
def main():
    mode=sys.argv[1] if len(sys.argv)>1 else ""
    test=mode=="--test"
    if mode not in ("","--test"):return 1
    # Tests use the same latest 08:00-08:00 window as the daily digest, labelled as a test.
    now=dt.datetime.now(ZONE)
    end=now.replace(hour=8,minute=0,second=0,microsecond=0)
    if end>now:end-=dt.timedelta(days=1)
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
