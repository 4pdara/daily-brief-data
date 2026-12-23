"""Keep a public rolling feed of the models the daily scan found, for the Tech-web model journal.

Usage: python3 model_site_feed.py RESULT_JSON FEED_JSON [SEEN_JSON]

RESULT_JSON is model-watch-results.json from model_watch.py. FEED_JSON is updated in place
(created if missing). Only entries the Telegram digest would show are kept, links are limited
to official https sources (or, for press reports, to the articles), and nothing in the feed is private: it lists public model releases.
"""
import datetime as dt
import json
from pathlib import Path
import re
import sys

from model_rules import host_allowed
from model_sources import LINK_DOMAINS

KINDS = {"announcement", "hf-new", "hf-weights", "github-release", "api-catalog", "changelog", "leaderboard", "press"}
EXCLUDE = re.compile(r'ניצול חולש|פירוט מתקפה|חולשת יום אפס|הכנת נשק|ייצור נשק', re.I)
LINK_ROLES = {"blog", "paper", "code", "demo"}
KEEP_DAYS = 120
SEEN_DAYS = 45
MAX_ENTRIES = 400


def clean(s, n=160):
    s = re.sub(r'[\u0000-\u001f\u202a-\u202e\u2066-\u2069<>]', '', str(s or ''))
    return ' '.join(s.split())[:n]


def url(u, domains=None):
    u = str(u or '').strip()
    return u if u.startswith('https://') and host_allowed(u, domains if domains is not None else LINK_DOMAINS) else None


def strings(items, n=6, size=60):
    return [clean(x, size) for x in (items or [])[:n] if clean(x, size)]


def about(raw):
    """The publisher's own words, benchmark table and links, as extracted from the card."""
    if not isinstance(raw, dict):
        return None
    out = {}
    if clean(raw.get('text'), 700):
        out['text'] = clean(raw['text'], 700)
    points = strings(raw.get('points'), 7, 300)
    if points:
        out['points'] = points
    t = raw.get('table')
    if isinstance(t, dict) and t.get('cols') and t.get('rows'):
        out['table'] = {'cols': [clean(x, 48) for x in t['cols'][:12]],
                        'rows': [[clean(x, 60) for x in r[:12]] for r in t['rows'][:10]],
                        'more': int(t.get('more') or 0)}
    links = {k: url(v) for k, v in (raw.get('links') or {}).items() if k in LINK_ROLES and url(v)}
    if links:
        out['links'] = links
    return out or None


def entry(c, seen_at):
    name = clean(c.get('name'), 110)
    kinds = sorted(set(c.get('kinds') or []) & KINDS)
    if not name or not kinds or EXCLUDE.search(name):
        return None
    card = c.get('card') if isinstance(c.get('card'), dict) else {}
    facts = {}
    if isinstance(card.get('params'), (int, float)) and card['params'] > 0:
        facts['params'] = card['params']
    if isinstance(card.get('context'), int) and card['context'] >= 1024:
        facts['context'] = card['context']
    if isinstance(card.get('moe'), list) and len(card['moe']) == 2 and all(isinstance(x, int) for x in card['moe']):
        facts['moe'] = card['moe']
    if isinstance(card.get('bytes'), int) and card['bytes'] > 0:
        facts['bytes'] = card['bytes']
    if isinstance(card.get('langs'), list) and card['langs']:
        facts['langs'] = strings(card['langs'], 200, 12)
    for k in ('active', 'license', 'arch', 'task', 'library'):
        if card.get(k):
            facts[k] = clean(card[k], 40)
    if card.get('gated'):
        facts['gated'] = True
    paper = c.get('paper')
    paper_link = url(paper[1], {'arxiv.org', 'huggingface.co'}) if isinstance(paper, list) and len(paper) == 2 else None
    quant = c.get('quant') if isinstance(c.get('quant'), dict) else {}
    date = c.get('date')
    try:
        date = dt.datetime.fromisoformat(str(date).replace('Z', '+00:00')).astimezone(dt.timezone.utc).isoformat()
    except ValueError:
        date = None
    return {
        'key': clean(c.get('key') or name, 120).lower(),
        'name': name,
        'status': clean(c.get('status'), 60),
        'date': date or seen_at,
        'seen': seen_at,
        'kinds': kinds,
        'sources': strings(c.get('sources'), 8, 80),
        'variants': c.get('variants') if isinstance(c.get('variants'), int) and c['variants'] > 1 else None,
        'url': url(c.get('url')),
        'paper': [clean(paper[0], 80), paper_link] if paper_link else None,
        'card': facts or None,
        'about': about(card.get('about')),
        'board': [clean(b[0], 60), b[1], b[2], clean(b[3], 8) or None] if isinstance(b := (c.get('extra') or {}).get('board'), list) and len(b) == 4 else None,
        'press': [[clean(o, 40), u] for o, u in ((c.get('extra') or {}).get('press') or [])[:4]
                  if url(u, {'news.google.com'})] or None,
        'gguf': strings(quant.get('gguf'), 4, 40),
        'mlx': bool(quant.get('mlx')),
        'local': strings(c.get('local'), 4),
        'bench': strings(c.get('bench'), 4),
        'news': strings(c.get('news'), 4),
    }


