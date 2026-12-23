"""What a model card or announcement page says about a model, copied without AI.

Everything here is extracted, never written: the publisher's own first paragraph and
highlight bullets (in the original language), their benchmark table, and their links.
"""
import html
from html.parser import HTMLParser
import re

LIST_HEADING = re.compile(r"highlight|key (?:feature|point|capabilit)|what'?s new|capabilit|features|introduction|overview|summary", re.I)
BENCH_HEADING = re.compile(r"benchmark|evaluat|performance|results|accuracy", re.I)
BENCH_CELL = re.compile(r"bench|eval|score|elo|wer|accuracy|aime|gpqa|mmlu|swe|dataset|metric|task", re.I)
NUMBER = re.compile(r"^[*~≈<>±\s]*-?\d[\d.,]*\s*(?:%|±.*|\(.*\))?[*\s]*$")
MAX_ROWS, MAX_COLS = 10, 12


def plain(s):
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", s or "")
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"<(?:sup|sub)>(.*?)</(?:sup|sub)>", r"\1", s)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    s = re.sub(r"[*`]+|(?<!\w)_+|_+(?!\w)", "", s)
    s = re.sub(r"[\u0000-\u001f\u202a-\u202e\u2066-\u2069<>]", " ", s)
    return " ".join(s.split())


def cut(s, n):
    if len(s) <= n:
        return s
    part = s[:n]
    end = max(part.rfind(". "), part.rfind("! "), part.rfind("? "))
    return part[:end + 1] if end > n * 0.5 else part.rsplit(" ", 1)[0].rstrip(",;:") + "…"


class Tables(HTMLParser):
    """HTML tables as grids, with rowspan and colspan filled in."""
    def __init__(self):
        super().__init__()
        self.tables, self.grid, self.cell, self.held, self.pos = [], None, None, {}, 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            self.grid, self.held = [], {}
        elif self.grid is None:
            return
        elif tag == "tr":
            self.close()
            self.grid.append({})
            self.pos = 0
        elif tag in ("td", "th") and self.grid:
            self.close()
            span = lambda k: max(1, min(40, int(a[k]))) if str(a.get(k) or "").isdigit() else 1
            self.cell = [span("rowspan"), span("colspan"), []]

    def close(self):
        if not self.cell:
            return
        rows, cols, words = self.cell
        self.cell, y = None, len(self.grid) - 1
        while (y, self.pos) in self.held:
            self.pos += 1
        for dy in range(rows):
            for dx in range(cols):
                self.held[(y + dy, self.pos + dx)] = plain(" ".join(words))
        self.pos += cols

    def handle_endtag(self, tag):
        if self.grid is None:
            return
        if tag in ("td", "th", "tr"):
            self.close()
        elif tag == "table":
            self.close()
            width = max((x for _, x in self.held), default=-1) + 1
            self.tables.append([[self.held.get((y, x), "") for x in range(width)] for y in range(len(self.grid))])
            self.grid = None

    def handle_data(self, data):
        if self.cell:
            self.cell[2].append(data)


def bench_table(grid, near=""):
    """{cols, rows} when the grid is a readable benchmark table, else None."""
    grid = [r for r in grid if any(r)]
    if len(grid) < 3 or not 2 <= len(grid[0]) <= MAX_COLS:
        return None
    head = 1
    while head < min(3, len(grid) - 1) and sum(bool(NUMBER.match(c)) for c in grid[head]) == 0:
        head += 1
    cols = []
    for x in range(len(grid[0])):
        parts = []
        for y in range(head):
            if grid[y][x] and grid[y][x] not in parts:
                parts.append(grid[y][x])
        cols.append(cut(" ".join(parts), 48))
    rows = grid[head:]
    cells = [c for r in rows for c in r[1:] if c]
    if not cells or sum(bool(NUMBER.match(c)) for c in cells) < 0.5 * len(cells):
        return None
    if not (BENCH_HEADING.search(near) or any(BENCH_CELL.search(c) for c in cols[:2])):
        return None
    return {"cols": cols, "rows": [[cut(c, 60) for c in r] for r in rows[:MAX_ROWS]], "more": max(0, len(rows) - MAX_ROWS)}


