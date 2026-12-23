"""Pure filtering rules for the model watch (no network). Tested offline.

Rules (from the brief's definition):
- A model enters with a release date inside the window from an official layer
  (announcement, new model card, API catalog/changelog, release), or when it is
  seen for the first time: a Hugging Face model made public after its page was
  created, or a new name on an independent leaderboard.
- News creates an entry only when three or more sites report the same launch of a
  model not seen before; it is labelled as press reports, not as official.
- The date that counts is the announcement, model-card creation or release
  date, never the date of a later article.
- Skipped: community fine-tunes, LoRA/adapters, merges, quantization-only
  uploads, datasets, product updates without a model, rumours.
- Kept and labelled as what they are: new model, major version, official
  preview, weights opened for an existing model, official API opening.
- Links only to announcements, model cards, repositories or official docs.
"""
import datetime as dt
import email.utils
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

UTC = dt.timezone.utc
ISRAEL = ZoneInfo("Asia/Jerusalem")
MONTHS = {m: i + 1 for i, m in enumerate(
    "january february march april may june july august september october november december".split())}
MONTHS.update({m[:3]: i for m, i in list(MONTHS.items())})
MONTHS["sept"] = 9

# Signal kinds. "creates" kinds may start an entry; the others only enrich one.
CREATES = {"announcement", "hf-new", "hf-weights", "github-release", "api-catalog", "changelog", "leaderboard", "press"}
SIGNAL_TEXT = {
    "announcement": "הכרזה רשמית",
    "hf-new": "כרטיס מודל חדש ב-Hugging Face",
    "hf-weights": "משקולות נוספו למאגר קיים",
    "github-release": "release רשמי ב-GitHub",
    "api-catalog": "נוסף לקטלוג API",
    "changelog": "יומן שינויים רשמי",
    "leaderboard": "הופיע לראשונה בטבלת בדיקה עצמאית",
    "press": "דווח בכמה אתרי חדשות",
}
# Link preference when one model has several signals.
LINK_ORDER = ("announcement", "hf-new", "hf-weights", "github-release", "changelog", "leaderboard")

FAMILIES = (
    "gpt", "o1", "o3", "o4", "o5", "sora", "codex", "whisper", "dall-e", "gpt-image", "gpt-oss",
    "claude", "opus", "sonnet", "haiku", "fable",
    "gemini", "gemma", "imagen", "veo", "lyria", "genie", "nano banana", "medgemma", "alphafold",
    "llama", "mistral", "mixtral", "codestral", "devstral", "magistral", "ministral", "pixtral", "voxtral",
    "command", "aya", "nemotron", "cosmos", "phi", "mai", "orca", "florence", "granite", "olmo", "molmo", "tulu",
    "qwen", "qwq", "deepseek", "kimi", "glm", "cogview", "cogvideo", "minimax", "hailuo", "ernie",
    "step", "internlm", "internvl", "seed", "seedream", "seedance", "doubao", "hunyuan", "grok", "jamba",
    "flux", "kontext", "stable diffusion", "sdxl", "sd3", "ideogram", "gen-", "aleph", "ray", "dream machine",
    "suno", "kling", "eleven", "sonic", "csm", "openaudio", "zonos", "pi0", "pi-0", "hermes", "intellect",
    "sakana", "wan", "ltx", "mimo", "ling", "ring", "lfm", "smollm", "apriel", "exaone", "sonar", "r1",
    "mureka", "hy-world", "hy world", "hunyuanworld", "ace music", "ace-step", "refineicl", "zaya", "marble", "inkling",
)
FAMILY_RE = re.compile(r"(?<![a-z0-9])(?:" + "|".join(re.escape(f) for f in FAMILIES) + r")", re.I)
MODEL_WORDS = re.compile(
    r"\b(?:model|models|weights|open[- ]?weights?|open[- ]?source|checkpoints?|llm|vlm|"
    r"text[- ]to[- ](?:image|video|speech)|tts|foundation model)\b", re.I)
LAUNCH_WORDS = re.compile(r"\b(?:introducing|introduces|announcing|launch(?:es|ing)?|release[sd]?|"
                          r"releasing|now available|preview|unveil(?:s|ing)?|meet)\b", re.I)
VERSION = re.compile(r"(?<![a-z])[a-z]*[- ]?v?\d+(?:\.\d+)*[a-z]?\b", re.I)
PRODUCT_ONLY = re.compile(r"\b(?:pricing|price|plans?|team plan|enterprise|partnership|customer|"
                          r"case study|hiring|careers?|event|webinar|policy|safety report|"
                          r"economic|funding|raises|acquires|acquisition|office|conference)\b", re.I)
