"""Local-only fixtures; do not read bot secrets or send any Telegram messages."""
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest

from telegram_brief import render_brief
from hebrew_headlines_telegram import format_message
from model_watch_telegram import fmt

STAMP=datetime(2026,12,10,6,tzinfo=timezone.utc)
class Visible(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text=[]
        self.links=[]
    def handle_data(self,data):self.text.append(data)
    def handle_starttag(self,tag,attrs):
        if tag=="a":self.links.append(dict(attrs)["href"])

class TestTelegramRTL(unittest.TestCase):
    def check_rtl(self,msg):
        p=Visible(); p.feed(msg)
        seen=''.join(p.text)
        self.assertTrue(all(s.startswith("\u200f") for s in seen.splitlines() if s))
        self.assertEqual(seen.count("\u2068"), seen.count("\u2069"))
        self.assertNotIn("\u202e",seen)
        self.assertLess(len(seen.encode("utf-16-le"))//2,4096)
        return p,seen
    def test_news(self):
        link="https://news.google.com/rss/articles/example?a=1&b=2"
        data={"checkedAt":STAMP.isoformat(),"items":[{"category":"technology","title":"בדיקת \u202ePython < 4.6","source":"Gadgety","url":link}]}
        msg,n=format_message(data)
        p,s=self.check_rtl(msg)
        self.assertEqual(n,1)
        self.assertIn("\u2068בדיקת Python < 4.6\u2069",s)
        self.assertIn("\u2068Gadgety\u2069",s)
        self.assertIn(link,p.links)
    def test_models(self):
        url="https://bfl.ai/blog/flux-3-1-video"
        d={"candidates":[{"name":"FLUX 3.1 Video","kinds":["announcement"],"status":"מודל או גרסה חדשה","url":url}]}
        msg,n,h=fmt(d,[(STAMP,"עדכון בעברית", "https://newsai.co.il/launch", "NewsAI")],0,False,STAMP-timedelta(days=1),STAMP)
        p,s=self.check_rtl(msg)
        self.assertEqual((n,h),(1,1))
        self.assertIn("\u2068FLUX 3.1 Video\u2069",s)
        self.assertIn("\u206809.12 08:00–10.12 08:00\u2069",s)
        self.assertIn(url,p.links)
    def test_work(self):
        url="https://github.com/4pdara/Tech-web"
        d={"generated_at":STAMP.isoformat(),"active_repos":[{"name":"Tech-web","html_url":url,"commits":[]}]}
        with TemporaryDirectory() as t:
            for msg in render_brief(d,url,Path(t)):
                p,s=self.check_rtl(msg)
                self.assertIn("\u2068Tech-web\u2069",s)
                self.assertIn(url,p.links)
