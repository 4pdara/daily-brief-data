"""Offline tests for the model watch filters, parsers and digest (no network)."""
import datetime as dt
import json
import unittest
from unittest.mock import patch

import model_rules as R
import model_watch as W
import model_watch_telegram as T

UTC = dt.timezone.utc
END = dt.datetime(2026, 12, 19, 6, tzinfo=UTC)      # 08:00 Israel
START = END - dt.timedelta(hours=24)                 # 08:00 Israel the day before
OFFICIAL = ("Qwen", "deepseek-ai", "google")


def model(name, tags=(), likes=0):
    return {"id": name, "tags": list(tags), "likes": likes}


class WindowRules(unittest.TestCase):
    def test_release_time_inside_window(self):
        self.assertTrue(R.in_window("2026-12-18T07:00:00Z", START, END))
        self.assertFalse(R.in_window("2026-12-18T05:59:59Z", START, END))
        self.assertFalse(R.in_window("2026-12-19T06:00:00Z", START, END))
        self.assertTrue(R.in_window("Fri, 18 Dec 2026 20:00:00 GMT", START, END))
        self.assertTrue(R.in_window(1797616800, START, END))   # unix time 2026-12-18 18:00 UTC

    def test_bare_date_counts_once_for_the_day_the_window_starts(self):
        self.assertTrue(R.in_window("2026-12-18", START, END))
        self.assertFalse(R.in_window("2026-12-19", START, END))
        self.assertFalse(R.in_window("2026-12-17", START, END))

    def test_unparseable_dates_never_enter(self):
        for bad in (None, "", "soon", "2026-13-40"):
            self.assertFalse(R.in_window(bad, START, END))

    def test_dates_written_in_text(self):
        self.assertEqual(R.text_dates("Posted December 18, 2026 by the team"), [dt.date(2026, 12, 18)])
        self.assertEqual(R.text_dates("18 Dec 2026"), [dt.date(2026, 12, 18)])
        self.assertEqual(R.text_dates("2026年12月18日 发布"), [dt.date(2026, 12, 18)])
        self.assertEqual(R.text_dates("Sept 3, 2026"), [dt.date(2026, 9, 3)])


class HuggingFaceRules(unittest.TestCase):
    def test_official_new_model_enters(self):
        self.assertIsNone(R.hf_exclusion(model("Qwen/Qwen4-72B-Instruct",
                                               ["base_model:finetune:Qwen/Qwen4-72B-Base"]), OFFICIAL))

    def test_quantization_lora_and_merge_are_skipped(self):
        self.assertEqual(R.hf_exclusion(model("Qwen/Qwen4-72B-Instruct-FP8"), OFFICIAL), "quantization only")
        self.assertEqual(R.hf_exclusion(model("Qwen/Qwen4-72B-Instruct-GGUF"), OFFICIAL), "quantization only")
        self.assertEqual(R.hf_exclusion(model("Qwen/x", ["base_model:quantized:Qwen/y"]), OFFICIAL), "quantization only")
        self.assertEqual(R.hf_exclusion(model("Qwen/x", ["base_model:adapter:Qwen/y"]), OFFICIAL), "adapter or LoRA")
        self.assertEqual(R.hf_exclusion(model("Qwen/x", ["base_model:merge:Qwen/y"]), OFFICIAL), "merge")

    def test_community_fine_tune_is_skipped_even_when_trending(self):
        m = model("someone/Qwen4-roleplay", ["base_model:finetune:Qwen/Qwen4-72B"], likes=900)
        self.assertEqual(R.hf_exclusion(m, OFFICIAL, unlisted_min_likes=40), "community fine-tune")

    def test_unlisted_original_model_enters_only_from_trending_with_likes(self):
        m = model("newlab/NewLab-1", likes=120)
        self.assertEqual(R.hf_exclusion(m, OFFICIAL), "not an official organisation")
        self.assertIsNone(R.hf_exclusion(m, OFFICIAL, unlisted_min_likes=40))
        self.assertIsNotNone(R.hf_exclusion(model("newlab/NewLab-1", likes=3), OFFICIAL, unlisted_min_likes=40))