PREVIEW = re.compile(r"(?:preview|experimental|(?<![a-z])exp(?![a-z])|beta|alpha)", re.I)
QUANT_NAME = re.compile(
    r"(?:[-_.](?:gguf|awq|gptq|exl2|exl3|mlx|bnb|nf4|int4|int8|w4a16|w8a8|fp8|nvfp4|mxfp4|"
    r"[2-8]bit|q[2-8](?:_k(?:_[sml])?)?|quantized|dynamic)(?=$|[-_.]))", re.I)
ADAPTER_NAME = re.compile(r"(?:^|[-_.])(?:lora|qlora|adapter|merge[sd]?|abliterated|uncensored)(?:$|[-_.])", re.I)
SDK_REPO = re.compile(r"(?:sdk|python|node|typescript|java|go|ruby|cli|client|cookbook|examples?|"
                      r"quickstarts?|docs|website|action|plugin|mcp|evals?|courses?|workshop)", re.I)
WEIGHT_FILES = re.compile(r"(\.safetensors|\.gguf|\.pth|\.ckpt|\.onnx|pytorch_model.*\.bin)$", re.I)
WEIGHT_EVENT = re.compile(r"copy checkpoint|(?:upload|release|publish|add).{0,80}"
                          r"(?:safetensors|gguf|checkpoint|weights)", re.I)

DATE_PATTERNS = (
    re.compile(r"\b(20\d\d)-(\d\d)-(\d\d)\b"),
    re.compile(r"\b(20\d\d)/(\d{1,2})/(\d{1,2})\b"),
    re.compile(r"(20\d\d)年(\d{1,2})月(\d{1,2})日"),
    re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d\d)\b", re.I),
    re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?,?\s+(20\d\d)\b", re.I),
)


