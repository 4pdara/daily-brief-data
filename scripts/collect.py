#!/usr/bin/env python3
"""Nightly collector for the morning brief.

Reads repositories with the read-only BRIEF_TOKEN and writes one short-lived
JSON handoff for the Telegram sender. It does not write to any repository.
"""
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    LOCAL_TZ = ZoneInfo("Asia/Jerusalem")
except Exception:  # pragma: no cover - tzdata missing
    LOCAL_TZ = timezone.utc

OWNER = os.environ.get("BRIEF_OWNER", "4pdara")
HUB_REPO = os.environ.get("BRIEF_HUB_REPO", "daily-brief-data")
API = "https://api.github.com"
TOKEN = os.environ.get("BRIEF_TOKEN", "").strip()
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
DATA_DIR = os.environ.get("BRIEF_DATA_DIR")

COMMIT_WINDOW = timedelta(hours=96)
ACTIVE_WINDOW = timedelta(days=7)
MSG_LIMIT = 1500
RELEASE_BODY_LIMIT = 3000
TODO_LIMIT = 30
MAX_COMMITS_PER_REPO = 300
MAX_FILES_PER_COMMIT = 200
MAX_TODO_PATHS = 200
TODO_WORDS = ("TODO", "FIXME", "HACK", "XXX")

STATE = {"token_expiration_raw": None, "api_calls": 0}


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def scrub(text):
    """Remove the token (raw or base64-wrapped) from any text we might log or save."""
    if not text:
        return text
    if TOKEN:
        text = text.replace(TOKEN, "***")
        text = text.replace(_basic_auth(), "***")
    return re.sub(r"github_pat_[A-Za-z0-9_]+|gh[pousr]_[A-Za-z0-9]+", "***", text)


def _basic_auth():
    return base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()


# ---------------------------------------------------------------- GitHub API

def api(path, params=None):
    url = path if path.startswith("http") else API + path
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, method="GET", headers={
        "Authorization": f"Bearer {TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": f"{OWNER}-daily-brief-collector",
    })
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                STATE["api_calls"] += 1
                exp = resp.headers.get("github-authentication-token-expiration")
                if exp:
                    STATE["token_expiration_raw"] = exp
                body = resp.read()
                return (json.loads(body) if body else None), resp.headers
        except urllib.error.HTTPError as e:
            STATE["api_calls"] += 1
            if e.code >= 500 and attempt < 2:
                time.sleep(3 * (attempt + 1))
                continue
            detail = e.read().decode("utf-8", "replace")[:300]
            raise ApiError(e.code, scrub(f"HTTP {e.code} on {path}: {detail}"))
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt < 2:
                time.sleep(3 * (attempt + 1))
                continue
            raise ApiError(0, scrub(f"Network error on {path}: {e}"))


def _next_link(link_header):
    if not link_header:
        return None
    for part in link_header.split(","):
        m = re.match(r'\s*<([^>]+)>;\s*rel="next"', part)
        if m:
            return m.group(1)
    return None


def api_list(path, params=None, max_pages=5, key=None):
    items, url, p = [], path, params
    for _ in range(max_pages):
        data, headers = api(url, p)
        page = (data or {}).get(key, []) if key else (data or [])
        items.extend(page)
        url, p = _next_link(headers.get("Link")), None
        if not url:
            break
    return items


def parse_expiration(raw):
    if not raw:
        return None
    raw = raw.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S %Z", "%Y-%m-%d %H:%M:%S %z", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            dt = datetime.strptime(raw, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        except ValueError:
            continue
    return raw


def iso_to_dt(value):
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def utc_iso(dt):
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------------- git

def git(args, cwd, timeout=300, check=True, ok_codes=(0,)):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_ASKPASS="true")
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, timeout=timeout, env=env)
    out = r.stdout.decode("utf-8", "replace")
    if check and r.returncode not in ok_codes:
        err = r.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(scrub(f"git {args[0]} failed ({r.returncode}): {err[:400]}"))
    return out


