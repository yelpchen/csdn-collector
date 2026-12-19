"""以 Markdown 为原始数据，SQLite 只保存可重建的索引。"""
import hashlib
import json
import re
import sqlite3
import threading
from collections import Counter
from itertools import groupby
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote

import yaml

from .models import parse_csdn_url
from .session_importer import BASE_DIR

DB_PATH = BASE_DIR / "kb.db"
_LOCK = threading.RLock()
_HAN = r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]"
_WORD = re.compile(_HAN + r"|[a-zA-Z0-9]+")
_RUN = re.compile(_HAN + r"+|[a-zA-Z0-9]+")
_MARKER = "<!-- csdn-collector-index -->"


def tokenize(text: str) -> str:
    return " ".join(_WORD.findall(text.lower()))


def simhash64(text: str) -> int:
    text = re.sub(r"!\[[^\]]*\]\([^\n)]*\)|https?://[^\s)]+", " ", text.lower())
    features = Counter()
    for word in _RUN.findall(text):
        if not word.isascii() and len(word) > 1:
            features.update(word[i:i + 2] for i in range(len(word) - 1))
        else:
            features[word] += 1
    if not features and text.strip():
        features[text.strip()] = 1
    votes = [0] * 64
    for feature, count in features.items():
        digest = hashlib.md5(feature.encode("utf-8"), usedforsecurity=False).digest()
        bits = int.from_bytes(digest[:8], "big")
        for i in range(64):
            votes[i] += count if bits & (1 << i) else -count
    return sum(1 << i for i, vote in enumerate(votes) if vote > 0)


def hamming_distance(left: int, right: int) -> int:
    return (left ^ right).bit_count()


class DuplicateContentError(RuntimeError):
    reason_code = "DUPLICATE_CONTENT"

    def __init__(self, title, distance):
        self.original_title = title
        self.distance = distance
        super().__init__(f"{self.reason_code} · 与《{title}》高度相似，汉明距离 {distance}")


