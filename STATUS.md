# STATUS

## 2026-12-19 – model watch expanded to the full source list
- Done: new scanner with eight layers (`scripts/model_watch.py`, `model_sources.py`, `model_rules.py`), new digest format, 27 offline tests (`scripts/test_model_watch.py`), workflow modes `daily` / `test` / `dry-run`.
- Next: check the dry-run log for sources that block GitHub's runners and fix or drop their addresses.
- Not covered: Reuters (no public feed), official X accounts (need a signed-in API), Together/Fireworks/Groq/Replicate catalogs (need API keys).
