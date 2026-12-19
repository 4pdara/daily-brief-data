# daily-brief-data

Automation repository for the Telegram briefs. It is meant to be public, so GitHub
Actions minutes are free. Nothing private lives in the code or the run logs:

- The bot token, chat id, read token and website address are repository secrets.
  GitHub hides secrets in logs and does not pass them to pull requests from forks.
- The work brief's run log prints only counts ("repo 3/8"), never repository
  names or project details. The brief itself goes only to the private Telegram chat.
- Set the `TECH_WEB_URL` secret to the website's base address (https only). The
  Hebrew headlines and model watch messages link to it; without it they send
  without the link.
- The Hebrew headlines are collected here (`scripts/collect_hebrew_news.py`), so
  the Telegram message does not depend on the website.

The primary GitHub Actions schedule is Sunday through Thursday at 08:07 Israel time, with fallback attempts at 08:37 and 09:17. GitHub may delay or skip any of these triggers. In December 2026 GitHub started these
schedules about 16 hours late or not at all, so a Vercel cron in the Tech-web
project (`api/cron-briefs.js`) dispatches the workflows every morning at 08:00
Israel time: the Tech-web headline collector, the work brief (Sunday through
Thursday), the Hebrew headlines and the model watch. It needs the Vercel
environment variable `GITHUB_DISPATCH_TOKEN`, a fine-grained token limited to
Tech-web and daily-brief-data with **Actions: Read and write** only. The news
and model digests send at most once per brief day (08:00 to 08:00 Israel time),
so a late GitHub schedule after the morning dispatch sends nothing. The workflow reads repositories owned by 4pdara with the
read-only `BRIEF_TOKEN`. It stores a temporary JSON file on the runner just
long enough to format and send the Hebrew work brief to the private Telegram
bot. It does not commit, push, cache, or upload a backup of the report. GitHub
keeps its normal run status and logs. No report data is stored in the delivery receipt. The news and model-watch workflows are separate.

## Daily Telegram brief

The workflow sends a Hebrew summary only after collection succeeds. A successful
Telegram receipt step suppresses subsequent sends on the same Israel date. The
report watermark uses the collection timestamp of the last confirmed complete
delivery, whether scheduled or dispatched. A partial delivery does not advance
that watermark. When there is no verified receipt, the initial lookback is
seven days; the history lookup is bounded to 30 days. If receipt history cannot
be read, sending stops rather than risking an unchecked duplicate.

1. Open [BotFather](https://t.me/BotFather), create a dedicated bot with `/newbot`,
   and save its token as the repository's `TELEGRAM_BOT_TOKEN` secret in
   **Settings → Secrets and variables → Actions**.
2. Open a private chat with that bot and press **Start** or send `/start`.
3. On `main`, run **Actions → Collect brief data → Run workflow** with
   **Show the private Telegram chat ID after sending /start** checked. Copy
   the ID from the **Show private Telegram chat ID** step. The setup run reads
   recent bot updates and displays only the chat ID when exactly one private
   chat sent `/start`.
4. Store the ID as the `TELEGRAM_CHAT_ID` repository secret. Run the workflow
   again with the setup option unchecked to verify delivery.

With both secrets absent the workflow skips Telegram delivery. Keep the bot
token in GitHub Secrets and use a private chat because the message contains
information from private repositories.

## Model watch (`model-watch-telegram.yml`)

A daily, deterministic digest of new AI models (no AI involved). The scanner
(`scripts/model_watch.py`) reads eight layers; the source list is in
`scripts/model_sources.py` and the filtering rules in `scripts/model_rules.py`.

| Layer | Sources | Role |
|---|---|---|
| Official announcements | ~50 lab blogs/newsrooms (OpenAI, Anthropic, Google DeepMind, Meta, xAI, Mistral, NVIDIA, Qwen, DeepSeek, Runway, ElevenLabs …) via RSS, sitemap or listing page | can create an entry |
| Hugging Face | new model cards by creation date in ~45 official organisations, weights newly added to existing repos, Trending | can create an entry |
| GitHub | releases of official organisations (deepseek-ai, QwenLM, InternLM, mistralai, meta-llama, google-deepmind, openai, anthropics …) | can create an entry |
| API catalogs and changelogs | OpenRouter, fal.ai (Together, Fireworks, Groq, Replicate need keys and are reported as such); Gemini, OpenAI, Anthropic, Mistral changelogs; BytePlus, Volcano Engine, Alibaba Model Studio, Tencent Cloud | can create an entry |
| Papers | arXiv cs.AI/cs.CL/cs.CV/cs.SD/cs.RO, Hugging Face Daily Papers | technical-report link only |
| Benchmarks | Artificial Analysis, LMArena, Vals AI, SWE-bench, Terminal-Bench, Tau-Bench … | verification only ("independent check") |
| Local run | llama.cpp, vLLM, SGLang, Ollama releases/library, LM Studio, GGUF uploads (unsloth, bartowski, ggml-org, mradermacher, lmstudio-community), mlx-community | availability only; running is not tested |
| News | TechCrunch, The Verge, VentureBeat, Ars Technica, 9to5Google, MarkTechPost | cross-check only, never creates an entry |

Rules: an entry needs a release date inside the 08:00–08:00 Israel window from
an official layer (the announcement, model-card creation or release date, not a
later article). Community fine-tunes, LoRA/adapters, merges, quantization-only
uploads, datasets and code releases without a model are skipped and counted.
Each entry is labelled as what it is (new model/version, official preview,
weights opened, API opening, catalog listing). The digest states no vendor
performance numbers; a model found on an independent leaderboard is marked
"בדיקה עצמאית". Links go only to official domains, Hugging Face, GitHub or
arXiv; catalog-only entries have no link. A source that fails, needs a key or
blocks the runner is listed in the run log and the scan goes on.

Manual run: **Actions → Send model watch to Telegram → Run workflow** with
`mode` = `dry-run` (scan and print, no Telegram), `test` (labeled test
message, does not count as the day's digest) or `daily`.
