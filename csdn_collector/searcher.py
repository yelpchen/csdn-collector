import re
from html import unescape

from .downloader import Downloader
from .models import SearchItem, parse_csdn_url

SEARCH_URL = "https://so.csdn.net/api/v3/search"


def _count(value) -> int:
    text = str(value).replace(",", "").strip()
    return int(text) if text.isdecimal() else 0


def search_csdn_blogs(
    downloader: Downloader, keyword: str, limit: int = 10, sort: str = "0",
    *, max_pages: int | None = None
) -> list[SearchItem]:
    if not keyword.strip() or sort not in {"0", "new"}:
        raise ValueError("关键词不得为空，排序必须为 0 或 new")
    items = {}
    page = 1
    seen_pages = set()
    while len(items) < limit and (max_pages is None or page <= max_pages):
        data = downloader.get_json(
            SEARCH_URL, {"q": keyword.strip(), "t": "blog", "p": page, "s": sort}
        )
        rows = data.get("result_vos")
        if not isinstance(rows, list):
            raise ValueError("搜索响应缺少有效的 result_vos 列表")
        if not rows:
            break
        links = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            link = str(row.get("url") or row.get("url_location") or "")
            links.append(link.split("?")[0])
            parsed = parse_csdn_url(link)
            if not parsed:
                continue
            url, author, article_id = parsed
            if article_id in items:
                continue
            title = re.sub(r"</?em\b[^>]*>", "", str(row.get("title") or ""), flags=re.I)
            items[article_id] = SearchItem(
                article_id, url, unescape(title).strip(), author,
                str(row.get("created_at") or row.get("create_time_str") or ""),
                _count(row.get("view_num") or row.get("view") or row.get("viewcount")),
                _count(row.get("digg") or row.get("diggcount")),
                str(row.get("nickname") or ""),
                [str(tag) for tag in row["search_tag"]] if isinstance(row.get("search_tag"), list) else [],
            )
            if len(items) == limit:
                break
        pages = _count(data.get("total_page"))
        key = tuple(links)
        if (pages and page >= pages) or (not pages and key in seen_pages):
            break
        seen_pages.add(key)
        page += 1
    return list(items.values())