def clone_blobless(name, parent):
    dest = os.path.join(parent, name)
    git([
        "clone", "--filter=blob:none", "--no-checkout", "--quiet",
        "--config", f"http.extraHeader=Authorization: Basic {_basic_auth()}",
        f"https://github.com/{OWNER}/{name}.git", dest,
    ], cwd=parent, timeout=900)
    return dest


def _short_ref(ref):
    for prefix in ("refs/remotes/origin/", "refs/heads/", "refs/tags/", "origin/"):
        if ref.startswith(prefix):
            return ref[len(prefix):]
    return ref


def collect_commits(repo_dir, since):
    out = git(["log", "--all", "--source", f"--since={utc_iso(since)}",
               "--format=%H%x1f%S%x1f%aI%x1f%an%x1f%P"], cwd=repo_dir)
    commits, seen = [], set()
    for line in out.splitlines():
        parts = line.split("\x1f")
        if len(parts) < 5 or parts[0] in seen:
            continue
        sha, ref, author_date, author, parents = parts[:5]
        seen.add(sha)
        if len(commits) >= MAX_COMMITS_PER_REPO:
            break
        message = git(["show", "-s", "--format=%B", sha], cwd=repo_dir).strip()
        files = []
        for fl in git(["diff-tree", "--no-commit-id", "-r", "--name-status", "-M", "--root", sha],
                      cwd=repo_dir).splitlines():
            cols = fl.split("\t")
            if len(cols) < 2:
                continue
            status = cols[0]
            entry = {"status": status[0], "path": cols[-1]}
            if status[0] in ("R", "C") and len(cols) >= 3:
                entry["from"] = cols[1]
            files.append(entry)
        commits.append({
            "sha": sha,
            "short_sha": sha[:7],
            "branch": _short_ref(ref),
            "author": author,
            "author_date": author_date,
            "is_merge": len(parents.split()) > 1,
            "message": message[:MSG_LIMIT] + ("…" if len(message) > MSG_LIMIT else ""),
            "files_total": len(files),
            "files": files[:MAX_FILES_PER_COMMIT],
        })
    commits.sort(key=lambda c: c["author_date"], reverse=True)
    return commits


def collect_branches(repo_dir, default_branch, since):
    out = git(["for-each-ref", "refs/remotes/origin",
               "--format=%(refname:strip=3)%1f%(committerdate:iso-strict)%1f%(objectname:short)"],
              cwd=repo_dir)
    has_default = bool(git(["rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{default_branch}"],
                           cwd=repo_dir, check=False).strip())
    branches = []
    for line in out.splitlines():
        parts = line.split("\x1f")
        if len(parts) < 3 or parts[0] == "HEAD":
            continue
        name, last_date, short_sha = parts
        dt = iso_to_dt(last_date)
        if not dt or dt < since:
            continue
        b = {"name": name, "last_commit_date": last_date, "last_commit": short_sha,
             "is_default": name == default_branch, "ahead_of_default": None, "ahead_by": None,
             "behind_by": None}
        if has_default and name != default_branch:
            counts = git(["rev-list", "--left-right", "--count",
                          f"refs/remotes/origin/{default_branch}...refs/remotes/origin/{name}"],
                         cwd=repo_dir).split()
            if len(counts) == 2:
                b["behind_by"], b["ahead_by"] = int(counts[0]), int(counts[1])
                b["ahead_of_default"] = b["ahead_by"] > 0
        branches.append(b)
    branches.sort(key=lambda b: b["last_commit_date"], reverse=True)
    return branches