def _read_article(path):
    text = path.read_text(encoding="utf-8-sig")
    front = re.match(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", text, re.S)
    meta = yaml.safe_load(front[1]) if front else {}
    if not isinstance(meta, dict):
        meta = {}
    body = text[front.end():].strip() if front else text.strip()
    parsed = parse_csdn_url(str(meta.get("url", "")))
    aid = str(meta.get("article_id") or "")
    if not aid.isdecimal():
        prefix = path.stem.partition("_")[0]
        aid = parsed[2] if parsed else prefix if prefix.isdecimal() else "local:" + path.as_posix()
    tags = meta.get("tags") or []
    if not isinstance(tags, list):
        tags = [str(tags)]
    return (aid, str(meta.get("title") or path.stem), str(meta.get("author") or (parsed[1] if parsed else "未知作者")),
            str(meta.get("published_at") or ""), parsed[0] if parsed else "", [str(t) for t in tags], body)


def _excerpt(text, query):
    text = re.sub(r"\s+", " ", text)
    at = text.lower().find(query.lower()) if query else -1
    if at < 0:
        return text[:180]
    start, end = max(0, at - 65), at + len(query)
    return (("…" if start else "") + text[start:at] + "【" + text[at:end] + "】"
            + text[end:end + 95] + ("…" if end + 95 < len(text) else ""))


class KnowledgeBase:
    def __init__(self, output_dir: Path, db_path: Path = DB_PATH):
        self.root = Path(output_dir).resolve()
        self.scope = str(self.root)
        self.db = sqlite3.connect(db_path, timeout=15)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS articles(
                id INTEGER PRIMARY KEY, root TEXT NOT NULL, path TEXT NOT NULL,
                article_id TEXT NOT NULL, category TEXT NOT NULL, title TEXT NOT NULL,
                author TEXT NOT NULL, published_at TEXT, url TEXT, tags TEXT,
                body TEXT NOT NULL, fingerprint TEXT NOT NULL, modified INTEGER, size INTEGER,
                UNIQUE(root, path)
            );
            CREATE INDEX IF NOT EXISTS by_article ON articles(root, article_id);
            CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
                title, author, tags, body, tokenize='unicode61'
            );
            CREATE TRIGGER IF NOT EXISTS remove_fts AFTER DELETE ON articles BEGIN
                DELETE FROM articles_fts WHERE rowid=old.id;
            END;
        """)

    def close(self):
        self.db.close()

    def contains(self, article_id):
        rows = self.db.execute("SELECT path FROM articles WHERE root=? AND article_id=?", (self.scope, article_id))
        return any((self.root / row[0]).is_file() for row in rows)

    def check_duplicate(self, article_id, body, threshold=3):
        fingerprint = simhash64(body)
        rows = self.db.execute("SELECT title,fingerprint,path FROM articles WHERE root=? AND article_id<>?",
                               (self.scope, article_id))
        for row in rows:
            distance = hamming_distance(fingerprint, int(row["fingerprint"], 16))
            if distance <= threshold and (self.root / row["path"]).is_file():
                raise DuplicateContentError(row["title"], distance)

    def _index_file(self, path, relative, stat):
        aid, title, author, date, url, tags, body = _read_article(path)
        category = Path(relative).parent.as_posix()
        if category == ".":
            category = "未分类"
        self.db.execute("DELETE FROM articles WHERE root=? AND path=?", (self.scope, relative))
        cursor = self.db.execute("""
            INSERT INTO articles(root,path,article_id,category,title,author,published_at,url,tags,
                                 body,fingerprint,modified,size) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (self.scope, relative, aid, category, title, author, date, url, json.dumps(tags, ensure_ascii=False),
              body, f"{simhash64(body):016x}", stat.st_mtime_ns, stat.st_size))
        self.db.execute("INSERT INTO articles_fts(rowid,title,author,tags,body) VALUES(?,?,?,?,?)",
                        (cursor.lastrowid, tokenize(title), tokenize(author), tokenize(" ".join(tags)), tokenize(body)))

    def add_file(self, path):
        path = Path(path).resolve()
        relative = path.relative_to(self.root).as_posix()
        with _LOCK:
            with self.db:
                self._index_file(path, relative, path.stat())
            self.write_index()

    def sync_from_output_dir(self, log=None):
        self.root.mkdir(parents=True, exist_ok=True)
        updated = 0
        with _LOCK:
            existing = {r["path"]: (r["modified"], r["size"]) for r in
                        self.db.execute("SELECT path,modified,size FROM articles WHERE root=?", (self.scope,))}
            with self.db:
                for path in self.root.rglob("*.md"):
                    if path.name.casefold() == "index.md" or not path.is_file() or not path.resolve().is_relative_to(self.root):
                        continue
                    rel = path.relative_to(self.root).as_posix()
                    previous = existing.pop(rel, None)
                    try:
                        stat = path.stat()
                        if previous != (stat.st_mtime_ns, stat.st_size):
                            self._index_file(path, rel, stat)
                            updated += 1
                    except (OSError, UnicodeError, yaml.YAMLError, ValueError) as exc:
                        if log:
                            log(f"跳过无法解析的文件 {rel} · {type(exc).__name__}")
                for rel in existing:
                    if not (self.root / rel).exists():
                        self.db.execute("DELETE FROM articles WHERE root=? AND path=?", (self.scope, rel))
            self.write_index()
        return updated

    def stats(self):
        return tuple(self.db.execute("""
            SELECT count(*),count(DISTINCT category),coalesce(sum(length(body)),0)
            FROM articles WHERE root=?
        """, (self.scope,)).fetchone())

    def search(self, query="", limit=200):
        query = query.strip()
        tokens = tokenize(query)
        fields = "a.id,a.path,a.article_id,a.category,a.title,a.author,a.published_at,a.url,a.tags"
        rows = {}
        if tokens:
            sql = f"""SELECT {fields} FROM articles_fts JOIN articles a ON a.id=articles_fts.rowid
                      WHERE articles_fts MATCH ? AND a.root=?
                      ORDER BY bm25(articles_fts, 6, 2, 3, 1), a.id DESC LIMIT ?"""
            for row in self.db.execute(sql, ('"' + tokens + '"', self.scope, limit)):
                rows[row["id"]] = row
        if len(rows) < limit:
            sql = f"SELECT {fields} FROM articles a WHERE a.root=?"
            args = [self.scope]
            if query:
                needle = "%" + query.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
                columns = ["title", "author", "tags", "body"]
                sql += " AND (" + " OR ".join(f"a.{col} LIKE ? ESCAPE '!'" for col in columns) + ")"
                args.extend([needle] * len(columns))
            sql += " ORDER BY a.published_at DESC,a.id DESC LIMIT ?"
            for row in self.db.execute(sql, (*args, limit)):
                rows.setdefault(row["id"], row)
                if len(rows) >= limit:
                    break
        hits = []
        for row in rows.values():
            hit = dict(row)
            hit["path"] = self.root / hit["path"]
            hit["tags"] = json.loads(hit["tags"])
            body = self.db.execute("SELECT body FROM articles WHERE id=?", (hit["id"],)).fetchone()
            if body is None:
                continue
            meta = " · ".join([hit["title"], hit["author"], *hit["tags"]])
            context = body[0] if query.lower() in body[0].lower() else meta + "\n" + body[0]
            hit["snippet"] = _excerpt(context, query)
            hit["preview"] = body[0][:3500]
            hits.append(hit)
        return hits

    def write_index(self):
        def plain(value):
            return " ".join(value.split()).replace("[", r"\[").replace("]", r"\]")

        rows = self.db.execute("""
            SELECT category,author,title,path,published_at FROM articles WHERE root=?
            ORDER BY category,author,published_at DESC,title
        """, (self.scope,)).fetchall()
        total, categories, _ = self.stats()
        lines = [_MARKER, "# 本地文章目录", "", f"共 {total} 篇文章 · {categories} 个分类", ""]
        for category, grouped in groupby(rows, key=lambda r: r["category"]):
            group = list(grouped)
            lines.extend([f"## {plain(category)}（{len(group)} 篇）", ""])
            for author, articles in groupby(group, key=lambda r: r["author"]):
                lines.extend([f"### {plain(author)}", ""])
                for r in articles:
                    link = quote(r["path"], safe="/-._~")
                    lines.append(f"- [{plain(r['title'])}]({link}) · {plain(author)} · {plain(r['published_at']) or '日期未知'}")
                lines.append("")
        self.root.mkdir(parents=True, exist_ok=True)
        target = self.root / "INDEX.md"
        data = "\n".join(lines)
        if target.exists():
            old = target.read_bytes()
            if old == data.encode("utf-8"):
                return target
            if not old.startswith(_MARKER.encode()):
                with NamedTemporaryFile(dir=self.root, prefix="INDEX-original-", suffix=".bak", delete=False) as copy:
                    copy.write(old)
        temp = NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=self.root, delete=False)
        pending = Path(temp.name)
        try:
            with temp:
                temp.write(data)
            pending.replace(target)
        finally:
            pending.unlink(missing_ok=True)
        return target
