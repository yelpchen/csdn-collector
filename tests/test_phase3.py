import hashlib
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock
from urllib.parse import unquote

from csdn_collector.collector import collect_one
from csdn_collector.config import Settings, load_settings, save_settings
from csdn_collector.downloader import Downloader, WafChallengeError
from csdn_collector.kb_db import DuplicateContentError, KnowledgeBase, hamming_distance, simhash64, tokenize
from csdn_collector.models import BrowserSession, SearchItem
from csdn_collector.monitor import Schedule, WatchItem, discover_author, normalize_author, parse_rss, patrol
from csdn_collector.storage import LocalMarkdownStore


def link(i):
    return f"https://blog.csdn.net/qq_41803278/article/details/{i}"


def item(i):
    return SearchItem(str(i), link(i), f"博文 {i}", "qq_41803278")


RSS = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
<item><title><![CDATA[脑电 & Git]]></title><link>{link(42)}?spm=123</link>
<pubDate>Wed, 01 Apr 2026 09:30:00 +0800</pubDate></item>
<item><link>{link(42)}</link></item>
<item><link>https://not-csdn.example/abc</link></item>
</channel></rss>"""


class PhaseThree(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = self.home / "output"
        self.store = LocalMarkdownStore(self.root)
        self.kb = KnowledgeBase(self.root, self.home / "kb.db")
        self.addCleanup(self.kb.close)
        self.path = self.root / "实验 记录" / "42_电极 (一).md"
        self.path.parent.mkdir(parents=True)
        self.text = "脑电信号通过电极采集，滤波后使用 GitHub 记录版本。"
        self.path.write_text(f"---\ntitle: 测试笔记\nauthor: 研究者\narticle_id: '42'\n"
                             f"published_at: 2026-04-01\nurl: {link(42)}\ntags: [实验]\n---\n{self.text}", encoding="utf-8")

    def test_simhash(self):
        digest = hashlib.md5("电极".encode(), usedforsecurity=False).digest()
        self.assertEqual(simhash64("电极"), int.from_bytes(digest[:8], "big"))
        self.assertEqual(simhash64("Hello Git"), simhash64("hello git"))
        self.assertEqual(hamming_distance(0, (1 << 63) + 3), 3)
        self.kb.sync_from_output_dir()
        self.kb.check_duplicate("42", self.text)
        self.kb.db.execute("UPDATE articles SET fingerprint=?", (f"{simhash64(self.text) ^ 7:016x}",))
        self.kb.check_duplicate("43", self.text, 2)
        with self.assertRaisesRegex(DuplicateContentError, "测试笔记"):
            self.kb.check_duplicate("43", self.text, 3)

    def test_duplicate_before_image_or_write(self):
        self.kb.sync_from_output_dir()
        d = Mock()
        d.get_text.return_value = f'<div id="content_views">{self.text}<img src="https://example.org/1.jpg"></div>'
        with self.assertRaises(DuplicateContentError):
            collect_one(d, self.store, "分类", item(43), Settings(), print, kb=self.kb)
        d.get_image_bytes.assert_not_called()
        self.assertFalse((self.root / "分类").exists())
        collect_one(d, self.store, "分类", item(43), Settings(overwrite=True, download_images=False), print, kb=self.kb)
        self.assertTrue(self.kb.contains("43"))
        self.assertEqual(self.kb.stats()[0], 2)

    def test_fts_like_and_highlight(self):
        self.kb.sync_from_output_dir()
        self.assertEqual(self.kb.db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        self.assertEqual(tokenize("中文Git123"), "中 文 git123")
        self.assertEqual(self.kb.db.execute("SELECT count(*) FROM articles_fts WHERE articles_fts MATCH ?",
                                            ('"电 极"',)).fetchone()[0], 1)
        for word in ["电", "电极", "滤波", "脑电信号", "Git", "ithu", "实验", "研究者"]:
            rows = self.kb.search(word)
            self.assertEqual([r["article_id"] for r in rows], ["42"])
            self.assertIn("【" + word.lower() + "】", rows[0]["snippet"].lower())
        for special in ["%", "_", '"*', "OR NOT"]:
            self.assertEqual(self.kb.search(special), [])

    def test_sync_edits_deletes_and_index(self):
        self.assertEqual(self.kb.sync_from_output_dir(), 1)
        self.assertEqual(self.kb.sync_from_output_dir(), 0)
        self.assertEqual(self.kb.stats()[:2], (1, 1))
        index = self.root / "INDEX.md"
        text = unquote(index.read_text(encoding="utf-8"))
        self.assertIn("实验 记录/42_电极 (一).md", text)
        self.assertIn("研究者", text)
        self.assertIn("2026-04-01", text)
        self.path.write_text("修改后的文字", encoding="utf-8")
        self.kb.sync_from_output_dir()
        self.assertFalse(self.kb.search("滤波"))
        self.assertEqual(len(self.kb.search("修改")), 1)
        self.path.unlink()
        self.kb.sync_from_output_dir()
        self.assertEqual(self.kb.stats(), (0, 0, 0))
        self.assertEqual(self.kb.db.execute("SELECT count(*) FROM articles_fts").fetchone()[0], 0)

    def test_rss_and_author(self):
        for value in ("qq_41803278", "https://blog.csdn.net/qq_41803278/", link(42) + "?spm=1"):
            self.assertEqual(normalize_author(value), "qq_41803278")
        with self.assertRaises(ValueError):
            normalize_author("https://example.org/qq_41803278")
        result = parse_rss(RSS, "qq_41803278")
        self.assertEqual(len(result), 1)
        self.assertEqual((result[0].url, result[0].title, result[0].published_at),
                         (link(42), "脑电 & Git", "2026-04-01 09:30:00"))
        d = Mock()
        d.get_text.return_value = RSS
        self.assertEqual(discover_author(d, link(42)), result)
        d.get_json.assert_not_called()

    def test_rss_fallback_history_and_block(self):
        d = Mock()
        d.get_text.return_value = "<rss/>"
        def page(url, params):
            start = (params["page"] - 1) * 20
            return {"code": 200, "data": {"list": [{"articleId": i, "title": f"第{i}篇"}
                                                  for i in range(start + 1, start + 21)]}}
        d.get_json.side_effect = page
        self.assertEqual(len(discover_author(d, link(1), 50)), 20)
        self.assertEqual(len(discover_author(d, link(1), 25, history=True)), 25)
        self.assertEqual(d.get_json.call_args.args[1]["page"], 2)
        d.get_json.reset_mock()
        d.get_text.side_effect = WafChallengeError("521")
        with self.assertRaises(WafChallengeError):
            discover_author(d, link(42))
        d.get_json.assert_not_called()

    def test_rss_redirect_limited_to_owner(self):
        d = Downloader(0, 0, browser=BrowserSession("a=test", {"User-Agent": "TestBrowser"}))
        self.addCleanup(d.close)
        source = "https://blog.csdn.net/qq_41803278/rss/list"
        target = "https://rss.csdn.net/qq_41803278/rss/map"
        d.session.get = Mock(side_effect=[Mock(status_code=301, headers={"Location": target}),
                                          Mock(status_code=200, text=RSS)])
        self.assertEqual(d.get_text(source), RSS)
        first, second = d.session.get.call_args_list
        self.assertEqual(first.kwargs["headers"]["Cookie"], "a=test")
        self.assertEqual(second.args[0], target)
        self.assertNotIn("Cookie", second.kwargs["headers"])
        self.assertEqual(second.kwargs["headers"]["User-Agent"], "TestBrowser")
        for url in (target.replace("qq_41803278", "someone"), target.replace("rss.csdn.net", "other.example")):
            d.session.get = Mock(return_value=Mock(status_code=301, headers={"Location": url}))
            with self.assertRaises(RuntimeError):
                d.get_text(source)
            self.assertEqual(d.session.get.call_count, 1)

    def test_incremental_schedule_and_config(self):
        a = WatchItem("author", link(42), 5, 1)
        b = WatchItem("keyword", "脑电信号", 5, 3, 2)
        settings = Settings(monitor_enabled=True, watch_items=(a, b), overwrite=True)
        path = self.home / "config.yaml"
        save_settings(settings, path)
        self.assertEqual(load_settings(path), settings)
        clock = Schedule()
        now = datetime(2026, 1, 1)
        clock.configure([a, b], True, now)
        self.assertEqual(clock.due(now), [a, b])
        clock.completed([a, b], now)
        self.assertEqual(clock.due(now + timedelta(hours=1)), [a])
        clock.pause()
        self.assertFalse(clock.due(now + timedelta(days=1)))
        self.kb.sync_from_output_dir()
        d = Mock()
        d.get_text.return_value = RSS
        d.get_json.return_value = {"result_vos": [{"url": link(42)}]}
        saved = Mock()
        patrol(d, self.kb, self.store, [a, b], settings, Mock(), saved)
        saved.assert_not_called()
        d.get_text.assert_called_once_with("https://blog.csdn.net/qq_41803278/rss/list")
        self.assertEqual(d.get_json.call_count, 2)
        self.assertEqual(d.get_json.call_args.args[1]["s"], "new")
        d.get_text.side_effect = WafChallengeError("521")
        d.get_json.reset_mock()
        with self.assertRaises(WafChallengeError):
            patrol(d, self.kb, self.store, [a, b], settings, Mock(), saved)
        d.get_json.assert_not_called()


if __name__ == "__main__":
    unittest.main()
