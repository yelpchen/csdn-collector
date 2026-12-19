"""只处理已通过正文权限检查的图片，先暂存，随 Markdown 一起提交。"""
import re
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote_plus, urljoin, urlsplit, urlunsplit

from bs4 import Tag

from .downloader import Stopped


def original_image_url(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().rstrip(".")
    if not (host == "csdnimg.cn" or host.endswith(".csdnimg.cn")):
        return url
    # 保留其余查询参数的顺序、重复项和签名的原始编码。
    fields = parts.query.split("&")
    kept = [s for s in fields if unquote_plus(s.partition("=")[0]).lower() != "x-oss-process"]
    if len(fields) == len(kept):
        return url
    return urlunsplit(parts._replace(query="&".join(kept)))


def image_extension(data: bytes, mime: str, url: str) -> str:
    mime = mime.lower().split(";")[0].strip()
    if mime and not mime.startswith("image/") and mime != "application/octet-stream":
        raise ValueError("返回的内容不是图片")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp"
    if mime == "image/svg+xml" or urlsplit(url).path.lower().endswith(".svg"):
        if re.search(rb"<svg(?:\s|>)", data[:4096], re.I) and not re.search(
            rb"<(?:script|html|foreignObject)\b|\bon[a-z]+\s*=|javascript:", data, re.I
        ):
            return ".svg"
    raise ValueError("不支持或无效的图片格式")


def image_source(img: Tag, page_url: str) -> str:
    for key in ("data-src", "data-original", "src"):
        src = str(img.get(key) or "").strip()
        if not src or src.lower().startswith(("data:", "blob:", "javascript:", "#")):
            continue
        url = "https:" + src if src.startswith("//") else urljoin(page_url, src)
        if urlsplit(url).scheme in ("http", "https"):
            return url
    return ""


class ImageBatch:
    def __init__(self, downloader, folder: Path, item, settings, log):
        self.d = downloader
        self.folder = folder
        self.item = item
        self.settings = settings
        self.log = log
        self.relative = Path("assets") / item.article_id
        self.destination = folder / self.relative
        self.temp = None
        self.files = []
        self.cache = {}

    def close(self):
        if self.temp is not None:
            self.temp.cleanup()

    def _stage(self, name, data):
        if self.temp is None:
            self.folder.mkdir(parents=True, exist_ok=True)
            self.temp = TemporaryDirectory(prefix=".images-", dir=self.folder)
        path = Path(self.temp.name) / name
        path.write_bytes(data)
        self.files.append(path)
        return "./" + (self.relative / name).as_posix()

    def _download(self, url: str) -> str:
        preferred = original_image_url(url) if self.settings.strip_watermark else url
        for address in dict.fromkeys((preferred, url)):
            self.d.check_stop()
            try:
                data, mime = self.d.get_image_bytes(address)
                ext = image_extension(data, mime, address)
            except Stopped:
                raise
            except (OSError, RuntimeError, ValueError):
                if address == url:
                    raise
                self.log("原图不可用，回退至文章图片地址。")
                continue
            self.d.check_stop()
            return self._stage(f"img_{len(self.files) + 1:02d}{ext}", data)
        raise ValueError("无可用图片")

    def prepare(self, content: Tag):
        nodes = content.select("img")
        for index, img in enumerate(nodes, 1):
            self.d.check_stop()
            try:
                url = image_source(img, self.item.url)
            except ValueError:
                self.log(f"警告 · 图片 {index} 地址异常，保留原链接。")
                continue
            if not url:
                if str(img.get("src", "")).lower().startswith("data:") or not img.get("src"):
                    img.decompose()
                continue
            if url not in self.cache:
                target = url
                if self.settings.download_images:
                    try:
                        target = self._download(url)
                        self.log(f"图片 {index}/{len(nodes)} · 已暂存 {target}")
                    except Stopped:
                        raise
                    except Exception as exc:
                        self.d.check_stop()
                        reason = str(exc) if type(exc) is ValueError else type(exc).__name__
                        self.log(f"警告 · 图片 {index}（{urlsplit(url).hostname}）{reason}，保留远程链接。")
                self.cache[url] = target
            img["src"] = self.cache[url]
            for attr in ("data-src", "data-original", "data-srcset", "srcset", "loading", "data-lazy-src", "sizes"):
                img.attrs.pop(attr, None)

    @contextmanager
    def publish(self):
        """发生停止、磁盘错误或 Markdown 写入失败时还原原有图片。"""
        changed = []
        try:
            if self.files:
                if not self.destination.resolve().is_relative_to(self.folder.resolve()):
                    raise OSError("图片路径不在文章目录中")
                self.destination.mkdir(parents=True, exist_ok=True)
                for staged in self.files:
                    self.d.check_stop()
                    target = self.destination / staged.name
                    old = None
                    if target.exists():
                        old = staged.with_suffix(".bak")
                        shutil.copy2(target, old)
                    staged.replace(target)
                    changed.append((target, old))
            self.d.check_stop()
            yield
        except BaseException:
            for target, old in reversed(changed):
                if old:
                    old.replace(target)
                else:
                    target.unlink(missing_ok=True)
            raise