def collect_todos(repo_dir, default_branch, commits):
    paths = []
    for c in commits:
        for f in c["files"]:
            if f["status"] != "D" and f["path"] not in paths:
                paths.append(f["path"])
    if not paths:
        return [], False
    ref = f"refs/remotes/origin/{default_branch}"
    if not git(["rev-parse", "--verify", "--quiet", ref], cwd=repo_dir, check=False).strip():
        return [], False
    args = ["grep", "-n", "-I", "-w", "-z"]
    for w in TODO_WORDS:
        args += ["-e", w]
    args += [ref, "--"] + [f":(literal){p}" for p in paths[:MAX_TODO_PATHS]]
    out = git(args, cwd=repo_dir, timeout=600, ok_codes=(0, 1))
    todos, truncated = [], False
    prefix = ref + ":"
    for line in out.split("\n"):
        if not line:
            continue
        parts = line.split("\x00", 2)
        if len(parts) < 3:
            continue
        path = parts[0][len(prefix):] if parts[0].startswith(prefix) else parts[0]
        try:
            lineno = int(parts[1])
        except ValueError:
            continue
        if len(todos) >= TODO_LIMIT:
            truncated = True
            break
        todos.append({"file": path, "line": lineno, "text": parts[2].strip()[:300]})
    return todos, truncated


# --------------------------------------------------------------- per repo

PLAN_FILES = (
    ("next-actions.md", "next-steps.md", "todo.md", "tasks.md"),
    ("status.md", "current-status.md", "codex-handoff.md", "handoff.md"),
    ("work-plan.md", "plan.md", "roadmap.md"),
    ("testing.md", "readme.md"),
)
PLAN_HEADINGS = re.compile(
    r"(?:^|[—–]\s+)(?:recommended\s+)?(?:"
    r"next(?:\s+(?:actions?|steps?|work)\b|\s*[:—–-]|\s*$)|what(?:'s| is) next\b|"
    r"continue to\b|(?:remaining work|open tasks|todo|מה הבא|הבא|השל(?:ב|בים) הבא(?:ים)?|"
    r"פעולות הבאות|צעדים הבאים|משימות פתוחות|סדר עבודה|בידי בעל המוצר|המשך העבודה)\b)",

    re.IGNORECASE,
)
HISTORICAL_HEADING = re.compile(
    r"\b(?:history|historical|archive[ds]?|superseded|retrospective|previous (?:releases?|plans?))\b|"
    r"(?:היסטורי(?:ה|ת)?|ארכיון|הוחלף|לא עדכני|סיכום עבר)",
    re.IGNORECASE,
)
DATE_IN_PLAN = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{4})\b")
DONE_NOTE = re.compile(
    r"\b(?:done|superseded|completed)\b|^\([^)]*(?:אושר|בוצע|הושלם)[^)]*\)|^[✅✔]",
    re.IGNORECASE,
)
ACTION_TEXT = re.compile(
    r"^(?:next(?: action| step| work)?\b|integrate\b|continue\b|"
    r"לבדוק|להריץ|להשוות|להוסיף|להשלים|לתקן|לעדכן|לבנות|לאמן|למזג|למדוד|"
    r"להגיה|לאשר|לקבל|לנסות|לפרוס|לחבר|לבחור|להחליף|להמשיך)",
    re.IGNORECASE,
)


def latest_project_commit(repo_dir):
    line = git(["log", "--all", "--date-order", "-1", "--format=%H%x1f%cI%x1f%s"],
               cwd=repo_dir).rstrip("\n")
    if not line:
        return None
    sha, committed_at, title = line.split("\x1f", 2)
    return {"sha": sha, "committed_at": committed_at, "message": title}


def plan_date(text):
    for match in DATE_IN_PLAN.finditer(text):
        value = match[0]
        try:
            if "-" in value:
                return date.fromisoformat(value)
            day, month, year = map(int, re.split(r"[./]", value))
            return date(year, month, day)
        except ValueError:
            continue
    return None