def parse_time(value):
    """ISO, RFC 2822 or unix time -> aware UTC datetime, or None.
    A bare date returns a date object (day precision only)."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        try:
            return dt.datetime.fromtimestamp(value, UTC)
        except (OverflowError, OSError, ValueError):
            return None
    s = str(value).strip()
    if re.fullmatch(r"\d{4}-\d\d-\d\d", s):
        try:
            return dt.date.fromisoformat(s)
        except ValueError:
            return None
    try:
        t = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        try:
            t = email.utils.parsedate_to_datetime(s)
        except (TypeError, ValueError, IndexError):
            return None
    if t is None or t.tzinfo is None:
        return None
    return t.astimezone(UTC)


def text_dates(text):
    """All calendar dates written in a piece of text, in order of appearance."""
    found = []
    for rx in DATE_PATTERNS:
        for m in rx.finditer(text or ""):
            g = m.groups()
            try:
                if g[0].isdigit() and len(g[0]) == 4:
                    y, mo, d = int(g[0]), int(g[1]), int(g[2])
                elif g[0].isdigit():
                    d, mo, y = int(g[0]), MONTHS[g[1].lower()[:3]], int(g[2])
                else:
                    mo, d, y = MONTHS[g[0].lower()[:3]], int(g[1]), int(g[2])
                found.append((m.start(), dt.date(y, mo, d)))
            except (KeyError, ValueError):
                continue
    return [d for _, d in sorted(found)]


def in_window(value, start, end):
    """True when a release time falls inside [start, end).
    A date without a time counts for the Israel calendar day the window starts on,
    so each dated entry is reported exactly once."""
    t = value if isinstance(value, (dt.date, dt.datetime)) else parse_time(value)
    if t is None:
        return False
    if isinstance(t, dt.datetime):
        return start <= t < end
    return t == start.astimezone(ISRAEL).date()


def host_allowed(url, domains):
    try:
        p = urlsplit(url)
        host = (p.hostname or "").lower()
    except (TypeError, ValueError, AttributeError):
        return False
    if not isinstance(url, str) or len(url) > 1200 or p.scheme != "https" or p.username or p.password:
        return False
    return any(host == d or host.endswith("." + d) for d in domains)


def norm(text):
    s = (text or "").lower().replace("נאנו בננה", "nano banana")
    s = re.sub(r"[\s_/:]+", "-", s)
    return re.sub(r"-+", "-", s)


VARIANT = re.compile(
    r"-(?:instruct|chat|base|it|hf|thinking|reasoning|latest|turbo-latest|original|pt|sft|dpo|"
    r"\d+(?:\.\d+)?[bmk](?:-a\d+(?:\.\d+)?b)?|a\d+(?:\.\d+)?b|e\d+b|\d{4}(?:-\d\d(?:-\d\d)?)?|\d{6,8}|"
    r"gguf|awq|gptq|mlx|fp8|fp16|bf16|int4|int8|nvfp4|mxfp4|[2-8]bit)(?=$|-)")
SIZE_END = re.compile(r"-(?:tiny|mini|small|medium|large|xl|xxl|nano|micro)$")
PRECISION = re.compile(r"[-_](?:bf16|fp16|fp32|fp8|hf|original)$", re.I)


def model_part(name):
    """The model name inside a repo id, catalog name or headline."""
    s = (name or "").strip()
    m = re.match(r"^([^:]{1,40}):\s+(.+)$", s)
    if m and not re.search(r"\d", m.group(1)) and re.search(r"\d", m.group(2)):
        s = m.group(2)                    # "Prime Intellect: INTELLECT-4"
    s = s.split("/")[-1].strip()
    if " " in s:
        f = FAMILY_RE.search(s)
        if f:
            s = s[f.start():]
        else:
            s = re.sub(r"^(?:introducing|announcing|meet|launching|today we release)\s+", "", s, flags=re.I)
        s = re.split(r"\s*[:|!?,(\u2013\u2014]\s*|\s+-\s+|\s+(?:is|are|now|for|with|and|brings|in|on|at|by)\s+",
                     s, maxsplit=1, flags=re.I)[0]
        s = " ".join(s.split()[:4])
    while PRECISION.search(s):
        s = PRECISION.sub("", s)
    return s


def family_key(name):
    """Comparable family key: 'Qwen/Qwen4-72B-Instruct' -> 'qwen4'."""
    s = model_part(name)
    s = norm(s).strip("-")
    s = re.sub(r"^(?:openai|anthropic|google|meta|mistralai|deepseek-ai)-", "", s)
    prev = None
    while prev != s:
        prev = s
        s = SIZE_END.sub("", VARIANT.sub("", s))
    s = re.sub(r"-(?:preview|exp|experimental|beta)(?=$|-)", "", s)
    return s.strip("-.")


def text_mentions(key, text):
    """Whether normalised text names this family key. Keys too short or
    without a version number are not matched, to avoid false links."""
    if not key or len(key) < 4 or not re.search(r"\d", key):
        return False
    return re.search(r"(?<![a-z0-9])" + re.escape(key) + r"(?![a-z0-9])", norm(text)) is not None


LISTICLE = re.compile(r"\b(?:best|alternatives?|vs\.?|versus|compared|comparison|how to|guide|tips|"
                      r"ways to|what is|explained|tutorial|lessons|recap|roundup)\b", re.I)
NEW_WORD = re.compile(r"\b(?:new|our|open|first|latest|next[- ]generation)\b", re.I)


def model_title(title):
    """An announcement title about a model release (not research, business or SEO posts)."""
    t = title or ""
    if LISTICLE.search(t) or PRODUCT_ONLY.search(t):
        return False
    if FAMILY_RE.search(t) and (VERSION.search(t) or LAUNCH_WORDS.search(t)):
        return True
    return bool(MODEL_WORDS.search(t) and (LAUNCH_WORDS.search(t) or NEW_WORD.search(t)))


HEADLINE_SUFFIX = re.compile(r"(?:flash|pro|mini|max|small|medium|large|lite|nano|ultra|turbo|preview|coder|code|"
                             r"instant|thinking|vision|omni|audio|image|video|air|plus|cyber|high|\d+(?:\.\d+)?b)", re.I)


def headline_model(title):
    """'Tencent launches Hy World 3 to turn images…' -> 'Hy World 3', or None without a version."""
    f = FAMILY_RE.search(title or "")
    if not f:
        return None
    words, out = title[f.start():].split(), []
    for i, w in enumerate(words[:6]):
        bare = w.strip(",.:;!?()'\"“”‘’")
        done = any(re.search(r"\d", x) for x in out)
        if done and not HEADLINE_SUFFIX.fullmatch(bare):
            break
        if not done and i > 3:
            return None
        out.append(bare)
        if done or re.search(r"\d", bare):
            if w != bare and w[-1] in ",.:;!?":
                break
    return " ".join(out) if any(re.search(r"\d", x) for x in out) else None


def hf_exclusion(model, official_orgs, unlisted_min_likes=None):
    """Reason to skip a Hugging Face repo, or None if it may enter.
    unlisted_min_likes lets a trending original (non-derived) model from an
    organisation not in the list enter when it already has that many likes."""
    name = model.get("id") or model.get("modelId") or ""
    author = name.split("/")[0] if "/" in name else ""
    tags = [str(t).lower() for t in model.get("tags") or []]
    base = model.get("baseModelRelation") or ""
    for t in tags:
        if t.startswith("base_model:quantized:") or base == "quantized":
            return "quantization only"
        if t.startswith("base_model:adapter:") or base == "adapter" or t in ("lora", "peft"):
            return "adapter or LoRA"
        if t.startswith("base_model:merge:") or base == "merge" or t == "merge":
            return "merge"
    if QUANT_NAME.search(name.split("/")[-1]):
        return "quantization only"
    if ADAPTER_NAME.search(name.split("/")[-1]):
        return "adapter, merge or community variant"
    lowered = {o.lower() for o in official_orgs}
    if author.lower() not in lowered:
        if any(t.startswith("base_model:") for t in tags) or base == "finetune":
            return "community fine-tune"
        if unlisted_min_likes is None or int(model.get("likes") or 0) < unlisted_min_likes:
            return "not an official organisation"
    if "dataset" in tags:
        return "dataset"
    return None


TOOL_REPO = re.compile(r"(?:code|agent|desktop|app|vibe|studio|gateway|server|runtime|bench|eval|"
                       r"tool|kit|core|ui|web|chat-?ui|playground|demo|claude-code)", re.I)
UNSTABLE_TAG = re.compile(r"(?:alpha|canary|nightly|dev\d|rc\d?)", re.I)
WEIGHTS_TEXT = re.compile(r"\b(?:weights|checkpoints?|safetensors|model card)\b|huggingface\.co/(?!docs)", re.I)


def github_release_relevant(repo_name, release_name, body, tag=""):
    """A GitHub release that ships a model, not an SDK, app or tool version."""
    repo = repo_name.split("/")[-1]
    if UNSTABLE_TAG.search(f"{tag} {release_name}"):
        return False
    if SDK_REPO.search(repo) or TOOL_REPO.search(repo):
        return False                      # apps, CLIs and SDKs ship code, not models
    model_repo = FAMILY_RE.search(repo) and re.search(r"\d", repo)
    return bool(model_repo or WEIGHTS_TEXT.search(body or ""))


def status_label(name, kinds):
    """What the entry is, stated as it is (not every entry is a new model)."""
    if PREVIEW.search(name or ""):
        return "preview רשמי"
    if kinds <= {"api-catalog", "changelog"}:
        return "פתיחת API רשמית" if "changelog" in kinds else "נוסף לקטלוג API"
    if kinds == {"leaderboard"}:
        return "חדש בטבלה עצמאית"
    if kinds == {"press"}:
        return "לפי דיווחים בתקשורת"
    if kinds == {"hf-weights"}:
        return "פתיחת משקולות למודל קיים"
    if kinds <= {"github-release"}:
        return "גרסה ב-GitHub"
    return "מודל או גרסה חדשה"


ID_TOKEN = re.compile(r"(?<![\w.-])([a-z][a-z0-9]*(?:[-.][a-z0-9]+){1,6})(?![\w-])", re.I)


def changelog_entries(text):
    """Split changelog text into (date, entry text) pairs at short dated lines."""
    entries, current, buf = [], None, []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        dates = text_dates(line) if len(line) <= 80 else []
        if dates:
            if current:
                entries.append((current, " ".join(buf)))
            current, buf = dates[0], [line]
        elif current:
            buf.append(line)
    if current:
        entries.append((current, " ".join(buf)))
    return entries


def changelog_models(segment):
    """Model identifiers named in one dated changelog entry."""
    names = []
    for m in ID_TOKEN.finditer(segment or ""):
        tok = m.group(1)
        if FAMILY_RE.match(tok) and re.search(r"\d", tok) and tok.lower() not in (n.lower() for n in names):
            names.append(tok)
    return names[:6]


def merge(signals):
    """Group raw signals (dicts with name, kind, url, date, source) by family."""
    groups = {}
    for s in signals:
        if not s or not s.get("name"):
            continue
        key = family_key(s["name"]) or s["name"].lower()
        g = groups.setdefault(key, {"key": key, "names": [], "signals": [], "kinds": set(), "extra": {}})
        g["signals"].append(s)
        g["kinds"].add(s["kind"])
        if s["name"] not in g["names"]:
            g["names"].append(s["name"])
        for k, v in (s.get("extra") or {}).items():
            g["extra"].setdefault(k, v)
    out = []
    for g in groups.values():
        if not g["kinds"] & CREATES:
            continue
        link = None
        for kind in LINK_ORDER:
            link = next((s["url"] for s in g["signals"] if s["kind"] == kind and s.get("url")), None)
            if link:
                break
        dates = sorted(str(s.get("date")) for s in g["signals"] if s.get("date"))
        # Display the shortest clean model name of the group.
        name = min((model_part(n) for n in g["names"]), key=lambda n: (len(n), n))
        hf_ids = {s["extra"].get("hf_id") for s in g["signals"] if (s.get("extra") or {}).get("hf_id")}
        out.append({
            "key": g["key"], "name": name, "variants": len(hf_ids),
            "url": link, "date": dates[0] if dates else None,
            "kinds": sorted(g["kinds"]), "status": status_label(" ".join(g["names"]), g["kinds"]),
            "sources": sorted({s["source"] for s in g["signals"]}), "extra": g["extra"],
            "score": len(g["kinds"] & CREATES) * 2 + len({s["source"] for s in g["signals"]}),
        })
    out.sort(key=lambda x: (-x["score"], x["date"] or "", x["name"]))
    return out
