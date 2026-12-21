# STATUS

## 2026-12-21 – model watch also feeds the Tech-web model journal
- Why: the model journal on Tech-web (index.html) stopped updating after 15.12. Its cards were written by a separate morning job under the owner's account, which has not run since; nothing automatic fed the page.
- Done: `scripts/model_site_feed.py` keeps a public rolling feed `site/models-feed.json` (120 days, official links only, same filter as the Telegram digest). The daily run of `model-watch-telegram.yml` saves its scan and commits the feed after the digest (even if Telegram fails). New manual mode `site` (scan + feed only, no Telegram, window 24/48/72 hours). Tests: `scripts/test_model_site_feed.py`.
- Tech-web reads the feed through `/api/model-feed` and shows the entries as "סריקה יומית" cards next to its written archive.

## 2026-12-19 – model watch expanded to the full source list
- Done: scanner with eight layers (`scripts/model_watch.py`, `model_sources.py`, `model_rules.py`), new digest format, 30 offline tests (`scripts/test_model_watch.py`), workflow modes `daily` / `test` / `dry-run`.
- Dry run on GitHub's runner (window 18.12 08:00 – 19.12 08:00 Israel): about 150 of 175 sources read, scan takes under 30 seconds. All Hugging Face, GitHub, papers and local-run sources read.
- Sources that read nothing on the runner (reported in each run log, scan continues):
  - Page needs JavaScript, no dates readable: Qwen (qwen.ai), ByteDance Seed, InternLM, StepFun, Kling AI, Baidu ERNIE, Tencent Hunyuan, Sesame, Zyphra, Volcano Engine Ark. These labs are still covered through their Hugging Face and GitHub organisations.
  - No publication dates on article pages: Allen Institute for AI, Isomorphic Labs, Moonshot AI, Shanghai AI Laboratory.
  - Midjourney: its updates feed address returns a web page, not a feed.
  - Blocked or rate limited: Perplexity (403), LMArena (403), DeepSWE (connection closed), Physical Intelligence and VentureBeat (429, may pass on other days).
  - Need an API key: Together, Fireworks, Groq, Replicate catalogs.
  - Not scanned: Reuters (no public feed), official X accounts (need a signed-in API).
- Next: if a JavaScript-only lab matters, look for an official feed or sitemap for it; optional API keys (as repository secrets) would open the four keyed catalogs.
