import re
from dataclasses import dataclass, field


@dataclass(repr=False)
class BrowserSession:
    cookie: str
    headers: dict[str, str] = field(default_factory=dict)


@dataclass
class UiMessage:
    kind: str
    value: object = None

_ARTICLE = re.compile(
    r"https://blog\.csdn\.net/([a-z0-9_-]+)/article/details/([0-9]+)/?(?:[?#].*)?",
    re.IGNORECASE | re.ASCII,
)


def parse_csdn_url(url: str) -> tuple[str, str, str] | None:
    match = _ARTICLE.fullmatch(url.strip())
    if not match:
        return None
    author, article_id = match.groups()
    canonical = f"https://blog.csdn.net/{author}/article/details/{article_id}"
    return canonical, author, article_id


@dataclass
class SearchItem:
    article_id: str
    url: str
    title: str
    author_id: str
    published_at: str = ""
    views: int = 0
    likes: int = 0
    author_name: str = ""
    tags: list[str] = field(default_factory=list)


@dataclass
class CleanedPost:
    article_id: str
    url: str
    title: str
    author_id: str
    author_name: str
    published_at: str
    tags: list[str]
    markdown_body: str
