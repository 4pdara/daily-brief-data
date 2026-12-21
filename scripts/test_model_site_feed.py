import datetime as dt
import unittest

import model_site_feed as F

NOW = dt.datetime(2026, 12, 22, 6, 0, tzinfo=dt.timezone.utc)
RESULT = {
    "start": "2026-12-21T06:00:00+00:00", "end": "2026-12-22T06:00:00+00:00",
    "sourcesOK": ["a", "b"], "sources": [{}, {}, {}],
    "candidates": [
        {"key": "hunyuan movieroll", "name": "Hunyuan MovieRoll", "kinds": ["github-release"],
         "status": "גרסה ב-GitHub", "date": "2026-12-21T10:00:00Z",
         "url": "https://github.com/Tencent-Hunyuan/MovieRoll/releases/tag/v1", "sources": ["GitHub / Tencent-Hunyuan"],
         "card": {"params": 8e9, "context": 32768, "license": "apache-2.0", "gated": False},
         "paper": ["arXiv", "https://arxiv.org/abs/2612.00001"], "quant": {"gguf": ["unsloth"], "mlx": []},
         "local": [], "bench": [], "news": ["The Verge AI"]},
        {"key": "evil", "name": "Bad link model", "kinds": ["hf-new"], "url": "https://evil.example/x", "sources": []},
        {"key": "news only", "name": "Rumour", "kinds": ["news"], "url": None, "sources": []},
    ],
}


class SiteFeed(unittest.TestCase):
    def test_keeps_official_entries_only(self):
        out = F.update(RESULT, {}, NOW)
        by = {m["name"]: m for m in out["models"]}
        self.assertEqual(sorted(by), ["Bad link model", "Hunyuan MovieRoll"])  # news-only entry dropped
        self.assertIsNone(by["Bad link model"]["url"])  # unofficial host dropped
        self.assertEqual(by["Bad link model"]["date"], RESULT["end"])  # no date: day of the scan
        good = by["Hunyuan MovieRoll"]
        self.assertEqual(good["card"]["context"], 32768)
        self.assertEqual(good["paper"][1], "https://arxiv.org/abs/2612.00001")
        self.assertEqual(good["gguf"], ["unsloth"])
        self.assertEqual((out["sourcesRead"], out["sourcesTotal"]), (2, 3))

    def test_merges_repeat_and_drops_old(self):
        old = {"models": [
            {"key": "hunyuan movieroll", "name": "Hunyuan MovieRoll", "date": "2026-12-20T00:00:00+00:00",
             "kinds": ["hf-new"], "sources": ["Hugging Face / tencent"], "url": None},
            {"key": "ancient", "name": "Ancient", "date": "2026-01-01T00:00:00+00:00", "kinds": ["hf-new"]},
        ]}
        out = F.update(RESULT, old, NOW)
        m = {x["key"]: x for x in out["models"]}
        self.assertNotIn("ancient", m)
        hy = m["hunyuan movieroll"]
        self.assertEqual(hy["date"], "2026-12-20T00:00:00+00:00")  # first date kept
        self.assertEqual(hy["kinds"], ["github-release", "hf-new"])
        self.assertTrue(hy["url"].startswith("https://github.com/"))

    def test_strips_markup(self):
        r = dict(RESULT, candidates=[{"key": "x", "name": "<script>X</script> 2", "kinds": ["hf-new"], "sources": []}])
        self.assertNotIn("<", F.update(r, {}, NOW)["models"][0]["name"])


if __name__ == "__main__":
    unittest.main()
