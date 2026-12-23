import datetime as dt
import unittest

import model_card as C
import model_rules as R
import model_site_feed as F
import model_watch as W

CARD = """---
license: other
---
# Dory 2
<div align="center"><a href="https://discord.gg/x"><img src="https://img.shields.io/x"/></a></div>

**Dory 2** is a [looped](https://example.com) language model that scales compute by repeating a shared block of layers.

**Paper:** [One Model](https://arxiv.org/abs/2610.12582)

## Highlights
* **Elastic compute:** adjust the loop count per request to balance accuracy and cost.
* **Token efficient:** the model needs fewer generated tokens to solve the same task.

## Benchmarks
<table><tr><th rowspan="2">Category</th><th rowspan="2">Benchmark</th><th colspan="2">Dory</th></tr>
<tr><th>K=1</th><th>K=2</th></tr>
<tr><td rowspan="2">Agentic</td><td>GDPval</td><td>651</td><td>878</td></tr>
<tr><td>Terminal-Bench</td><td>14.5</td><td><b>25.8</b></td></tr></table>

```python
| not | a table |
```
"""
UTC = dt.timezone.utc


class Card(unittest.TestCase):
    def test_extracts_text_points_table_links(self):
        a = C.parse_card(CARD)
        self.assertTrue(a["text"].startswith("Dory 2 is a looped language model"))
        self.assertEqual(len(a["points"]), 2)
        self.assertEqual(a["table"]["cols"], ["Category", "Benchmark", "Dory K=1", "Dory K=2"])
        self.assertEqual(a["table"]["rows"][1], ["Agentic", "Terminal-Bench", "14.5", "25.8"])
        self.assertEqual(a["links"]["paper"], "https://arxiv.org/abs/2610.12582")

    def test_ignores_tables_that_are_not_results(self):
        md = "# X\n\n## Files\n\n| File | Use |\n|---|---|\n| a.bin | weights |\n| b.bin | codec |\n"
        self.assertNotIn("table", C.parse_card(md))
        self.assertEqual(C.parse_card(""), {})

    def test_page_description(self):
        page = b'<meta property="og:description" content="A new model for speech, recognition and general audio understanding.">'
        self.assertIn("speech", C.parse_page(page)["text"])

    def test_feed_keeps_only_safe_content(self):
        out = F.about({"text": "<b>hi</b> there", "links": {"code": "https://evil.example/x", "paper": "https://arxiv.org/abs/1"},
                       "table": {"cols": ["a", "b"], "rows": [["<i>x</i>", "1"]]}})
        self.assertNotIn("<", str(out))
        self.assertEqual(out["links"], {"paper": "https://arxiv.org/abs/1"})


class Fresh(unittest.TestCase):
    def setUp(self):
        self.saved = (W.START, W.END, W.SEEN)
        W.START, W.END = dt.datetime(2026, 12, 22, 6, tzinfo=UTC), dt.datetime(2026, 12, 23, 6, tzinfo=UTC)
        W.SEEN = {"hf": {"nvidia/old": "2026-12-10T00:00:00Z"}, "orgs": ["nvidia"], "press": ["gpt-6"],
                  "boards": {}}

    def tearDown(self):
        W.START, W.END, W.SEEN = self.saved

    def fresh(self, name, created, org="nvidia", **kw):
        return W.hf_fresh(dict(id=name, createdAt=created, **kw), org)[0]

    def test_page_made_public_later_is_new(self):
        self.assertTrue(self.fresh("nvidia/dory", "2026-12-20T09:00:00Z"))
        self.assertFalse(self.fresh("nvidia/old", "2026-12-10T00:00:00Z"))
        self.assertFalse(self.fresh("nvidia/ancient", "2026-06-10T00:00:00Z"))
        self.assertTrue(self.fresh("nvidia/today", "2026-12-22T09:00:00Z"))

    def test_first_read_of_an_organisation_does_not_flood(self):
        self.assertFalse(self.fresh("neworg/x", "2026-12-20T09:00:00Z", org="neworg"))
        W.SEEN = {}
        self.assertFalse(self.fresh("nvidia/dory", "2026-12-20T09:00:00Z"))

    def test_press_needs_three_sites(self):
        row = lambda k, o: dict(key=k, name=k, outlet=o, url="https://news.google.com/" + o, date="2026-12-22", launch=o != "c", press=True)
        rows = [row("hy-world-3", x) for x in "abc"] + [row("kimi-k9", "a")] + [row("gpt-6", x) for x in "abc"]
        self.assertEqual([s["name"] for s in W.press_signals(rows)], ["hy-world-3"])

    def test_headline_names(self):
        self.assertEqual(R.headline_model("Tencent launches Hy World 3 to turn images into worlds"), "Hy World 3")
        self.assertEqual(R.headline_model("Kimi K3.2 Flash: Moonshot Unveils Cheaper AI"), "Kimi K3.2 Flash")
        self.assertIsNone(R.headline_model("OpenAI launches a new office"))

    def test_seen_file_forgets_old_pages(self):
        now = dt.datetime(2026, 12, 23, tzinfo=UTC)
        s = F.update_seen({"hf": {"a/b": "2026-10-01T00:00:00Z"}, "boards": {"T": ["x"]}},
                          {"hf": {"c/d": "2026-12-22T00:00:00Z"}, "orgs": ["c"], "boards": {"T": ["y"]}, "press": ["k"]}, now)
        self.assertEqual(s["hf"], {"c/d": "2026-12-22T00:00:00Z"})
        self.assertEqual((s["boards"]["T"], s["orgs"], s["press"]), (["x", "y"], ["c"], ["k"]))


if __name__ == "__main__":
    unittest.main()
