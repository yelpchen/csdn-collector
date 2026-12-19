import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from .models import CleanedPost


def _safe_name(value: str, limit: int) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")
    if re.match(r"^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]) *(?:\.|$)", name, re.I):
        name = "_" + name
    name = name.encode("utf-16-le")[:limit * 2].decode("utf-16-le", errors="ignore")
    return name.rstrip(" .") or "untitled"


class LocalMarkdownStore:
    def __init__(self, base_dir: Path):
        self.base_dir = Path(base_dir).resolve()

    def _folder(self, folder_name: str, article_id: str) -> Path:
        if not re.fullmatch(r"[0-9]+", article_id):
            raise ValueError("文章 ID 必须为数字")
        return self.base_dir / _safe_name(folder_name, 60)

    def exists(self, folder_name: str, article_id: str) -> bool:
        folder = self._folder(folder_name, article_id)
        return any(path.is_file() for path in folder.glob(f"{article_id}_*.md"))

    def save(self, folder_name: str, post: CleanedPost) -> Path:
        folder = self._folder(folder_name, post.article_id)
        folder.mkdir(parents=True, exist_ok=True)
        prefix = f"{post.article_id}_"
        length = len(str(folder / (prefix + ".md")).encode("utf-16-le")) // 2
        if length >= 255:
            raise OSError("输出路径过长，请用 --out 指定更短的路径")
        title = _safe_name(post.title, min(100, 255 - length))
        path = folder / f"{prefix}{title}.md"
        fields = {
            "title": post.title,
            "article_id": post.article_id,
            "author": post.author_name or post.author_id,
            "published_at": post.published_at,
            "url": post.url,
            "tags": post.tags,
        }
        # JSON 的双引号字符串与数组可直接用于 YAML 流式值。
        header = "\n".join(
            f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in fields.items()
        )
        data = f"---\n{header}\n---\n\n{post.markdown_body.rstrip()}\n"
        temp = NamedTemporaryFile(mode="w", dir=folder, encoding="utf-8", newline="\n", delete=False)
        pending = Path(temp.name)
        try:
            with temp:
                temp.write(data)
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)
        return path
