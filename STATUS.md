# STATUS

## 2026-12-23 – model watch finds more and carries content (live)
- Why: another agent reported six models on 22.12 and this scan found none of them. Hugging Face pages are created privately and opened days later, so the creation date misses them.
- Detection: `site/seen-models.json` remembers what earlier scans saw. New now also means: an official Hugging Face page seen for the first time (created up to 30 days ago), or a launch covered by three or more news sites (labelled as press reports). Zyphra is read from its sitemap.
- Content, no AI (`scripts/model_card.py`): the maker's own text, highlight bullets, benchmark table and links, copied from the model card.
- Checked on the 22.12 window: finds Dory2.0, ZONOS3-Small and RefineICL-2. Mureka V9.6 was found only on Artificial Analysis, whose terms forbid automated reading, so that check was removed. Hy World 3 is found only when the press search returns three sites. WIZ.AI Unison is not found: its site has no dated page a script can read.
- The committed seen-models.json leaves those models out on purpose, so the first run after merging reports them. Refresh it before a late merge, or models from the days between may repeat once.
- Merged 2026-12-23 11:43 Israel with the owner's approval. The labelled test and a site run on GitHub both succeeded and found the three models.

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
