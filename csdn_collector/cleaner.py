import json
import re
from uuid import uuid4

from bs4 import BeautifulSoup, Tag
from markdownify import markdownify

from .models import CleanedPost, SearchItem, parse_csdn_url


class SkipArticleError(Exception):
    """文章未解锁或正文为空。"""


def _text(node: Tag | None) -> str:
    return node.get_text(" ", strip=True) if node else ""


def _markdown(content: Tag) -> str:
    for node in content.select("ul.pre-numbering, div.hljs-button, script, style, svg"):
        node.decompose()
    if not _text(content) and not content.select_one("img[src]"):
        raise SkipArticleError("空正文")

    prefix = "CSDN" + uuid4().hex
    replacements = {}

    def protect(node: Tag, value: str, block: bool) -> None:
        token = f"{prefix}{len(replacements)}TOKEN"
        replacements[token] = value
        if block:
            wrapper = BeautifulSoup("", "html.parser").new_tag("div")
            wrapper.string = token
            node.replace_with(wrapper)
        else:
            node.replace_with(token)

    for node in content.select("pre"):
        for br in node.select("br"):
            br.replace_with("\n")
        code = node.get_text().strip("\n")
        if not code.strip():
            node.decompose()
            continue
        source = node.find("code") or node
        classes = " ".join(source.get("class", []))
        language = re.search(r"\b(?:language|lang)-([\w+#.-]+)", classes)
        lang = language.group(1) if language else ""
        width = max([2] + [len(run) for run in re.findall(r"`+", code)]) + 1
        fence = "`" * width
        protect(node, f"{fence}{lang}\n{code}\n{fence}", True)

    for selector, delimiter in ((".katex-display", "$$"), (".katex", "$")):
        for node in content.select(selector):
            annotation = node.select_one('annotation[encoding="application/x-tex"]')
            if annotation and (tex := annotation.get_text().strip()):
                protect(node, f"{delimiter}{tex}{delimiter}", delimiter == "$$")

    body = markdownify(str(content), heading_style="ATX", bs4_options="html.parser",
                       keep_inline_images_in=["td", "th", "a", "h1", "h2", "h3", "h4", "h5", "h6"])
    body = re.sub(r"\n(?:[ \t]*\n)+", "\n\n", body).strip()
    for token, value in replacements.items():
        body = body.replace(token, value)
    if not body:
        raise SkipArticleError("空正文")
    return body


class ArticleTruncatedError(SkipArticleError):
    def __init__(self, reason_code: str, message: str):
        self.reason_code = reason_code
        super().__init__(message)


def check_truncation(soup: BeautifulSoup) -> None:
    def visible(node):
        return not any(el.has_attr("hidden") or re.search(r"display\s*:\s*none\b", el.get("style", ""), re.I)
                       for el in [node, *node.parents] if isinstance(el, Tag))

    boxes = [box for box in soup.select(".hide-article-box") if visible(box)]
    clipped = soup.select_one(".is-paywall-clipped")
    if not boxes and not clipped:
        return
    text = re.sub(r"\s+", "", "".join(_text(box) for box in boxes))
    if re.search(r"关注(?:博主|作者)?(?:后|即可|才可|可)?(?:查看|阅读)(?:全文|全部)", text):
        raise ArticleTruncatedError("FOLLOW_REQUIRED", "需在浏览器关注博主后重新采集")
    if re.search(r"VIP|订阅专栏|付费专栏|付费阅读", text, re.I) or any(
        box.select_one(".vip-mask, .pay-mask, .article-vip-box") for box in boxes
    ):
        raise ArticleTruncatedError("VIP_PAYWALL", "VIP 或付费专栏受限")
    if re.search(r"登录(?:后|即可|可)?(?:查看|阅读)(?:全文|全部)", text):
        raise ArticleTruncatedError("LOGIN_REQUIRED", "需要先在浏览器登录 CSDN")
    raise ArticleTruncatedError("CLIPPED_UNKNOWN", "存在正文截断标记或未隐藏的阅读遮罩")


