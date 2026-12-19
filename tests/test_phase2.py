import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call

from csdn_collector.cleaner import ArticleTruncatedError
from csdn_collector.collector import collect_one
from csdn_collector.config import Settings, load_settings, save_settings
from csdn_collector.downloader import Stopped
from csdn_collector.image_helper import image_extension, original_image_url
from csdn_collector.models import SearchItem
from csdn_collector.storage import LocalMarkdownStore

URL = "https://i-blog.csdnimg.cn/p.png?a=a%2Bb&x-oss-process=image/watermark&b=123#pic"
CLEAN = "https://i-blog.csdnimg.cn/p.png?a=a%2Bb&b=123#pic"
PNG = (b"\x89PNG\r\n\x1a\nimage", "image/png")
ITEM = SearchItem("42", "https://blog.csdn.net/user/article/details/42", "标题", "user")


class PhaseTwo(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = LocalMarkdownStore(self.root)
        self.logs = []
        self.d = Mock()
        self.d.get_image_bytes.return_value = PNG
        self.d.get_text.return_value = (
            '<div id="content_views"><p>公开正文</p>'
            f'<img data-src="data:image/gif;base64,AA" data-original="{URL[6:]}" src="placeholder">'
            '</div>'
        )

    def collect(self, **options):
        return collect_one(self.d, self.store, "分类", ITEM, Settings(**options), self.logs.append)

    def test_url_local_and_dedup(self):
        self.assertEqual(original_image_url(URL), CLEAN)
        for host in ["test.example", "csdnimg.cn.example", "notcsdnimg.cn"]:
            third = URL.replace("i-blog.csdnimg.cn", host)
            self.assertEqual(original_image_url(third), third)
        self.d.get_text.return_value = self.d.get_text.return_value.replace(
            "</div>", f'<img src="{URL}"></div>'
        )
        post, path = self.collect()
        self.d.get_image_bytes.assert_called_once_with(CLEAN)
        self.assertEqual(post.markdown_body.count("./assets/42/img_01.png"), 2)
        self.assertEqual((path.parent / "assets/42/img_01.png").read_bytes(), PNG[0])
        self.assertEqual(self.store.single_folder("user", "42"), "分类")
        self.assertIsNone(self.collect())
        self.d.get_text.assert_called_once()
        self.assertEqual(self.collect(overwrite=True)[1], path)

    def test_fallback_and_dead_link(self):
        for failure in (ValueError("HTTP 404"), (b"<html>", "text/html"), (b"not an image", "image/png")):
            self.d.get_image_bytes.reset_mock()
            self.d.get_image_bytes.side_effect = [failure, PNG]
            post, path = self.collect(overwrite=True)
            self.assertEqual(self.d.get_image_bytes.call_args_list, [call(CLEAN), call(URL)])
            self.assertIn("./assets/42/img_01.png", post.markdown_body)
        self.d.get_text.return_value = '<div id="content_views">正文<img src="//other.example/broken.png"></div>'
        self.d.get_image_bytes.side_effect = ValueError("HTTP 404")
        post, path = self.collect(overwrite=True)
        self.assertIn("https://other.example/broken.png", post.markdown_body)
        self.assertIn("警告", self.logs[-1])

    def test_truncated_before_io(self):
        html = self.d.get_text.return_value
        for mask in ('<article class="is-paywall-clipped"></article>',
                     '<div class="hide-article-box">关注博主即可阅读全文</div>',
                     '<div class="hide-article-box">订阅专栏</div>',
                     '<div class="hide-article-box">登录后阅读全文</div>'):
            self.d.get_text.return_value = html + mask
            with self.assertRaises(ArticleTruncatedError):
                self.collect()
        self.d.get_image_bytes.assert_not_called()
        self.assertFalse(list(self.root.iterdir()))

    def test_options_and_yaml(self):
        path = self.root / "config.yaml"
        cfg = Settings(False, False, True, 1, 2, "测试目录")
        save_settings(cfg, path)
        self.assertEqual(load_settings(path), cfg)
        self.assertNotIn("cookie", path.read_text(encoding="utf-8").lower())
        with self.assertRaises(ValueError):
            Settings(min_delay=5, max_delay=4)
        post, md = self.collect(download_images=False)
        self.d.get_image_bytes.assert_not_called()
        self.assertIn(URL, post.markdown_body)
        self.assertFalse((md.parent / "assets").exists())
        self.collect(overwrite=True, strip_watermark=False)
        self.d.get_image_bytes.assert_called_once_with(URL)

    def test_stop_and_rollback(self):
        self.d.get_image_bytes.side_effect = Stopped("停止")
        with self.assertRaises(Stopped):
            self.collect()
        self.assertFalse(list(self.root.iterdir()))
        self.d.get_image_bytes.side_effect = None
        _, md = self.collect()
        image = md.parent / "assets/42/img_01.png"
        self.d.get_image_bytes.return_value = (PNG[0] + b"modified", PNG[1])
        self.store.save = Mock(side_effect=OSError("disk"))
        with self.assertRaises(OSError):
            self.collect(overwrite=True)
        self.assertEqual(image.read_bytes(), PNG[0])
        self.assertFalse(list(md.parent.glob(".images-*")))

    def test_formats(self):
        for sig, ext in [(PNG[0], ".png"), (b"\xff\xd8\xff", ".jpg"), (b"GIF89a", ".gif"),
                         (b"RIFF1234WEBP", ".webp"), (b"<svg></svg>", ".svg")]:
            self.assertEqual(image_extension(sig, "", "https://example.org/a" + ext), ext)


if __name__ == "__main__":
    unittest.main()