def links(raw):
    """The publisher's own links by role; the caller limits the domains."""
    found = {}
    pairs = [(plain(t), u) for t, u in re.findall(r"\[([^\]]{2,140})\]\((https://[^\s)]+)\)", raw)]
    pairs += [("", u) for u in re.findall(r'href="(https://[^"\s]+)"', raw)]
    for text, u in pairs:
        if "img.shields.io" in u:
            continue
        role = ("paper" if re.match(r"https://arxiv\.org/(?:abs|pdf)/", u) else
                "code" if re.match(r"https://github\.com/[\w.-]+/[\w.-]+/?$", u) else
                "demo" if "huggingface.co/spaces/" in u else
                "blog" if re.search(r"/(?:blog|news|our-work|research|labs|index)/[^/]", u) and "huggingface.co/docs" not in u else None)
        if role:
            found.setdefault(role, u.rstrip("/"))
    return found


def parse_card(md):
    md = re.sub(r"\A---\n.*?\n---\n", "", (md or "").replace("\r\n", "\n"), count=1, flags=re.S)
    md = re.sub(r"<!--.*?-->", "", md, flags=re.S)
    no_code = re.sub(r"```.*?(?:```|\Z)", "", md, flags=re.S)
    out = {"links": links(no_code)}
    # Benchmark table: HTML first (it can hold merged headers), then markdown.
    parser = Tables()
    parser.feed(no_code)
    out["table"] = next((t for t in (bench_table(g, "benchmark") for g in parser.tables) if t), None)
    text = re.sub(r"<table.*?</table>", "", no_code, flags=re.S | re.I)
    text = re.sub(r"<(div|details|p|a|picture)\b[^>]*>(?:(?!<\1\b).)*?</\1>", "", text, flags=re.S | re.I)
    heading, table, bullets, intro, groups = "", [], [], None, []

    def flush():
        nonlocal table, bullets
        if table and not out["table"]:
            rows = [[plain(c) for c in re.split(r"(?<!\\)\|", r.strip().strip("|"))] for r in table]
            rows = [r for r in rows if not all(re.fullmatch(r":?-*:?", c) for c in r)]
            if rows and len({len(r) for r in rows}) == 1:
                out["table"] = bench_table(rows, heading)
        if bullets:
            groups.append((heading, bullets))
        table, bullets = [], []

    for block in re.split(r"\n\s*\n", text):
        for line in block.splitlines():
            h = re.match(r"\s{0,3}#{1,6}\s+(.*)", line)
            if h:
                flush()
                heading = plain(h.group(1))
            elif line.strip().startswith("|"):
                table.append(line)
            elif re.match(r"\s{0,3}[-*•+]\s+\S", line):
                bullets.append(plain(re.sub(r"^\s*[-*•+]\s+", "", line)))
        body = block.strip()
        if intro is None and not re.match(r"[#|<>*+\-•\d\[!`]\s?(?!\*)", body):
            p = plain(body)
            if len(p) >= 80 and " " in p and not p.lower().startswith(("note", "warning", "this repository contains the code")):
                intro = p
    flush()
    good = lambda b: 40 <= len(b) and not re.search(r"https?://", b)
    ranked = sorted(groups, key=lambda g: 0 if LIST_HEADING.search(g[0]) else 1)
    pick = next(([b for b in bs if good(b)] for h, bs in ranked
                 if LIST_HEADING.search(h) and sum(map(good, bs)) >= 2), None)
    out["points"] = [cut(b, 300) for b in (pick or [])[:7]]
    out["text"] = cut(intro, 700) if intro else None
    return {k: v for k, v in out.items() if v}


def parse_page(body):
    """An announcement page: only its own summary (description tag)."""
    raw = body.decode("utf-8", "replace")[:600_000]
    for tag in re.findall(r"<meta\b[^>]*>", raw, re.I):
        if re.search(r"""(?:name|property)=["'](?:og:|twitter:)?description["']""", tag, re.I):
            m = re.search(r'content="([^"]*)"', tag) or re.search(r"content='([^']*)'", tag)
            p = plain(m.group(1)) if m else ""
            if len(p) >= 50:
                return {"text": cut(p, 500)}
    return {}
