import random
import re
from threading import Event
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from curl_cffi import requests
from curl_cffi.requests.exceptions import RequestException

from .models import BrowserSession, parse_csdn_url
from .session_importer import load_session


class WafChallengeError(RuntimeError):
    """用户需要在自己的浏览器里检查访问状态。"""


class Stopped(Exception):
    """任务已由用户停止。"""


def check_page(html: str, article: bool = True) -> None:
    soup = BeautifulSoup(html, "html.parser")
    if article and soup.select_one("#content_views") is not None:
        return
    title = soup.title.get_text(strip=True) if soup.title else ""
    text = soup.get_text(" ", strip=True)
    if (re.search(r"安全验证|滑动验证|人机验证|访问验证|请完成验证|访问异常|访问过于频繁|"
                  r"Security Verification|verify you are human|captcha|403 Forbidden|访问受限", text, re.I)
            or re.search(r"验证|Just a moment|Access Denied|登录|^WAF$|安全检查", title, re.I)
            or soup.select_one("#captcha, .captcha, [id*='nc_captcha'], iframe[src*='captcha']")
            or (not text and soup.script)):
        raise WafChallengeError("遇到访问验证页，任务已暂停")


class Downloader:
    def __init__(self, min_delay: float = 1.5, max_delay: float = 3.0, cookie: str = "",
                 *, browser: BrowserSession | None = None, stop: Event | None = None):
        if not 0 <= min_delay <= max_delay:
            raise ValueError("延迟范围无效")
        if "\r" in cookie or "\n" in cookie:
            raise ValueError("Cookie 不可包含换行符")
        self.min_delay, self.max_delay = min_delay, max_delay
        self.stop = stop or Event()
        self.browser = BrowserSession(cookie) if cookie else (browser or load_session())
        self.session = requests.Session(impersonate="chrome124")

    def close(self) -> None:
        self.session.close()

    def check_stop(self) -> None:
        if self.stop.is_set():
            raise Stopped("任务已停止")

    def _get(self, url: str, params: dict | None = None):
        parts = urlsplit(url)
        article = parse_csdn_url(url) is not None
        if not article and url != "https://so.csdn.net/api/v3/search":
            raise ValueError("只允许查询 CSDN 搜索接口或标准博客文章")
        headers = {"Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6"}
        synced = False
        if self.browser:
            headers.update(self.browser.headers)
            synced = "User-Agent" in headers or any(k.startswith("sec-ch-ua") for k in headers)
            if article and parts.netloc.lower() == "blog.csdn.net":
                headers["Cookie"] = self.browser.cookie
        for attempt in range(4):
            delay = random.uniform(self.min_delay, self.max_delay)
            if self.stop.wait(delay + (2 ** (attempt - 1) if attempt else 0)):
                raise Stopped("任务已停止")
            try:
                response = self.session.get(
                    url, params=params, headers=headers, default_headers=not synced,
                    timeout=20, allow_redirects=False
                )
            except RequestException as exc:
                self.check_stop()
                if attempt == 3:
                    raise RuntimeError("网络连接失败，请检查网络和系统时间") from exc
                continue
            self.check_stop()
            status = response.status_code
            if status in {401, 403, 521}:
                raise WafChallengeError(f"访问验证或会话失效 (HTTP {status})")
            if 300 <= status < 400 and re.search(r"login|port\.csdn|captcha|verify", response.headers.get("Location", ""), re.I):
                raise WafChallengeError("站点要求登录或验证")
            if status == 200:
                if article or response.text.lstrip().startswith("<"):
                    check_page(response.text, article)
                return response
            if status not in {408, 500, 502, 503, 504} or attempt == 3:
                raise RuntimeError(f"HTTP {status}，请求未成功")
        raise RuntimeError("下载失败")

    def get_text(self, url: str) -> str:
        return self._get(url).text

    def get_json(self, url: str, params: dict) -> dict:
        response = self._get(url, params)
        try:
            data = response.json()
        except ValueError as exc:
            raise ValueError("搜索接口未返回 JSON") from exc
        if not isinstance(data, dict):
            raise ValueError("搜索响应格式异常")
        return data
