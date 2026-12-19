"""博主与关键词发现、增量巡检和按项目独立计时。"""
import re
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

from .cleaner import SkipArticleError
from .collector import collect_one
from .downloader import Stopped, WafChallengeError
from .kb_db import DuplicateContentError
from .models import SearchItem, parse_csdn_url
from .searcher import search_csdn_blogs

LIST_API = "https://blog.csdn.net/community/home-api/v1/get-business-list"


def normalize_author(value: str) -> str:
    name = value.strip()
    if name.lower().startswith("blog.csdn.net/"):
        name = "https://" + name
    if "://" in name:
        u = urlsplit(name)
        if u.scheme not in ("https", "http") or u.netloc.lower() != "blog.csdn.net":
            raise ValueError("请使用 CSDN 博主主页或文章链接")
        match = re.fullmatch(r"/([\w-]+)(?:/article/details/\d+)?/?", u.path, re.ASCII)
        name = match[1] if match else ""
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", name):
        raise ValueError("博主 ID 格式不正确")
    return name


def _link(raw, username):
    url = str(raw or "").strip()
    if url.startswith("http://blog.csdn.net/"):
        url = "https://" + url[7:]
    parsed = parse_csdn_url(url)
    if parsed and parsed[1].casefold() == username.casefold():
        return parsed
    return None


def parse_rss(xml: str, username: str) -> list[SearchItem]:
    if re.search(r"<!DOCTYPE|<!ENTITY", xml, re.I):
        raise ValueError("RSS 声明不受支持")
    root = ET.fromstring(xml)
    items = {}
    for node in root.iter():
        if node.tag.split("}")[-1] not in ("item", "entry"):
            continue
        fields = {}
        for child in node:
            key = child.tag.split("}")[-1]
            fields[key] = ("".join(child.itertext()).strip() or child.get("href", ""))
        parsed = _link(fields.get("link") or fields.get("guid"), username)
        if not parsed:
            continue
        url, author, aid = parsed
        date = fields.get("pubDate") or fields.get("published") or fields.get("date", "")
        try:
            date = parsedate_to_datetime(date).strftime("%Y-%m-%d %H:%M:%S")
        except (ValueError, TypeError, OverflowError):
            date = date.strip()
        items.setdefault(aid, SearchItem(aid, url, unescape(fields.get("title", "")), author, date))
    return list(items.values())


def discover_author(d, username, limit=20, *, history=False, log=None):
    username = normalize_author(username)
    if not history:
        try:
            items = parse_rss(d.get_text(f"https://blog.csdn.net/{username}/rss/list"), username)
            if items:
                if log:
                    log(f"RSS · {username} 返回 {len(items)} 篇")
                return items[:limit]
        except (WafChallengeError, Stopped):
            raise
        except (ValueError, RuntimeError, ET.ParseError, OSError):
            items = []
        if log:
            log(f"{username} 的 RSS 为空或不可用，改查文章列表首页。")
    found = {}
    page = 1
    while len(found) < limit:
        response = d.get_json(LIST_API, {"page": page, "size": 20, "businessType": "blog", "username": username})
        code = str(response.get("code", 200))
        if code in {"401", "403", "521"}:
            raise WafChallengeError(f"博主接口要求验证（{code}）")
        data = response.get("data")
        if code not in {"0", "200"} or not isinstance(data, (list, dict)):
            raise ValueError("博主文章列表接口不可用")
        rows = data if isinstance(data, list) else data.get("list", data.get("records"))
        if not isinstance(rows, list):
            raise ValueError("未识别博主文章列表格式")
        before = len(found)
        for row in rows:
            if not isinstance(row, dict):
                continue
            aid = str(row.get("articleId") or row.get("id") or "")
            link = row.get("articleUrl") or row.get("url") or f"https://blog.csdn.net/{username}/article/details/{aid}"
            parsed = _link(link, username)
            if not parsed:
                continue
            url, author, aid = parsed
            title = str(row.get("articleTitle") or row.get("title") or "")
            date = str(row.get("postTime") or row.get("createTime") or row.get("publishTime") or "")
            found.setdefault(aid, SearchItem(aid, url, unescape(title), author, date))
            if len(found) >= limit:
                break
        if not history or not rows or len(found) == before:
            break
        if isinstance(data, dict) and str(data.get("total", "")).isdecimal() and page * 20 >= int(data["total"]):
            break
        page += 1
    return list(found.values())


@dataclass(frozen=True)
class WatchItem:
    kind: str
    value: str
    limit: int = 10
    interval_hours: float = 12
    pages: int = 1

    def __post_init__(self):
        if self.kind not in ("author", "keyword") or not isinstance(self.value, str) or not self.value.strip():
            raise ValueError("请输入有效的监控内容")
        name = normalize_author(self.value) if self.kind == "author" else self.value.strip()
        object.__setattr__(self, "value", name)
        if type(self.limit) is not int or not 1 <= self.limit <= 100:
            raise ValueError("每次上限必须为 1 到 100 的整数")
        if type(self.pages) is not int or not 1 <= self.pages <= 20:
            raise ValueError("关键词页数必须为 1 到 20 的整数")
        if type(self.interval_hours) not in (float, int) or not 0 < self.interval_hours <= 8760:
            raise ValueError("请输入大于 0 且不超过 8760 的小时间隔")


class Schedule:
    """GUI 主线程维护时钟，网络工作只交给一个串行后台线程。"""

    def __init__(self):
        self.times = {}

    def configure(self, items, enabled, now=None):
        now = now or datetime.now()
        self.times = {item: self.times.get(item, now) for item in items} if enabled else {}

    def due(self, now=None):
        now = now or datetime.now()
        return [item for item, when in self.times.items() if when <= now]

    def completed(self, items, now=None):
        now = now or datetime.now()
        for item in items:
            if item in self.times:
                self.times[item] = now + timedelta(hours=item.interval_hours)

    def pause(self):
        self.times.clear()


def patrol(d, kb, store, items, settings, log, saved):
    options = replace(settings, overwrite=False)
    seen = set()
    for watch in items:
        d.check_stop()
        log(f"巡检 · {watch.value} · 上限 {watch.limit}")
        try:
            if watch.kind == "author":
                found = discover_author(d, watch.value, watch.limit, log=log)
            else:
                found = search_csdn_blogs(d, watch.value, watch.limit, "new", max_pages=watch.pages)
        except (Stopped, WafChallengeError):
            raise
        except (ValueError, RuntimeError, OSError) as exc:
            log(f"巡检失败 · {watch.value} · {exc}")
            continue
        added = 0
        for item in found:
            d.check_stop()
            if item.article_id in seen or kb.contains(item.article_id):
                continue
            seen.add(item.article_id)
            try:
                result = collect_one(d, store, watch.value, item, options, log, kb=kb)
                if result:
                    post, path = result
                    added += 1
                    saved()
                    log(f"新增 · {post.title} · {path}")
            except (Stopped, WafChallengeError):
                raise
            except (SkipArticleError, DuplicateContentError, OSError, ValueError, RuntimeError) as exc:
                log(f"未保存 · {item.title} · {exc}")
        log(f"{watch.value} · 检查 {len(found)} 篇，新增 {added} 篇")