def _schema(soup: BeautifulSoup) -> dict:
    records = []
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            obj = json.loads(script.string or "")
        except ValueError:
            continue
        nodes = obj[:] if isinstance(obj, list) else [obj]
        for node in nodes:
            if not isinstance(node, dict):
                continue
            graph = node.get("@graph")
            if isinstance(graph, list):
                nodes.extend(graph)
            if "headline" in node or re.search("Article|BlogPosting", str(node.get("@type", "")), re.I):
                records.append(node)
    return next((r for r in records if r.get("headline")), records[0] if records else {})


def _string(value) -> str:
    if isinstance(value, list):
        return next((s for item in value if (s := _string(item))), "")
    if isinstance(value, dict):
        return _string(value.get("name"))
    return value.strip() if isinstance(value, str) else ""


def _date(*sources) -> str:
    for source in sources:
        match = re.search(r"\d{4}[-年/]\d{1,2}[-月/]\d{1,2}(?:[日\sT]+\d{1,2}:\d{2}(?::\d{2})?)?", _string(source))
        if match:
            return re.sub(r"[日\sT]+", " ", re.sub("[年月/]", "-", match[0]))
    return ""


def _tags(raw, title: str) -> list[str]:
    if isinstance(raw, str):
        raw = re.split(r"[,，;；、]", raw)
    if not isinstance(raw, list):
        return []
    tags = [_string(t).strip(" #") for t in raw]
    return list(dict.fromkeys(t for t in tags if t and t.casefold() != title.casefold()))


def clean_csdn_html(
    html: str, url: str, fallback_item: SearchItem | None = None, *, prepare_images=None
) -> CleanedPost:
    parsed = parse_csdn_url(url)
    if not parsed:
        raise ValueError("无效的 CSDN 博客链接")
    clean_url, author_id, article_id = parsed
    soup = BeautifulSoup(html, "html.parser")
    check_truncation(soup)
    content = soup.select_one("#content_views")
    if content is None:
        raise SkipArticleError("未找到正文 #content_views")
    fallback = fallback_item
    if not fallback or fallback.article_id != article_id:
        fallback = SearchItem(article_id, clean_url, "", author_id)
    data = _schema(soup)

    def meta(key):
        node = soup.select_one(f'meta[property="{key}" i], meta[name="{key}" i]')
        return _string(node.get("content")) if node else ""

    def first(*selectors):
        return next((s for sel in selectors if (s := _text(soup.select_one(sel)))), "")

    title = (_string(data.get("headline")) or meta("og:title") or first("#articleContentId", "h1.title-article", "title")
             or fallback.title or article_id)
    title = re.sub(r"\s*[-_|–—]\s*CSDN博客\s*$", "", title, flags=re.I).strip() or article_id
    author = (_string(data.get("author")) or meta("author") or first(
        ".follow-nickName", ".profile-name", ".user-info a.name", "#uid", ".article-info-box .user-name"
    ) or fallback.author_name or author_id)
    published = _date(
        data.get("datePublished"), data.get("pubDate"), meta("article:published_time"),
        meta("datePublished"), meta("pubDate"), first(".bar-content .time"), first("span.time"),
        first(".up-time"), first(".bar-content"), fallback.published_at
    )
    tags = _tags(data.get("keywords"), title)
    for selector in (".tags-box-artic a.tag-link", ".artic-tag-box a.tag-link", ".blog-tags-box a.tag-link",
                     'a[data-report-click*="tag"]', "a.tag-link"):
        if not tags:
            tags = _tags([_text(a) for a in soup.select(selector)], title)
    tags = tags or _tags(meta("keywords"), title) or _tags(fallback.tags, title)
    for hidden in content.select(".hide-article-box"):
        hidden.decompose()
    if prepare_images is not None:
        prepare_images(content)
    return CleanedPost(article_id, clean_url, title, author_id, author, published, tags, _markdown(content))