def plan_entries(markdown, today):
    entries = []
    headings = []
    in_fence = False
    document_date = None
    for line_number, line in enumerate(markdown.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith(("~~~", "\x60\x60\x60")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if line_number <= 16 and re.match(
            r"^(?:last updated|עדכון אחרון|עודכן לאחרונה)\b",
            stripped.lstrip(">#* "), re.I,
        ):
            document_date = document_date or plan_date(stripped)
            continue
        if stripped.startswith(">"):
            continue

        heading = re.match(r"^(#{1,6})\s+(.+)$", stripped)
        if heading:
            level = len(heading[1])
            while headings and headings[-1][0] >= level:
                headings.pop()
            parent = headings[-1] if headings else (0, None, False, False)
            _, inherited_date, inherited_active, inherited_history = parent
            title = heading[2].lstrip("▶ ")
            headings.append((
                level,
                plan_date(title) or inherited_date,
                inherited_active or bool(PLAN_HEADINGS.search(title)),
                inherited_history or bool(HISTORICAL_HEADING.search(title)),
            ))
            continue

        if not headings:
            continue
        _, section_date, is_next, is_history = headings[-1]
        if not is_next or is_history or (section_date and section_date > today):
            continue
        item = re.match(r"^(?:[-*+]\s+|\d+[.)]\s+)(.+)$", stripped)
        body = (item[1] if item else stripped).replace("**", "").replace("__", "")
        if re.match(r"^\[[xX]\]", body) or DONE_NOTE.search(body):
            continue
        body = re.sub(r"^\[ \]\s*", "", body)
        explicit = re.search(r"\bNEXT ACTION\b", body, re.IGNORECASE)
        if not (item or explicit or ACTION_TEXT.match(body)):
            continue
        body = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", body).replace("\x60", "")
        body = scrub(" ".join(body.split()))
        if len(body) >= 12:
            entries.append((section_date, 0 if explicit else 1, line_number, body[:420]))

    newest = max((section_date for section_date, *_ in entries if section_date), default=None)
    return [
        (line_number, body, section_date or document_date)
        for section_date, _, line_number, body in sorted(entries, key=lambda item: item[1:3])
        if newest is None or section_date == newest
    ]


def collect_project_plan(repo_dir, now):
    today = now.astimezone(LOCAL_TZ).date()
    cutoff = today - ACTIVE_WINDOW
    revision = git(["rev-parse", "--verify", "HEAD"], cwd=repo_dir, check=False).strip()
    if not revision:
        return []
    paths = git(["ls-tree", "-r", "--name-only", revision], cwd=repo_dir).splitlines()
    ranks = {name: rank for rank, group in enumerate(PLAN_FILES) for name in group}
    candidates = []
    for path in paths:
        normalized = path.lower()
        if "/" in normalized and not normalized.startswith("docs/"):
            continue
        name = normalized.rsplit("/", 1)[-1].replace("_", "-")
        if name in ranks:
            candidates.append((ranks[name], normalized.count("/"), path))
    for _, _, path in sorted(candidates)[:8]:
        if path.lower().endswith("readme.md") and "/" in path:
            continue
        markdown = git(["show", f"{revision}:{path}"], cwd=repo_dir, timeout=30)
        entries = plan_entries(markdown, today)
        if not entries:
            continue
        file_date = None
        if any(source_date is None for _, _, source_date in entries):
            git_date = git(["log", "-1", "--format=%cI", revision, "--", path], cwd=repo_dir).strip()
            file_timestamp = iso_to_dt(git_date)
            if file_timestamp:
                file_date = file_timestamp.astimezone(LOCAL_TZ).date()
        notes = []
        for line_number, body, section_date in entries:
            source_date = section_date or file_date
            if source_date and cutoff <= source_date <= today:
                notes.append({
                    "text": body, "path": path, "line": line_number, "revision": revision,
                    "source_date": source_date.isoformat(),
                })
            if len(notes) == 3:
                break
        if notes:
            return notes
    return []



def collect_repo(repo, now, workdir, commits_since):
    name, default = repo["name"], repo["default_branch"]
    data = {"name": name, "private": repo["private"], "default_branch": default,
            "pushed_at": repo["pushed_at"], "html_url": repo["html_url"]}
    errors = []

    def section(key, fn, empty):
        try:
            data[key] = fn()
        except Exception as e:  # never let one section stop the repo
            data[key] = empty
            errors.append(f"{key}: {scrub(str(e))[:400]}")

    # git: commits, branches, TODOs (one blobless clone)
    repo_dir = None
    try:
        repo_dir = clone_blobless(name, workdir)
    except Exception as e:
        errors.append(f"clone: {scrub(str(e))[:400]}")
    if repo_dir:
        section("latest_commit", lambda: latest_project_commit(repo_dir), None)
        section("work_plan", lambda: collect_project_plan(repo_dir, now), [])
        section("commits", lambda: collect_commits(repo_dir, commits_since), [])
        section("branches", lambda: collect_branches(repo_dir, default, now - ACTIVE_WINDOW), [])
        try:
            todos, truncated = collect_todos(repo_dir, default, data.get("commits", []))
            data["todos"], data["todos_truncated"] = todos, truncated
        except Exception as e:
            data["todos"], data["todos_truncated"] = [], False
            errors.append(f"todos: {scrub(str(e))[:400]}")
        shutil.rmtree(repo_dir, ignore_errors=True)
    else:
        data.update(commits=[], latest_commit=None, work_plan=[], branches=[], todos=[], todos_truncated=False)

    base = f"/repos/{OWNER}/{name}"
    if repo.get("open_issues_count", 0) > 0:
        def issues():
            items = api_list(f"{base}/issues", {"state": "open", "per_page": 100}, max_pages=3)
            return [{
                "number": i["number"], "title": i["title"],
                "author": (i.get("user") or {}).get("login"),
                "created_at": i["created_at"], "updated_at": i["updated_at"],
                "labels": [l["name"] for l in i.get("labels", [])],
                "url": i["html_url"],
            } for i in items if "pull_request" not in i]

        def pulls():
            items = api_list(f"{base}/pulls", {"state": "open", "per_page": 100}, max_pages=3)
            return [{
                "number": p["number"], "title": p["title"],
                "author": (p.get("user") or {}).get("login"),
                "created_at": p["created_at"], "updated_at": p["updated_at"],
                "labels": [l["name"] for l in p.get("labels", [])],
                "draft": p.get("draft", False),
                "head": (p.get("head") or {}).get("ref"), "base": (p.get("base") or {}).get("ref"),
                "url": p["html_url"],
            } for p in items]
        section("open_issues", issues, [])
        section("open_pull_requests", pulls, [])
    else:
        data["open_issues"], data["open_pull_requests"] = [], []

    def runs():
        d, _ = api(f"{base}/actions/runs", {"per_page": 10})
        return [{
            "workflow": r.get("name"), "title": r.get("display_title"),
            "branch": r.get("head_branch"), "event": r.get("event"),
            "status": r.get("status"), "conclusion": r.get("conclusion"),
            "created_at": r.get("created_at"), "url": r.get("html_url"),
        } for r in (d or {}).get("workflow_runs", [])[:10]]
    section("actions_runs", runs, [])

    def releases():
        d, _ = api(f"{base}/releases", {"per_page": 3})
        out = []
        for r in (d or [])[:3]:
            body = r.get("body") or ""
            out.append({
                "tag": r.get("tag_name"), "name": r.get("name"),
                "published_at": r.get("published_at"), "created_at": r.get("created_at"),
                "prerelease": r.get("prerelease"), "draft": r.get("draft"),
                "url": r.get("html_url"),
                "body": body[:RELEASE_BODY_LIMIT] + ("…" if len(body) > RELEASE_BODY_LIMIT else ""),
            })
        return out
    section("releases", releases, [])

    return data, errors


# ------------------------------------------------------------------ output

def to_local(value):
    dt = iso_to_dt(value) if isinstance(value, str) else value
    return dt.astimezone(LOCAL_TZ).strftime("%d/%m %H:%M") if dt else "—"


def md_escape(text):
    return (text or "").replace("|", "\\|").replace("\n", " ").strip()


def render_markdown(doc):
    L = []
    L.append(f"# Daily brief data — {OWNER}")
    L.append("")
    L.append(f"- Generated: {doc['generated_at']} (Israel {to_local(doc['generated_at'])})")
    L.append(f"- Token expires: {doc['token_expires_at'] or 'no expiration header (token may not expire)'}")
    s = doc["stats"]
    L.append(f"- Repos: {s['repos_total']} total, {s['repos_active']} active "
             f"(pushed in last 7 days, not archived) · {s['api_calls']} API calls · {s['duration_s']}s")
    L.append(f"- Commit window: since {doc['windows']['commits_since']}")
    if doc["errors"]:
        L.append("")
        L.append("## Errors")
        for e in doc["errors"]:
            L.append(f"- **{e['repo']}**: " + "; ".join(e["messages"]))
    for r in doc["active_repos"]:
        L.append("")
        vis = "private" if r["private"] else "public"
        L.append(f"## {r['name']} ({vis}, default `{r['default_branch']}`, pushed {to_local(r['pushed_at'])})")
        c = r.get("commits", [])
        L.append("")
        L.append(f"### Commits, last 96h ({len(c)})")
        for cm in c[:40]:
            first = md_escape(cm["message"].splitlines()[0] if cm["message"] else "")
            L.append(f"- `{cm['short_sha']}` [{cm['branch']}] {to_local(cm['author_date'])} — {first} "
                     f"({cm['files_total']} files)")
        if len(c) > 40:
            L.append(f"- … and {len(c) - 40} more (see latest.json)")
        br = [b for b in r.get("branches", []) if not b["is_default"]]
        if br:
            L.append("")
            L.append("### Branches active in last 7 days")
            for b in br:
                rel = "" if b["ahead_by"] is None else f" — ahead {b['ahead_by']}, behind {b['behind_by']}"
                L.append(f"- `{b['name']}` last {to_local(b['last_commit_date'])}{rel}")
        if r.get("open_issues") or r.get("open_pull_requests"):
            L.append("")
            L.append("### Open issues / PRs")
            for p in r.get("open_pull_requests", []):
                L.append(f"- PR #{p['number']}{' (draft)' if p['draft'] else ''}: {md_escape(p['title'])}")
            for i in r.get("open_issues", []):
                labels = f" [{', '.join(i['labels'])}]" if i["labels"] else ""
                L.append(f"- Issue #{i['number']}: {md_escape(i['title'])}{labels}")
        if r.get("actions_runs"):
            L.append("")
            L.append("### Last Actions runs")
            for run in r["actions_runs"]:
                state = run["conclusion"] or run["status"]
                flag = " ❌" if state in ("failure", "timed_out", "startup_failure") else ""
                L.append(f"- {to_local(run['created_at'])} {md_escape(run['workflow'])} on "
                         f"`{run['branch']}` ({run['event']}): **{state}**{flag}")
        if r.get("releases"):
            L.append("")
            L.append("### Latest releases")
            for rel in r["releases"]:
                tags = " (pre-release)" if rel["prerelease"] else ""
                tags += " (draft)" if rel["draft"] else ""
                L.append(f"- {rel['tag']} — {md_escape(rel['name'])}{tags}, "
                         f"{to_local(rel['published_at'] or rel['created_at'])}")
        if r.get("todos"):
            L.append("")
            more = " (truncated at 30)" if r.get("todos_truncated") else ""
            L.append(f"### TODO / FIXME in changed files{more}")
            for t in r["todos"]:
                L.append(f"- `{t['file']}:{t['line']}` {md_escape(t['text'])[:160]}")
    L.append("")
    L.append("## All repos")
    L.append("")
    L.append("| Repo | Visibility | Archived | Fork | Default | Pushed | Active |")
    L.append("|---|---|---|---|---|---|---|")
    for r in doc["repos"]:
        L.append(f"| {r['name']} | {'private' if r['private'] else 'public'} | "
                 f"{'yes' if r['archived'] else ''} | {'yes' if r['fork'] else ''} | "
                 f"{r['default_branch']} | {to_local(r['pushed_at'])} | "
                 f"{'hub' if r['is_hub'] else ('yes' if r['active'] else '')} |")
    L.append("")
    return "\n".join(L)


def write_outputs(doc, now):
    if not DATA_DIR:
        raise RuntimeError("BRIEF_DATA_DIR must point to a temporary handoff directory")
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, "latest.json")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")


# -------------------------------------------------------------------- main

def main():
    if not DATA_DIR:
        print("ERROR: BRIEF_DATA_DIR is not configured.", file=sys.stderr)
        return 1
    if not TOKEN:
        print("ERROR: BRIEF_TOKEN is empty. Save the fine-grained token as the repository "
              "secret BRIEF_TOKEN (Settings > Secrets and variables > Actions).", file=sys.stderr)
        return 1
    started = time.time()
    now = datetime.now(timezone.utc)
    commits_since = now - COMMIT_WINDOW
    if cutoff := os.environ.get("BRIEF_CUTOFF"):
        try:
            commits_since = datetime.fromisoformat(cutoff)
            if commits_since.tzinfo is None or not timedelta(0) <= now-commits_since <= timedelta(days=31):
                raise ValueError("cutoff out of range")
        except ValueError:
            print("ERROR: invalid BRIEF_CUTOFF.", file=sys.stderr)
            return 1
    active_since = min(now - ACTIVE_WINDOW, commits_since)

    try:
        user, _ = api("/user")
    except ApiError as e:
        print(f"ERROR: BRIEF_TOKEN was rejected by GitHub ({e}). Check that it was copied "
              "fully and has not expired.", file=sys.stderr)
        return 1
    if (user or {}).get("login", "").lower() != OWNER.lower():
        print(f"WARNING: token belongs to {user.get('login')!r}, expected {OWNER!r}", file=sys.stderr)

    try:
        raw_repos = api_list("/user/repos", {"affiliation": "owner", "visibility": "all",
                                             "per_page": 100, "sort": "pushed"}, max_pages=10)
    except ApiError as e:
        print(f"ERROR: could not list repositories: {e}", file=sys.stderr)
        return 1

    repos = []
    for r in raw_repos:
        if (r.get("owner") or {}).get("login", "").lower() != OWNER.lower():
            continue
        pushed = iso_to_dt(r.get("pushed_at"))
        is_hub = r["name"] == HUB_REPO
        active = bool(pushed and pushed >= active_since and not r.get("archived") and not is_hub)
        repos.append({
            "name": r["name"], "private": r["private"],
            "visibility": r.get("visibility", "private" if r["private"] else "public"),
            "archived": r.get("archived", False), "fork": r.get("fork", False),
            "default_branch": r.get("default_branch"), "pushed_at": r.get("pushed_at"),
            "active": active, "is_hub": is_hub,
            "open_issues_count": r.get("open_issues_count", 0),
            "description": r.get("description"), "html_url": r.get("html_url"),
        })
    repos.sort(key=lambda r: r["pushed_at"] or "", reverse=True)
    print(f"Found {len(repos)} repos ({sum(r['private'] for r in repos)} private), "
          f"{sum(r['active'] for r in repos)} active")

    active_data, errors = [], []
    workdir = tempfile.mkdtemp(prefix="brief-")
    try:
        active = [r for r in repos if r["active"]]
        for index, repo in enumerate(active, 1):
            t0 = time.time()
            try:
                data, errs = collect_repo(repo, now, workdir, commits_since)
                active_data.append(data)
                if errs:
                    errors.append({"repo": repo["name"], "messages": errs})
            except Exception as e:  # one repo must never stop the run
                errors.append({"repo": repo["name"], "messages": [scrub(str(e))[:400]]})
            # This repository's run logs are public: never print a repository name.
            print(f"  repo {index}/{len(active)}: {time.time() - t0:.1f}s")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    doc = {
        "schema_version": 1,
        "generated_at": utc_iso(now),
        "owner": OWNER,
        "token_expires_at": parse_expiration(STATE["token_expiration_raw"]),
        "token_expiration_raw": STATE["token_expiration_raw"],
        "windows": {"commits_since": utc_iso(commits_since),
                    "active_since": utc_iso(active_since)},
        "stats": {"repos_total": len(repos), "repos_private": sum(r["private"] for r in repos),
                  "repos_active": len(active_data), "api_calls": STATE["api_calls"],
                  "duration_s": round(time.time() - started, 1)},
        "errors": errors,
        "repos": repos,
        "active_repos": active_data,
    }
    write_outputs(doc, now)
    print(f"Done: {len(active_data)} active repos, {len(errors)} with errors, "
          f"{STATE['api_calls']} API calls, token expires {doc['token_expires_at']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