def merge(old, new):
    """Same model seen again: keep the first date, add what is new."""
    out = dict(old)
    out['seen'] = new['seen']
    for k in ('url', 'paper', 'card', 'variants', 'status', 'about', 'board', 'press'):
        if new.get(k) and not out.get(k):
            out[k] = new[k]
    for k in ('kinds', 'sources', 'gguf', 'local', 'bench', 'news'):
        out[k] = sorted(set(out.get(k) or []) | set(new.get(k) or []))[:8]
    out['mlx'] = bool(out.get('mlx') or new.get('mlx'))
    return out


def update(result, feed, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    seen_at = str(result.get('end') or now.isoformat())
    models = {m['key']: m for m in feed.get('models', []) if isinstance(m, dict) and m.get('key')}
    for c in result.get('candidates') or []:
        e = entry(c, seen_at)
        if not e:
            continue
        models[e['key']] = merge(models[e['key']], e) if e['key'] in models else e
    cutoff = (now - dt.timedelta(days=KEEP_DAYS)).isoformat()
    kept = sorted((m for m in models.values() if str(m.get('date') or '') >= cutoff),
                  key=lambda m: (m.get('date') or '', m['name']), reverse=True)[:MAX_ENTRIES]
    sources = result.get('sources') or []
    return {
        'updated': now.isoformat(timespec='seconds'),
        'window': {'start': result.get('start'), 'end': result.get('end')},
        'sourcesRead': len(result.get('sourcesOK') or []),
        'sourcesTotal': len(sources) or len(result.get('sourcesOK') or []) + len(result.get('sourceFailures') or []),
        'models': kept,
    }


def update_seen(seen, visible, now=None):
    """Remember every model page, table name and press subject this scan saw."""
    cutoff = ((now or dt.datetime.now(dt.timezone.utc)) - dt.timedelta(days=SEEN_DAYS)).isoformat()
    hf = {**(seen.get('hf') or {}), **(visible.get('hf') or {})}
    orgs = sorted(set(seen.get('orgs') or []) | set(visible.get('orgs') or []))
    boards = dict(seen.get('boards') or {})
    for name, rows in (visible.get('boards') or {}).items():
        boards[name] = sorted(set(boards.get(name) or []) | set(rows))
    press = list(dict.fromkeys((visible.get('press') or []) + (seen.get('press') or [])))[:400]
    return {'hf': {k: v for k, v in sorted(hf.items()) if str(v) >= cutoff}, 'orgs': orgs, 'boards': boards, 'press': press}


def main():
    if len(sys.argv) not in (3, 4):
        print(__doc__)
        return 2
    result = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    target = Path(sys.argv[2])
    feed = json.loads(target.read_text(encoding='utf-8')) if target.exists() else {}
    out = update(result, feed)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(out, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    if len(sys.argv) == 4 and result.get('visible'):
        path = Path(sys.argv[3])
        seen = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        path.write_text(json.dumps(update_seen(seen, result['visible']), ensure_ascii=False, indent=0) + '\n', encoding='utf-8')
    print(f"Site feed: {len(out['models'])} models kept, window {out['window']['start']} – {out['window']['end']}.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