class TitleAndReleaseRules(unittest.TestCase):
    def test_model_announcements_pass_and_business_posts_do_not(self):
        for title in ("Introducing Gemini 3.5 Flash", "DeepSeek-V4 is now available",
                      "Our new open-weight model", "Qwen4: thinking deeper"):
            self.assertTrue(R.model_title(title), title)
        self.assertTrue(R.model_title("Introducing GPT-Live-1.2 with full-duplex video"))
        for title in ("Anthropic raises Series G funding", "Our new office in Tokyo",
                      "Best Pollo AI Alternatives: Model Aggregators Compared",
                      "Finding communities in a token graph speeds up long-context LLM inference",
                      "Customer story: how Acme uses our platform", "Claude for Chrome"):
            self.assertFalse(R.model_title(title), title)

    def test_github_sdk_releases_are_not_models(self):
        self.assertFalse(R.github_release_relevant("openai/openai-python", "v2.3.0", "Bug fixes"))
        self.assertTrue(R.github_release_relevant("deepseek-ai/DeepSeek-V4", "v1.0", "Weights released"))
        self.assertTrue(R.github_release_relevant("QwenLM/Qwen4", "Qwen4", ""))
        for repo, name, tag in (("mistralai/mistral-vibe", "v3.2.5", "v3.2.5"), ("openai/codex", "rust-v0.180.0-alpha.7", "rust-v0.180.0-alpha.7"),
                                ("anthropics/claude-code", "v2.1.353 checkpoints", "v2.1.353"), ("MiniMax-AI/OpenAgentCore", "v0.21.0", "v0.21.0"),
                                ("MoonshotAI/kimi-code-desktop", "Kimi Code Desktop 1.8.0-canary", "1.8.0-canary.1")):
            self.assertFalse(R.github_release_relevant(repo, name, "Fixes and improvements", tag), repo)

    def test_labels_say_what_the_entry_is(self):
        self.assertEqual(R.status_label("Gemini 3.5 Pro Preview", {"changelog"}), "preview רשמי")
        self.assertEqual(R.status_label("gpt-6", {"api-catalog"}), "נוסף לקטלוג API")
        self.assertEqual(R.status_label("gpt-6", {"changelog", "api-catalog"}), "פתיחת API רשמית")
        self.assertEqual(R.status_label("Llama 5", {"hf-weights"}), "פתיחת משקולות למודל קיים")
        self.assertEqual(R.status_label("Qwen4", {"hf-new", "announcement"}), "מודל או גרסה חדשה")


class FamilyAndMerge(unittest.TestCase):
    def test_family_key_joins_names_across_sources(self):
        for name in ("Qwen/Qwen4-72B-Instruct", "Qwen: Qwen4 72B", "qwen4-235b-a22b-fp8", "Qwen4"):
            self.assertEqual(R.family_key(name), "qwen4", name)
        self.assertEqual(R.family_key("deepseek-ai/DeepSeek-V4-Base"), "deepseek-v4")
        self.assertEqual(R.family_key("gemini-3.5-flash-preview-12-2026"), "gemini-3.5-flash-12")
        self.assertEqual(R.family_key("DeepSeek-V4 is now available"), "deepseek-v4")
        self.assertEqual(R.family_key("Mistral Large 4 is here"), "mistral-large-4")
        for size in ("tiny", "small", "large"):
            self.assertEqual(R.family_key(f"amazon/chronos-3-synth-{size}"), "chronos-3-synth")
        self.assertEqual(R.family_key("Prime Intellect: INTELLECT-4"), "intellect-4")
        self.assertEqual(R.family_key("PrimeIntellect/INTELLECT-4-BF16"), "intellect-4")
        self.assertEqual(R.family_key("Introducing Gemini 3.5 Flash: faster"), "gemini-3.5-flash")

    def test_mentions_need_a_versioned_key(self):
        self.assertTrue(R.text_mentions("qwen4", "Alibaba releases Qwen4 with 1M context"))
        self.assertFalse(R.text_mentions("qwen4", "Qwen45 is a different model"))
        self.assertFalse(R.text_mentions("llama", "Llama news"))

    def test_news_alone_never_creates_an_entry(self):
        merged = R.merge([{"name": "Qwen4", "kind": "news", "url": None, "date": None, "source": "TechCrunch"}])
        self.assertEqual(merged, [])

    def test_merge_prefers_official_link_and_counts_sources(self):
        merged = R.merge([
            {"name": "Qwen: Qwen4 72B", "kind": "api-catalog", "url": None, "date": "2026-12-18T10:00:00+00:00", "source": "OpenRouter"},
            {"name": "Qwen/Qwen4-72B", "kind": "hf-new", "url": "https://huggingface.co/Qwen/Qwen4-72B",
             "date": "2026-12-18T09:00:00+00:00", "source": "Hugging Face / Qwen", "extra": {"hf_id": "Qwen/Qwen4-72B"}},
            {"name": "Introducing Qwen4", "kind": "announcement", "url": "https://qwen.ai/blog?id=qwen4",
             "date": "2026-12-18T09:30:00+00:00", "source": "Qwen"},
        ])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["url"], "https://qwen.ai/blog?id=qwen4")
        self.assertEqual(merged[0]["extra"]["hf_id"], "Qwen/Qwen4-72B")
        self.assertEqual(len(merged[0]["sources"]), 3)
        self.assertEqual(merged[0]["name"], "Qwen4")

    def test_links_only_to_listed_https_domains(self):
        self.assertTrue(R.host_allowed("https://huggingface.co/Qwen/Qwen4", {"huggingface.co"}))
        self.assertTrue(R.host_allowed("https://blog.mistral.ai/x", {"mistral.ai"}))
        self.assertFalse(R.host_allowed("http://huggingface.co/x", {"huggingface.co"}))
        self.assertFalse(R.host_allowed("https://huggingface.co.evil.example/x", {"huggingface.co"}))
        self.assertFalse(R.host_allowed("https://user:pw@huggingface.co/x", {"huggingface.co"}))


