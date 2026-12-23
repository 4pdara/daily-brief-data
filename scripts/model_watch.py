#!/usr/bin/env python3
"""Read-only model release discovery across eight layers; no AI, no website writes.

Usage: model_watch.py START END   (ISO times with UTC offset, window up to 3 days)
Writes model-watch-results.json in the current directory and prints a summary.

Discovery (can create an entry): official announcements, Hugging Face model
cards (by creation date, or made public since the last scan), GitHub releases of
official organisations, API catalogs, official changelogs, new names on independent
leaderboards, and launches reported by three or more news sites. Enrichment only: arXiv/daily papers,
independent benchmarks (verification), local-run engines and GGUF/MLX uploads,
news (cross-checking). Every source runs on its own; a failure or block is
recorded and the rest continues. The rules live in model_rules.py.

What earlier scans saw is read from site/seen-models.json (MODEL_SEEN overrides the
path); model_site_feed.py updates it. Without that file only dates inside the window count.
"""
import concurrent.futures as cf
import datetime as d
import gzip
import html
from html.parser import HTMLParser
import json
import os
import pathlib
import re
import socket
import sys
import threading
import time
from urllib import error as urlerror, parse, request
import xml.etree.ElementTree as ET

import model_card as M
import model_rules as R
import model_sources as S

UTC = d.timezone.utc
UA = "Mozilla/5.0 (compatible; TechWeb-ModelWatch/2.0; +https://github.com/4pdara/daily-brief-data)"
HOST_LIMITS = {"huggingface.co": 4, "api.github.com": 4, "export.arxiv.org": 1}
BUDGET = float(os.environ.get("MODEL_WATCH_BUDGET", "230"))
DEADLINE = time.monotonic() + BUDGET
ATOM = "{http://www.w3.org/2005/Atom}"
_sems, _sem_lock = {}, threading.Lock()


def window(argv):
    if len(argv) > 2:
        start, end = d.datetime.fromisoformat(argv[1]), d.datetime.fromisoformat(argv[2])
    else:
        end = d.datetime.now(UTC)
        start = end - d.timedelta(days=1)
    if start.utcoffset() is None or end.utcoffset() is None or not d.timedelta(0) < end - start <= d.timedelta(days=3):
        raise SystemExit("Explicit UTC offset and window of up to 3 days required")
    return start.astimezone(UTC), end.astimezone(UTC)


START, END = window(sys.argv) if __name__ == "__main__" else (None, None)


# ------------------------------------------------------------ memory ----
SEEN_PATH = pathlib.Path(os.environ.get("MODEL_SEEN") or pathlib.Path(__file__).resolve().parents[1] / "site/seen-models.json")
LATE_DAYS = 30      # a page created up to this long ago may still turn public now


