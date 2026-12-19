"""只解析用户主动粘贴的文本，绝不执行其中的命令。"""
import json
import re
import shlex
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from .models import BrowserSession

BASE_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
SESSION_PATH = BASE_DIR / "session.json"
TEST_URL = "https://blog.csdn.net/weixin_48293680/article/details/144751403"
_NAMES = {"user-agent": "User-Agent", "accept-language": "Accept-Language", "cookie": "Cookie"}
_PS_STRING = r"""(?:"(?:`.|[^"`])*"|'(?:''|[^'])*')"""


def _put(fields: dict, key: str, value: str) -> None:
    name = key.strip().lower()
    if name not in _NAMES and not re.fullmatch(r"sec-ch-ua(?:-[a-z0-9-]+)?", name):
        return
    if re.search(r"[\x00-\x1f\x7f]", value):
        raise ValueError("请求头含控制字符，请重新复制")
    if value.strip():
        fields[_NAMES.get(name, name)] = value.strip()


def _source(url: str) -> None:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc.lower() not in {"blog.csdn.net", "blog.csdn.net:443"}:
        raise ValueError("仅接受来自 https://blog.csdn.net 的文章请求")


def _curl(text: str, fields: dict) -> None:
    # DevTools 的 cmd 导出先由 cmd 消耗一层脱字符，再由 argv 解析引号。
    if re.search(r'\^\r?\n|\^"|(?:^|\s)curl(?:\.exe)?\s+"https:', text, re.I) and not re.match(
        r"(?i)curl(?:\.exe)?\s+'", text
    ):
        text = re.sub(r"\^(\r?\n|.)", lambda m: "" if m[1].endswith("\n") else m[1], text)
    text = re.sub(r"\\\r?\n", "", text)
    args = iter(shlex.split(text)[1:])
    seen_url = False
    cookies = []
    for arg in args:
        opt, sep, value = arg.partition("=")
        if opt in ("-H", "--header", "-b", "--cookie", "-A", "--user-agent", "--url"):
            if not sep:
                value = next(args, "")
            if opt in ("-H", "--header"):
                key, _, val = value.partition(":")
                _put(fields, key, val)
            elif opt in ("-A", "--user-agent"):
                _put(fields, "User-Agent", value)
            elif opt == "--url":
                _source(value)
                seen_url = True
            else:
                cookies.append(value)
        elif arg.lower().startswith(("https://", "http://")):
            _source(arg)
            seen_url = True
    if not seen_url:
        raise ValueError("请复制完整的 CSDN 文章请求")
    if cookies:
        _put(fields, "Cookie", "; ".join(cookies))


def _unquote(value: str) -> str:
    if value.startswith("'"):
        return value[1:-1].replace("''", "'")
    return re.sub(r"`(.)", r"\1", value[1:-1])


def _powershell(text: str, fields: dict) -> None:
    text = re.sub(r"`\r?\n", "", text)
    uri = re.search(rf"(?i)-Uri\s+({_PS_STRING}|\S+)", text)
    if not uri:
        raise ValueError("请复制含 -Uri 的完整 PowerShell 请求")
    _source(_unquote(uri[1]) if uri[1][0] in "\"'" else uri[1])
    for match in re.finditer(rf"(?i)(?:\.UserAgent\s*=|-UserAgent\s+)\s*({_PS_STRING})", text):
        _put(fields, "User-Agent", _unquote(match[1]))
    for match in re.finditer(rf"({_PS_STRING}|[\w-]+)\s*=\s*({_PS_STRING})", text):
        key = _unquote(match[1]) if match[1][0] in "\"'" else match[1]
        _put(fields, key, _unquote(match[2]))
    pairs = []
    pattern = rf"(?i)(?:System\.)?Net\.Cookie(?:\]::new)?\s*\(\s*({_PS_STRING})\s*,\s*({_PS_STRING})"
    for match in re.finditer(pattern, text):
        pairs.append(f"{_unquote(match[1])}={_unquote(match[2])}")
    if pairs:
        _put(fields, "Cookie", "; ".join(pairs))


def _session(fields: dict) -> BrowserSession:
    cookie = fields.pop("Cookie", "").strip().rstrip(";")
    if not cookie or any(not re.fullmatch(r"[^=;\s:,]+=[^;\r\n]*", p.strip()) for p in cookie.split(";")):
        raise ValueError("未识别到有效 Cookie，请复制文章主请求，或粘贴完整 Cookie")
    return BrowserSession(cookie, fields)


def parse_session(text: str) -> BrowserSession:
    text = text.strip().lstrip("\ufeff")
    if not text or len(text) > 262144:
        raise ValueError("剪贴板为空或内容过长")
    fields = {}
    if re.match(r"(?i)^curl(?:\.exe)?\s+", text):
        _curl(text, fields)
    elif re.search(r"(?im)^\s*(?:Invoke-WebRequest|Invoke-RestMethod|iwr)\s", text):
        _powershell(text, fields)
    elif re.match(r"(?i)^(?:cookie|user-agent|sec-ch-ua[\w-]*|accept-language):", text):
        for line in text.splitlines():
            key, _, value = line.partition(":")
            _put(fields, key, value)
    else:
        _put(fields, "Cookie", text)
    return _session(fields)


def save_session(session: BrowserSession, path: Path = SESSION_PATH) -> None:
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            json.dump(asdict(session), stream, ensure_ascii=False, indent=2)
        except Exception:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def load_session(path: Path = SESSION_PATH) -> BrowserSession | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        fields = {}
        for key, val in data["headers"].items():
            _put(fields, key, val)
        _put(fields, "Cookie", data["cookie"])
        return _session(fields)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("会话文件无效，请重新导入") from exc
