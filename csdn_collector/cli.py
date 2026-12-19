from contextlib import closing
from pathlib import Path

import typer
from rich.console import Console
from rich.progress import Progress
from rich.table import Table

from .cleaner import SkipArticleError
from .collector import collect_one
from .config import load_settings
from .kb_db import KnowledgeBase, DuplicateContentError
from .downloader import Downloader
from .downloader import WafChallengeError
from .session_importer import BASE_DIR
from .models import SearchItem, parse_csdn_url
from .searcher import search_csdn_blogs
from .storage import LocalMarkdownStore

console = Console()


def _collect(folder: str, out: Path, cookie: str, *, item: SearchItem | None = None,
             limit: int = 10) -> None:
    store = LocalMarkdownStore(out)
    counts = {"成功": 0, "跳过": 0, "失败": 0}
    try:
        settings = load_settings()
        with closing(Downloader(settings.min_delay, settings.max_delay, cookie=cookie)) as downloader, closing(KnowledgeBase(out)) as kb:
            kb.sync_from_output_dir()
            if item is None:
                with console.status("正在搜索 CSDN 博客"):
                    items = search_csdn_blogs(downloader, folder, limit)
            else:
                items = [item]
                folder = store.single_folder(item.author_id, item.article_id)
            if not items:
                console.print("没有匹配的博客文章")
            with Progress(console=console) as progress:
                task = progress.add_task("采集文章", total=len(items))
                for current in items:
                    try:
                        collected = collect_one(downloader, store, folder, current, settings,
                                                lambda line: console.print(line, markup=False), kb=kb)
                        if collected is None:
                            raise SkipArticleError("本地已存在")
                        _, path = collected
                        result, message = "成功", str(path)
                    except WafChallengeError as exc:
                        counts["失败"] += 1
                        console.print(f"暂停采集  {exc}，请在 GUI 重新导入会话", markup=False)
                        break
                    except (SkipArticleError, DuplicateContentError) as exc:
                        result, message = "跳过", str(exc)
                    except Exception as exc:
                        result, message = "失败", str(exc)
                    counts[result] += 1
                    console.print(f"{result} {current.article_id}  {message}", markup=False)
                    progress.advance(task)
    except Exception as exc:
        counts["失败"] += 1
        console.print(f"任务失败  {exc}", style="red", markup=False)
    table = Table(title="采集汇总")
    for key in counts:
        table.add_column(key, justify="right")
    table.add_row(*(str(value) for value in counts.values()))
    console.print(table)
    if counts["失败"]:
        raise typer.Exit(code=1)


def main(default_out: Path) -> None:
    app = typer.Typer(help="搜索并保存 CSDN 博客为 Markdown", add_completion=False,
                      pretty_exceptions_show_locals=False)

    @app.command()
    def search(
        keyword: str = typer.Argument(help="搜索关键词"),
        limit: int = typer.Option(10, min=1, help="最多处理的文章数"),
        out: Path = typer.Option(default_out, help="输出根目录"),
        cookie: str = typer.Option("", help="可选的 CSDN Cookie", show_default=False),
    ) -> None:
        """将搜索结果保存到关键词子目录。"""
        if not keyword.strip():
            raise typer.BadParameter("关键词不能为空")
        _collect(keyword.strip(), out, cookie, limit=limit)

    @app.command()
    def url(
        article_url: str = typer.Argument(help="CSDN 博客文章链接"),
        out: Path = typer.Option(default_out, help="输出根目录"),
        cookie: str = typer.Option("", help="可选的 CSDN Cookie", show_default=False),
    ) -> None:
        """将单篇文章保存到作者 ID 子目录。"""
        parsed = parse_csdn_url(article_url)
        if not parsed:
            raise typer.BadParameter("请提供标准的 HTTPS CSDN 博客文章链接")
        link, author, article_id = parsed
        _collect(author, out, cookie, item=SearchItem(article_id, link, "", author))

    app(prog_name="csdn-collector")


if __name__ == "__main__":
    main(load_settings().output_path)