class Parsers(unittest.TestCase):
    def setUp(self):
        W.START, W.END = START, END

    def test_changelog_entries_and_model_ids(self):
        text = "Changelog\nDecember 18, 2026\nReleased gemini-3.5-flash-preview and gemini-3.5-flash-lite.\nDecember 10, 2026\nOld gemini-3.0-pro"
        entries = R.changelog_entries(text)
        self.assertEqual([e[0] for e in entries], [dt.date(2026, 12, 18), dt.date(2026, 12, 10)])
        self.assertEqual(R.changelog_models(entries[0][1]), ["gemini-3.5-flash-preview", "gemini-3.5-flash-lite"])

    def test_rss_and_atom_feeds(self):
        rss = b"""<rss><channel><item><title>Introducing GPT-6</title><link>https://openai.com/index/gpt-6</link>
        <pubDate>Fri, 18 Dec 2026 18:00:00 GMT</pubDate></item></channel></rss>"""
        atom = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Gemma 4</title>
        <link rel="alternate" href="https://deepmind.google/gemma-4"/><published>2026-12-18T12:00:00Z</published></entry></feed>"""
        self.assertEqual(W.feed_items(rss)[0][1], "https://openai.com/index/gpt-6")
        self.assertEqual(W.feed_items(atom)[0][0], "Gemma 4")
        with self.assertRaises(ValueError):
            W.feed_items(b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>')
        with self.assertRaises(ValueError):
            W.feed_items(b'<?xml version="1.0"?>\n<!-- c --><!DOCTYPE x><rss/>')
        ghost = b'<?xml version="1.0"?><rss><channel><item><title>V8</title><link>https://updates.midjourney.com/v8/</link><description><![CDATA[<!DOCTYPE html><p>x</p>]]></description></item></channel></rss>'
        self.assertEqual(W.feed_items(ghost)[0][0], "V8")

    def test_feed_source_keeps_only_official_links_in_window(self):
        rss = b"""<rss><channel>
        <item><title>Introducing GPT-6</title><link>https://openai.com/index/gpt-6</link><pubDate>Fri, 18 Dec 2026 18:00:00 GMT</pubDate></item>
        <item><title>Introducing GPT-5.9</title><link>https://openai.com/index/old</link><pubDate>Mon, 14 Dec 2026 18:00:00 GMT</pubDate></item>
        <item><title>New model o5</title><link>https://evil.example/o5</link><pubDate>Fri, 18 Dec 2026 19:00:00 GMT</pubDate></item>
        </channel></rss>"""
        with patch.object(W, "get", return_value=rss):
            rows = W.official(("OpenAI", "feed", "https://openai.com/news/rss.xml", "openai.com", None))
        self.assertEqual([r["name"] for r in rows], ["Introducing GPT-6", "New model o5"])
        self.assertEqual(rows[0]["url"], "https://openai.com/index/gpt-6")
        self.assertIsNone(rows[1]["url"])   # foreign link dropped

    def test_listing_page_with_dates(self):
        page = b"""<html><a href="/news/mistral-large-4">Mistral Large 4 is here</a><span>Dec 18, 2026</span>
        <a href="/news/old-post">Codestral 3 model</a><span>Nov 2, 2026</span>
        <a href="/news/funding">We raised funding</a><span>Dec 18, 2026</span></html>"""
        with patch.object(W, "get", return_value=page):
            rows = W.official(("Mistral AI", "page", "https://mistral.ai/news", "mistral.ai", r"^/news/[a-z0-9-]+/?$"))
        self.assertEqual([r["name"] for r in rows], ["Mistral Large 4 is here"])

    def test_catalog_uses_creation_time_and_keeps_no_link(self):
        data = json.dumps({"data": [
            {"id": "qwen/qwen4-72b", "name": "Qwen: Qwen4 72B", "created": 1797616800},
            {"id": "old/model-1", "name": "Old: Model 1", "created": 1700000000},
            {"id": "qwen/qwen4-72b:free", "name": "Qwen: Qwen4 72B (free)", "created": 1797616800},
        ]}).encode()
        with patch.object(W, "get", return_value=data):
            rows = W.catalog(("OpenRouter Models", "openrouter", "https://openrouter.ai/api/v1/models", "openrouter.ai"))
        self.assertEqual([(r["name"], r["url"]) for r in rows], [("Qwen4 72B", None)])

    def test_second_address_is_tried_when_the_first_fails(self):
        rss = b"<rss><channel><item><title>Introducing Gemma 5</title><link>https://deepmind.google/gemma-5</link><pubDate>Fri, 18 Dec 2026 18:00:00 GMT</pubDate></item></channel></rss>"
        def fake(url, **_):
            if "first" in url:
                raise OSError("down")
            return rss
        with patch.object(W, "get", side_effect=fake):
            rows = W.official(("DeepMind", "feed", ("https://deepmind.google/first.xml", "https://deepmind.google/second.xml"), "deepmind.google", None))
        self.assertEqual([r["name"] for r in rows], ["Introducing Gemma 5"])

    def test_catalog_without_dates_is_reported_not_silent(self):
        with patch.object(W, "get", return_value=b'{"data":[{"id":"x"}]}'):
            with self.assertRaises(ValueError):
                W.catalog(("X", "keyed", "https://x.example/models", "x.example"))

    def test_a_failing_source_does_not_stop_the_others(self):
        def boom(_):
            raise OSError("down")
        def fine(_):
            return [{"name": "Qwen4", "kind": "hf-new", "url": None, "date": None, "source": "s"}]
        results = []
        signals = W.run_jobs([(boom, None, "bad"), (fine, None, "good")], lambda fn: "hf", results)
        self.assertEqual(len(signals), 1)
        self.assertEqual({r["name"]: r["ok"] for r in results}, {"bad": False, "good": True})


class Digest(unittest.TestCase):
    def candidate(self, **kw):
        c = {"key": "qwen4", "name": "Qwen4-72B", "url": "https://huggingface.co/Qwen/Qwen4-72B",
             "kinds": ["announcement", "hf-new"], "status": "מודל או גרסה חדשה", "sources": ["Qwen"],
             "card": {"params": 72_700_000_000, "context": 131072, "license": "apache-2.0", "moe": [8, 128]},
             "quant": {"gguf": ["unsloth"], "mlx": ["mlx-community"]}, "bench": ["LMArena Leaderboard"],
             "news": ["TechCrunch AI"], "paper": ["arXiv", "https://arxiv.org/abs/2612.00001"], "local": []}
        c.update(kw)
        return c

    def test_digest_lines_escape_and_label(self):
        data = {"candidates": [self.candidate(name="Bad <b>name</b>")], "sources": [{"ok": True}], "sourcesOK": ["a"]}
        text, n, h = T.fmt(data, [], 0, True, START, END)
        self.assertEqual((n, h), (1, 0))
        self.assertIn("&lt;b&gt;", text)
        self.assertIn("הודעת ניסיון", text)
        for part in ("72.7B", "128K", "apache-2.0", "דוח טכני", "בדיקה עצמאית", "הרצה לא נבדקה", "TechCrunch"):
            self.assertIn(part, text)

    def test_foreign_links_are_not_rendered(self):
        data = {"candidates": [self.candidate(url="https://evil.example/qwen4", paper=["x", "https://evil.example/p"])]}
        text, _, _ = T.fmt(data, [], 0, False, START, END)
        self.assertNotIn("evil.example", text)

    def test_message_stays_within_telegram_limit(self):
        many = [self.candidate(name=f"Model-{i}" * 6, key=f"m{i}") for i in range(20)]
        text, n, _ = T.fmt({"candidates": many}, [], 0, False, START, END)
        self.assertLessEqual(len(text), T.LIMIT)
        self.assertLessEqual(n, T.MAX_MODELS)
        self.assertIn("ועוד", text)

    def test_empty_day_says_so(self):
        text, n, _ = T.fmt({"candidates": []}, [], 0, False, START, END)
        self.assertEqual(n, 0)
        self.assertIn("לא אותר מודל", text)


if __name__ == "__main__":
    unittest.main()