def load_seen():
    try:
        data = json.loads(SEEN_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


SEEN = load_seen()
VISIBLE = {"hf": {}, "orgs": [], "boards": {}, "press": []}
_visible_lock = threading.Lock()


def feed_keys():
    """Models already in the public feed, so press reports do not repeat them."""
    try:
        return {m.get("key") for m in json.loads((SEEN_PATH.parent / "models-feed.json").read_text(encoding="utf-8"))["models"]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return set()


def hf_fresh(m, org=None):
    """(is new, date): created in the window, or public now and not in any earlier scan.
    The second test needs an organisation that an earlier scan already read, so adding
    an organisation (or a day its page failed) does not report its older models as new."""
    name, created = m.get("id") or m.get("modelId") or "", R.parse_time(m.get("createdAt"))
    if not isinstance(created, d.datetime) or created >= END:
        return False, None
    if created >= START - d.timedelta(days=LATE_DAYS):
        with _visible_lock:
            VISIBLE["hf"][name] = m.get("createdAt")
    if created >= START:
        return True, m.get("createdAt")
    known = SEEN.get("hf") or {}
    if org is None or org not in (SEEN.get("orgs") or []) or name in known or created < START - d.timedelta(days=LATE_DAYS):
        return False, None
    changed = R.parse_time(m.get("lastModified"))
    return True, (changed if isinstance(changed, d.datetime) and START <= changed < END else END).isoformat()


# ---------------------------------------------------------------- HTTP ----
def _sem(host):
    with _sem_lock:
        if host not in _sems:
            _sems[host] = threading.Semaphore(HOST_LIMITS.get(host, 3))
        return _sems[host]


def get(url, accept="*/*", limit=6_000_000, timeout=15):
    p = parse.urlsplit(url)
    if p.scheme != "https" or not p.hostname:
        raise ValueError("https only")
    headers = {"User-Agent": UA, "Accept": accept, "Accept-Language": "en-US,en;q=0.8"}
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if p.hostname == "api.github.com":
        headers["X-GitHub-Api-Version"] = "2022-11-28"
        if token:
            headers["Authorization"] = "Bearer " + token
    for attempt in (0, 1):
        if time.monotonic() > DEADLINE:
            raise TimeoutError("scan time budget used")
        try:
            with _sem(p.hostname):
                with request.urlopen(request.Request(url, headers=headers), timeout=timeout) as f:
                    body = f.read(limit + 1)
            if len(body) > limit:
                raise ValueError("response too large")
            if body[:2] == b"\x1f\x8b":          # some servers gzip without being asked
                body = gzip.decompress(body)[:limit]
            return body
        except urlerror.HTTPError as e:
            retry = e.headers.get("Retry-After", "3") if e.headers else "3"
            if e.code in (429, 500, 502, 503, 504) and attempt == 0:
                time.sleep(min(int(retry) if str(retry).isdigit() else 3, 10))
                continue
            raise


def get_json(url, **kw):
    return json.loads(get(url, accept="application/json", **kw))


def reason(ex):
    if isinstance(ex, urlerror.HTTPError):
        return {401: "needs API key or sign-in", 403: "blocked (HTTP 403)", 404: "not found (HTTP 404)",
                429: "rate limited (HTTP 429)"}.get(ex.code, f"HTTP {ex.code}")
    if isinstance(ex, (TimeoutError, socket.timeout)):
        return "timeout"
    if isinstance(ex, urlerror.URLError):
        return "unreachable"
    if isinstance(ex, (ET.ParseError, json.JSONDecodeError)):
        return "unreadable response"
    return (str(ex) or type(ex).__name__)[:80]


XML_PROLOG = re.compile(br"\A(?:\xef\xbb\xbf)?(?:\s+|<\?.*?\?>|<!--.*?-->)*", re.S)


def xml(body):
    # Refuse a DOCTYPE (entity declarations) in the prolog; text inside items is fine.
    rest = body[XML_PROLOG.match(body).end():][:200]
    if re.match(br"<!\s*(?:DOCTYPE|ENTITY)", rest, re.I):
        raise ValueError("XML with DOCTYPE refused")
    return ET.fromstring(body)


def clean(s):
    return " ".join(re.sub(r"[\u202a-\u202e\u2066-\u2069]", "", html.unescape(str(s or ""))).split())


def signal(name, kind, url, date, source, domains=None, **extra):
    name = clean(name)[:160]
    if not name:
        return None
    if url and domains is not None and not R.host_allowed(url, domains):
        url = None
    return {"name": name, "kind": kind, "url": url, "date": str(date) if date else None,
            "source": source, "extra": extra}


# ------------------------------------------------------------- parsing ----
def feed_items(body):
    root = xml(body)
    items = []
    for x in root.iter("item"):
        items.append((x.findtext("title") or "", (x.findtext("link") or "").strip(),
                      x.findtext("pubDate") or x.findtext("{http://purl.org/dc/elements/1.1/}date") or ""))
    for x in root.iter(ATOM + "entry"):
        link = ""
        for l in x.findall(ATOM + "link"):
            if l.get("rel", "alternate") == "alternate":
                link = l.get("href", "")
                break
        items.append((x.findtext(ATOM + "title") or "", link,
                      x.findtext(ATOM + "published") or x.findtext(ATOM + "updated") or ""))
    if not items and root.find("channel") is None and root.tag != ATOM + "feed":
        raise ValueError("not an RSS or Atom feed")
    return items


class PageInfo(HTMLParser):
    """Title and publication date of one article page."""
    def __init__(self):
        super().__init__()
        self.meta, self.times, self.title, self._in_title = {}, [], [], False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            k = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if k and a.get("content"):
                self.meta.setdefault(k, a["content"])
        elif tag == "time" and a.get("datetime"):
            self.times.append(a["datetime"])
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title.append(data)


PUBLISHED_JSON = re.compile(r'"(?:datePublished|publishedAt|published_at|publishDate|publishedOn|'
                            r'firstPublishedAt)"\s*:\s*"([^"]{8,40})"')


def page_info(body):
    raw = body.decode("utf-8", "replace")
    p = PageInfo()
    p.feed(raw)
    title = p.meta.get("og:title") or p.meta.get("twitter:title") or clean(" ".join(p.title))
    for value in (p.meta.get("article:published_time"), p.meta.get("og:published_time"),
                  p.meta.get("datepublished"), p.meta.get("date"),
                  *(m.group(1) for m in PUBLISHED_JSON.finditer(raw[:400000])), *p.times):
        t = R.parse_time(value) if value else None
        if t is None and value:
            dates = R.text_dates(value)
            t = dates[0] if dates else None
        if t:
            return clean(title), t
    return clean(title), None


class Links(HTMLParser):
    """Anchors on a listing page with their text and the text right after them."""
    def __init__(self):
        super().__init__()
        self.links, self.cur, self.depth = [], None, 0

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.cur = [dict(attrs).get("href") or "", [], []]
            self.links.append(self.cur)
        elif tag in ("script", "style"):
            self.depth += 1

    def handle_endtag(self, tag):
        if tag == "a":
            self.cur = None
        elif tag in ("script", "style") and self.depth:
            self.depth -= 1

    def handle_data(self, data):
        if self.depth or not self.links:
            return
        if self.cur is not None:
            self.cur[1].append(data)
        elif sum(map(len, self.links[-1][2])) < 160:
            self.links[-1][2].append(data)


def html_text(body):
    raw = body.decode("utf-8", "replace")
    raw = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<(?:br|/p|/li|/h[1-6]|/div|/tr|/section|/article|h[1-6][^>]*)>", "\n", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    return "\n".join(clean(line) for line in html.unescape(raw).splitlines() if line.strip())


# ------------------------------------------------- discovery: official ----
DEBUG = {}


def first_working(fn, src, url_index):
    """A source may list several addresses; the first that reads wins."""
    urls = src[url_index] if isinstance(src[url_index], tuple) else (src[url_index],)
    last = None
    for u in urls:
        try:
            return fn(src[:url_index] + (u,) + src[url_index + 1:])
        except (OSError, ValueError, ET.ParseError) as ex:
            if isinstance(ex, TimeoutError):
                raise
            last = ex
    raise last


def official(src):
    return first_working(_official, src, 2)


def _official(src):
    name, kind, url, domain, path = src
    if kind == "feed":
        out = []
        for title, link, when in feed_items(get(url, accept="application/rss+xml, application/atom+xml, */*")):
            if R.in_window(when, START, END) and R.model_title(title):
                out.append(signal(title, "announcement", link, R.parse_time(when), name, [domain]))
        return out
    if kind == "sitemap":
        root = xml(get(url, accept="application/xml"))
        ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
        recent = []
        for u in root.iter(ns + "url"):
            loc, mod = (u.findtext(ns + "loc") or "").strip(), R.parse_time(u.findtext(ns + "lastmod"))
            if not loc or not re.search(path, parse.urlsplit(loc).path) or mod is None:
                continue
            mod_day = mod.date() if isinstance(mod, d.datetime) else mod
            if mod_day >= (START - d.timedelta(days=1)).date():
                recent.append((str(mod), loc))
        return articles(name, domain, [loc for _, loc in sorted(recent, reverse=True)[:6]])
    # Listing page: dates from the listing, else from the newest article pages.
    body = get(url, accept="text/html")
    parser = Links()
    parser.feed(body.decode("utf-8", "replace"))
    seen, rows = set(), []
    for href, text, after in parser.links:
        link = parse.urljoin(url, href.strip())
        p = parse.urlsplit(link)
        if not R.host_allowed(link, [domain]) or not re.search(path, p.path) or link.split("#")[0] in seen:
            continue
        seen.add(link.split("#")[0])
        text, after = clean(" ".join(text)), clean(" ".join(after))
        dates = R.text_dates(text + " " + after)
        rows.append((link, text, dates[0] if dates else None))
    if not rows:
        DEBUG[name] = f"{len(parser.links)} anchors; sample: " + ", ".join(h for h, _, _ in parser.links[:12])
        raise ValueError("no article links (page may need JavaScript)")
    if any(day for _, _, day in rows):
        out = []
        for link, text, day in rows:
            title = re.sub(r"\s+", " ", re.sub("|".join(p.pattern for p in R.DATE_PATTERNS), " ", text, flags=re.I)).strip()
            if day and R.in_window(day, START, END) and R.model_title(title):
                out.append(signal(title[:140], "announcement", link, day, name, [domain]))
        return out
    return articles(name, domain, [link for link, _, _ in rows[:5]])


def articles(source, domain, links):
    out, dated = [], 0
    for link in links:
        try:
            title, when = page_info(get(link, accept="text/html"))
        except (OSError, ValueError) as ex:
            if isinstance(ex, TimeoutError):
                raise
            continue
        if when is None:
            continue
        dated += 1
        if R.in_window(when, START, END) and R.model_title(title):
            out.append(signal(title, "announcement", link, when, source, [domain]))
    if links and not dated:
        raise ValueError("no publication dates found on article pages")
    return out


# ------------------------------------------------------ discovery: HF ----
SKIPPED = {}
_skip_lock = threading.Lock()


def skipped(why):
    with _skip_lock:
        SKIPPED[why] = SKIPPED.get(why, 0) + 1


def hf_files(m):
    files = [s.get("rfilename", "") for s in m.get("siblings") or []]
    if not files:
        try:
            files = [s.get("rfilename", "") for s in get_json(
                "https://huggingface.co/api/models/" + parse.quote(m["id"], safe="/")).get("siblings") or []]
        except (OSError, ValueError):
            files = []
    return files


def hf_list(query):
    items = get_json("https://huggingface.co/api/models?" + parse.urlencode(query))
    if not isinstance(items, list):
        raise ValueError("unexpected Hugging Face response")
    return items


def hf_new(org):
    out = []
    items = hf_list(dict(author=org, sort="createdAt", direction=-1, limit=60, full="true"))
    with _visible_lock:
        VISIBLE["orgs"].append(org)
    for m in items:
        name = m.get("id") or m.get("modelId") or ""
        fresh, when = hf_fresh(m, org) if name.lower().startswith(org.lower() + "/") else (False, None)
        if not fresh:
            continue
        why = R.hf_exclusion(m, S.HF_ORGS)
        if why:
            skipped(why)
            continue
        if not any(R.WEIGHT_FILES.search(f) for f in hf_files(m)):
            skipped("model card without weight files")
            with _visible_lock:            # look again tomorrow: the weights may follow
                VISIBLE["hf"].pop(name, None)
            continue
        out.append(signal(name, "hf-new", "https://huggingface.co/" + parse.quote(name, safe="/"),
                          when, "Hugging Face / " + org, ["huggingface.co"], hf_id=name))
    return out


def hf_weights(org):
    out = []
    for m in hf_list(dict(author=org, sort="lastModified", direction=-1, limit=20, full="true")):
        name = m.get("id") or ""
        if not name.lower().startswith(org.lower() + "/") or R.in_window(m.get("createdAt"), START, END):
            continue
        if not R.in_window(m.get("lastModified"), START, END) or R.hf_exclusion(m, S.HF_ORGS):
            continue
        if not any(R.WEIGHT_FILES.search(f) for f in hf_files(m)):
            continue
        try:
            commits = get_json("https://huggingface.co/api/models/" + parse.quote(name, safe="/") + "/commits/main")
        except (OSError, ValueError):
            continue
        hit = next((c for c in commits if R.in_window(c.get("date"), START, END)
                    and R.WEIGHT_EVENT.search(c.get("title", ""))), None)
        if hit:
            out.append(signal(name, "hf-weights", "https://huggingface.co/" + parse.quote(name, safe="/"),
                              hit["date"], "Hugging Face / " + org, ["huggingface.co"], hf_id=name))
    return out


def hf_trending(_):
    out = []
    for m in hf_list(dict(sort="trendingScore", direction=-1, limit=80, full="true")):
        name = m.get("id") or ""
        fresh, when = hf_fresh(m) if "/" in name else (False, None)
        if not fresh:
            continue
        why = R.hf_exclusion(m, S.HF_ORGS, unlisted_min_likes=40)
        if why:
            skipped(why)
            continue
        if any(R.WEIGHT_FILES.search(f) for f in hf_files(m)):
            out.append(signal(name, "hf-new", "https://huggingface.co/" + parse.quote(name, safe="/"),
                              when, "Hugging Face Trending", ["huggingface.co"], hf_id=name))
    return out


# --------------------------------------------------- discovery: GitHub ----
NEW_REPOS = []


def gh_org(org):
    out = []
    repos = get_json(f"https://api.github.com/users/{org}/repos?sort=pushed&direction=desc&per_page=15&type=owner")
    if not isinstance(repos, list):
        raise ValueError("unexpected GitHub response")
    for r in repos:
        if r.get("fork") or r.get("archived"):
            continue
        if R.in_window(r.get("created_at"), START, END):
            NEW_REPOS.append((r["full_name"], f"{r['name']} {r.get('description') or ''}", r["html_url"]))
        pushed = R.parse_time(r.get("pushed_at"))
        if not isinstance(pushed, d.datetime) or pushed < START:
            continue
        for rel in get_json(f"https://api.github.com/repos/{r['full_name']}/releases?per_page=6"):
            if rel.get("draft") or not R.in_window(rel.get("published_at"), START, END):
                continue
            title = rel.get("name") or rel.get("tag_name") or ""
            if not R.github_release_relevant(r["full_name"], title, rel.get("body"), rel.get("tag_name", "")):
                skipped("code release without a model")
                continue
            label = title if R.FAMILY_RE.search(title) and re.search(r"\d", title) else r["name"]
            out.append(signal(label, "github-release", rel.get("html_url"), rel["published_at"],
                              "GitHub / " + org, ["github.com"],
                              prerelease=bool(rel.get("prerelease"))))
    return out


# ------------------------------------------------ discovery: API layer ----
def catalog(src):
    name, kind, url, domain = src
    data = get_json(url)
    rows = data.get("data") if isinstance(data, dict) else data
    if isinstance(data, dict) and rows is None:
        rows = next((v for v in data.values() if isinstance(v, list)), None)
    if not isinstance(rows, list):
        raise ValueError("unexpected catalog response")
    out, dated = [], 0
    for m in rows:
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id") or m.get("endpoint_id") or "")
        if mid.startswith("openrouter/") or mid.endswith((":free", ":extended", ":beta", ":thinking")):
            continue
        when = next((m[k] for k in ("created", "created_at", "createdAt", "release_date", "date") if m.get(k)), None)
        if when is None and isinstance(m.get("metadata"), dict):
            when = m["metadata"].get("created_at") or m["metadata"].get("date")
        if when is None:
            continue
        dated += 1
        if R.in_window(when, START, END):
            title = m.get("name") or m.get("display_name") or m.get("title") or mid
            if ": " in title:
                title = title.split(": ", 1)[1]   # "Google: Gemini X" -> "Gemini X"
            # A catalog page is not an official source, so no link is kept.
            out.append(signal(title, "api-catalog", None, R.parse_time(when), name, catalog_id=mid))
    if not dated:
        raise ValueError("catalog lists no creation dates")
    return out


def changelog(src):
    return first_working(_changelog, src, 1)


def _changelog(src):
    name, url, domain = src
    text = html_text(get(url, accept="text/html"))
    entries = R.changelog_entries(text)
    if not entries:
        DEBUG[name] = text[:400].replace("\n", " | ")
        raise ValueError("no dated entries (page may need JavaScript)")
    out = []
    for day, text in entries:
        if R.in_window(day, START, END):
            for model in R.changelog_models(text):
                out.append(signal(model, "changelog", url, day, name, [domain]))
    return out


# ----------------------------------- discovery: leaderboards and press ----
BOARD_ROW = re.compile(r"<tr\b.*?</tr>", re.S | re.I)
BOARD_NAME = re.compile(r'<span class="[^"]*\btruncate\b[^"]*"[^>]*>([^<]{2,80})</span>')


def board(src):
    name, url = src
    rows = {}
    for row in BOARD_ROW.findall(get(url, accept="text/html").decode("utf-8", "replace")):
        m = BOARD_NAME.search(row)
        if m and clean(m.group(1)) not in rows:
            cells = [M.plain(c) for c in re.findall(r"<td\b.*?</td>", row, re.S | re.I)]
            elo = next((x.group(1).replace(",", "") for c in cells if (x := re.match(r"(\d,?\d{2,3}) ?±", c))), None)
            rows[clean(m.group(1))] = [len(rows) + 1, elo]
    if len(rows) < 5:
        raise ValueError("no leaderboard rows found")
    with _visible_lock:
        VISIBLE["boards"][name] = sorted(rows)
    known = (SEEN.get("boards") or {}).get(name)
    if not known:
        return []                          # first read of this table: remember it only
    return [signal(model, "leaderboard", url, END - d.timedelta(minutes=1), name, ["artificialanalysis.ai"],
                   board=[name, rank, len(rows), elo])
            for model, (rank, elo) in rows.items() if model not in known]


def press(query):
    url = "https://news.google.com/rss/search?" + parse.urlencode(
        dict(q=query + " when:1d", hl="en-US", gl="US", ceid="US:en"))
    out = []
    for title, link, when in feed_items(get(url, accept="application/rss+xml")):
        title, _, outlet = title.rpartition(" - ")
        if not R.in_window(when, START - d.timedelta(hours=6), END) or R.LISTICLE.search(title):
            continue
        name = R.headline_model(title)
        if name:
            out.append(dict(key=R.family_key(name), name=name, outlet=clean(outlet), url=link, date=str(R.parse_time(when)), title=R.norm(title)[:60],
                            launch=bool(R.LAUNCH_WORDS.search(title)), press=True))
    return out


def press_signals(rows):
    """Headlines -> one signal per model that three or more sites cover, two of them as a launch."""
    enough = lambda g: len(g) >= 3 and sum(bool(r.get("launch")) for r in g.values()) >= 2
    groups, known, titles = {}, set(SEEN.get("press") or []) | feed_keys(), set()
    for r in rows:
        if r.get("title") in titles:       # one press release syndicated to many sites counts once
            continue
        titles.add(r.get("title") or r["outlet"])
        groups.setdefault(r["key"], {})[r["outlet"]] = r
    if "press" not in SEEN:                # first scan: remember today's subjects only
        VISIBLE["press"] = sorted(groups)
        return []
    VISIBLE["press"] = sorted(k for k, g in groups.items() if enough(g))
    return [signal(next(iter(g.values()))["name"], "press", None, min(r["date"] for r in g.values()), "דיווחים בתקשורת",
                   press=[[r["outlet"], r["url"]] for r in list(g.values())[:4]])
            for key, g in groups.items() if enough(g) and key not in known]


# ------------------------------------------------- enrichment sources ----
TEXTS = []          # (layer, source, text, url)
_text_lock = threading.Lock()


def add_text(layer, source, text, url=None):
    with _text_lock:
        TEXTS.append((layer, source, text, url))


def arxiv(_):
    q = " OR ".join("cat:" + c for c in S.ARXIV_CATEGORIES)
    url = "https://export.arxiv.org/api/query?" + parse.urlencode(
        dict(search_query=q, sortBy="submittedDate", sortOrder="descending", max_results=300))
    root = xml(get(url, accept="application/atom+xml"))
    n = 0
    for e in root.iter(ATOM + "entry"):
        if R.in_window(e.findtext(ATOM + "published"), START - d.timedelta(days=1), END):
            link = (e.findtext(ATOM + "id") or "").replace("http://", "https://")
            add_text("paper", "arXiv", clean(e.findtext(ATOM + "title")) + " " + clean(e.findtext(ATOM + "summary"))[:400], link)
            n += 1
    return n


def daily_papers(_):
    n = 0
    for day in sorted({START.astimezone(R.ISRAEL).date(), END.astimezone(R.ISRAEL).date()}):
        for p in get_json(f"https://huggingface.co/api/daily_papers?date={day.isoformat()}"):
            paper = p.get("paper") or {}
            if paper.get("id"):
                add_text("paper", "HF Daily Papers", f"{paper.get('title', '')} {paper.get('summary', '')[:400]}",
                         "https://huggingface.co/papers/" + parse.quote(paper["id"]))
                n += 1
    return n


def news(src):
    name, url = src
    n = 0
    for title, link, when in feed_items(get(url, accept="application/rss+xml, */*")):
        if R.in_window(when, START - d.timedelta(hours=12), END + d.timedelta(hours=2)):
            add_text("news", name, title)
            n += 1
    return n


def bench(src):
    name, url = src
    add_text("bench", name, html_text(get(url, accept="text/html")))
    return 1


def engine(repo):
    n = 0
    for rel in get_json(f"https://api.github.com/repos/{repo}/releases?per_page=10"):
        if R.in_window(rel.get("published_at"), START - d.timedelta(days=2), END + d.timedelta(hours=2)):
            add_text("local", repo.split("/")[-1], f"{rel.get('name', '')} {(rel.get('body') or '')[:6000]}")
            n += 1
    return n


def local_page(src):
    name, url = src
    add_text("local", name, html_text(get(url, accept="text/html")))
    return 1


def quant_uploads(key):
    found = {"gguf": set(), "mlx": set()}
    for m in hf_list(dict(search=key, sort="createdAt", direction=-1, limit=60)):
        mid = m.get("id") or ""
        author = mid.split("/")[0]
        if not R.text_mentions(key, mid.split("/")[-1]):
            continue
        if author == S.MLX_UPLOADER:
            found["mlx"].add(author)
        elif author in S.GGUF_UPLOADERS or ("gguf" in mid.lower() and author.lower() in {o.lower() for o in S.HF_ORGS}):
            found["gguf"].add(author)
    return {k: sorted(v) for k, v in found.items()}


def hf_card(hf_id):
    """Facts from the model card itself: size, context, MoE, license, architecture."""
    info = get_json("https://huggingface.co/api/models/" + parse.quote(hf_id, safe="/") + "?blobs=true")
    facts = {}
    card = info.get("cardData") or {}
    total = (info.get("safetensors") or {}).get("total")
    if total:
        facts["params"] = total
    m = re.search(r"(\d+(?:\.\d+)?)b-a(\d+(?:\.\d+)?)b", hf_id.lower())
    if m:
        facts["active"] = m.group(2) + "B"
    lic = (info.get("cardData") or {}).get("license") or next(
        (t.split(":", 1)[1] for t in info.get("tags") or [] if str(t).startswith("license:")), None)
    if lic == "other" and card.get("license_name"):
        lic = card["license_name"]
    size = sum(s.get("size") or 0 for s in info.get("siblings") or [] if R.WEIGHT_FILES.search(s.get("rfilename", "")))
    if size:
        facts["bytes"] = size
    if info.get("pipeline_tag"):
        facts["task"] = str(info["pipeline_tag"])[:40]
    langs = card.get("language")
    langs = [langs] if isinstance(langs, str) else langs if isinstance(langs, list) else []
    if langs:
        facts["langs"] = [str(x)[:12] for x in langs][:200]
    if info.get("library_name"):
        facts["library"] = str(info["library_name"])[:30]
    if lic:
        facts["license"] = str(lic)[:40]
    facts["gated"] = bool(info.get("gated"))
    try:
        cfg = get_json(f"https://huggingface.co/{parse.quote(hf_id, safe='/')}/resolve/main/config.json", limit=400_000)
    except (OSError, ValueError):
        cfg = {}
    text_cfg = cfg.get("text_config") if isinstance(cfg.get("text_config"), dict) else {}
    for c in (cfg, text_cfg):
        ctx = c.get("max_position_embeddings") or c.get("max_sequence_length") or c.get("seq_length")
        if ctx and "context" not in facts:
            facts["context"] = ctx
        experts = c.get("num_experts") or c.get("n_routed_experts") or c.get("num_local_experts")
        per_tok = c.get("num_experts_per_tok") or c.get("moe_topk") or c.get("num_activated_experts")
        if experts and per_tok and "moe" not in facts:
            facts["moe"] = [per_tok, experts]
    try:
        about = M.parse_card(get(f"https://huggingface.co/{parse.quote(hf_id, safe='/')}/raw/main/README.md", limit=600_000).decode("utf-8", "replace"))
        # A code link counts only when the repository carries the model's own name.
        words = {w for w in re.findall(r"[a-z]{4,}", hf_id.split("/")[-1].lower()) if w not in ("nvidia", "model", "base", "instruct")}
        code = about.get("links", {}).get("code", "").rsplit("/", 1)[-1].lower()
        if code and not any(w in code for w in words):
            del about["links"]["code"]
        facts["about"] = about
    except (OSError, ValueError):
        pass
    arch = (cfg.get("architectures") or [None])[0]
    if arch:
        facts["arch"] = str(arch)[:40]
    return facts


# --------------------------------------------------------------- runner ----
def run_jobs(jobs, layer_of, results, cap=None):
    remaining = max(5.0, DEADLINE - time.monotonic())
    if cap:
        remaining = min(remaining, cap)
    pool = cf.ThreadPoolExecutor(max_workers=16)
    futures = {pool.submit(fn, arg): (label, fn) for fn, arg, label in jobs}
    done, pending = cf.wait(futures, timeout=remaining)
    signals = []
    for f in done:
        label, fn = futures[f]
        try:
            value = f.result()
            found = len([x for x in value if x]) if isinstance(value, list) else value
            if isinstance(value, list):
                signals += [x for x in value if x]
            results.append(dict(name=label, layer=layer_of(fn), ok=True, found=found))
        except Exception as ex:  # one source never stops the scan
            results.append(dict(name=label, layer=layer_of(fn), ok=False, detail=reason(ex)))
    for f in pending:
        label, fn = futures[f]
        results.append(dict(name=label, layer=layer_of(fn), ok=False, detail="timeout"))
    pool.shutdown(wait=False, cancel_futures=True)
    return signals


LAYER = {official: "official", hf_new: "hf", hf_weights: "hf", hf_trending: "hf", gh_org: "github",
         catalog: "api", changelog: "api", board: "bench", press: "news", arxiv: "papers", daily_papers: "papers", news: "news",
         bench: "bench", engine: "local", local_page: "local", quant_uploads: "local", hf_card: "hf"}


def enrich(candidates, sources):
    if not candidates:
        return
    top = candidates[:20]
    jobs = [(bench, b, b[0]) for b in S.BENCHMARKS]
    jobs += [(engine, r, "GitHub / " + r) for r in S.LOCAL_ENGINES]
    jobs += [(local_page, ("Ollama Library", S.OLLAMA_LIBRARY), "Ollama Library"),
             (local_page, ("LM Studio", S.LMSTUDIO_MODELS), "LM Studio")]
    run_jobs(jobs, LAYER.get, sources)
    # Per-model checks: model-card facts and GGUF/MLX uploads.
    per = {}
    pool = cf.ThreadPoolExecutor(max_workers=8)
    for c in top:
        hf_id = c["extra"].get("hf_id")
        if hf_id:
            per[pool.submit(hf_card, hf_id)] = (c, "card")
        elif c.get("url") and "announcement" in c["kinds"]:
            per[pool.submit(lambda u: {"about": M.parse_page(get(u, accept="text/html"))}, c["url"])] = (c, "card")
        if R.text_mentions(c["key"], c["key"]):
            per[pool.submit(quant_uploads, c["key"])] = (c, "quant")
    done, _ = cf.wait(per, timeout=max(5.0, DEADLINE - time.monotonic()))
    for f in done:
        c, what = per[f]
        try:
            c[what] = f.result()
        except Exception:  # card facts are optional
            pass
    pool.shutdown(wait=False, cancel_futures=True)
    for c in candidates:
        key = c["key"]
        hits = {"paper": [], "bench": [], "local": [], "news": []}
        for layer, source, text, url in TEXTS:
            if R.text_mentions(key, text):
                hits[layer].append((source, url))
        paper = next(((s, u) for s, u in hits["paper"] if u and R.host_allowed(u, ["arxiv.org", "huggingface.co"])), None)
        c["paper"] = list(paper) if paper else None
        c["bench"] = sorted({s for s, _ in hits["bench"]})
        c["local"] = sorted({s for s, _ in hits["local"]})
        c["news"] = sorted({s for s, _ in hits["news"]})
        c["new_repo"] = next((u for full, text, u in NEW_REPOS if R.text_mentions(key, text)), None)


def scan():
    sources = []
    jobs = [(official, s, s[0]) for s in S.OFFICIAL]
    jobs += [(hf_new, o, "Hugging Face / " + o) for o in S.HF_ORGS]
    jobs += [(hf_weights, o, "Hugging Face weights / " + o) for o in S.HF_WEIGHT_ORGS]
    jobs += [(hf_trending, None, "Hugging Face Trending")]
    jobs += [(gh_org, o, "GitHub / " + o) for o in S.GITHUB_ORGS]
    jobs += [(catalog, c, c[0]) for c in S.API_CATALOGS]
    jobs += [(changelog, c, c[0]) for c in S.CHANGELOGS]
    jobs += [(arxiv, None, "arXiv"), (daily_papers, None, "Hugging Face Daily Papers")]
    jobs += [(news, n, n[0]) for n in S.NEWS]
    jobs += [(board, b, b[0]) for b in S.BOARDS]
    jobs += [(press, q, f"Google News launches {i}") for i, q in enumerate(S.PRESS_QUERIES, 1)]
    signals = run_jobs(jobs, LAYER.get, sources, cap=BUDGET * 0.65)
    signals = [s for s in signals if not s.get("press")] + press_signals([s for s in signals if s.get("press")])
    candidates = R.merge(signals)
    enrich(candidates, sources)
    for name, why in S.NOT_SCANNED:
        sources.append(dict(name=name, layer="news", ok=False, detail=why))
    sources.sort(key=lambda s: (s["layer"], s["name"]))
    return dict(
        start=START.isoformat(), end=END.isoformat(), candidates=candidates, sources=sources, visible=VISIBLE,
        skipped=dict(sorted(SKIPPED.items())),
        sourcesOK=[s["name"] for s in sources if s["ok"]],
        sourceFailures=[f"{s['name']}: {s.get('detail')}" for s in sources if not s["ok"]],
    )


def main():
    result = scan()
    pathlib.Path("model-watch-results.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    ok = len(result["sourcesOK"])
    print(f"Window {result['start']} to {result['end']}: {ok} sources read, "
          f"{len(result['sourceFailures'])} unavailable, {len(result['candidates'])} model entries.")
    for layer in ("official", "hf", "github", "api", "papers", "bench", "local", "news"):
        rows = [s for s in result["sources"] if s["layer"] == layer]
        bad = [f"{s['name']} ({s.get('detail')})" for s in rows if not s["ok"]]
        print(f"  {layer}: {len(rows) - len(bad)}/{len(rows)} read" + (f"; unavailable: {'; '.join(bad)}" if bad else ""))
    for c in result["candidates"]:
        print(f"  * {c['name']} [{', '.join(c['kinds'])}] from {', '.join(c['sources'])}")
    if result["skipped"]:
        print("  skipped:", ", ".join(f"{k} {v}" for k, v in result["skipped"].items()))
    for k, v in DEBUG.items():   # public page snippets only, to fix source addresses
        print(f"  debug {k}: {v[:400]}")
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
