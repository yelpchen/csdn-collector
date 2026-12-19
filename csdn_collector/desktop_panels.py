"""定时监控与知识库界面。所有 Tk 读写都在主线程中执行。"""
import os
import threading
import webbrowser
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from tkinter import messagebox, ttk

import customtkinter as ctk

from .config import save_settings
from .downloader import Downloader, Stopped, WafChallengeError
from .kb_db import KnowledgeBase
from .monitor import Schedule, WatchItem, patrol
from .storage import LocalMarkdownStore


class DesktopPanels:
    def _table(self, parent, fields, height):
        style = ttk.Style(self)
        style.configure("Local.Treeview", font=("Microsoft YaHei UI", 10), rowheight=27,
                        background="white", foreground="#162B46", fieldbackground="white")
        style.configure("Local.Treeview.Heading", font=("Microsoft YaHei UI", 10, "bold"))
        style.map("Local.Treeview", background=[("selected", "#185ED2")], foreground=[("selected", "white")])
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.pack(fill="both", expand=True)
        tree = ttk.Treeview(box, columns=[k for k, _ in fields], show="headings", selectmode="browse",
                            style="Local.Treeview", height=height)
        bar = ttk.Scrollbar(box, command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        tree.pack(side="left", fill="both", expand=True)
        for name, width in fields:
            tree.column(name, width=width, minwidth=45)
            tree.heading(name, text=name)
        return tree

    def _monitor_panel(self, tab):
        self.schedule = Schedule()
        self.patrolling = False
        self.total_added = 0
        self.watch_blocked = False
        row = self.row(tab, 9)
        self.watch_type = ctk.CTkOptionMenu(row, values=["关键词", "博主"], width=99, height=34,
                                           font=self.font, command=self._kind_changed)
        self.watch_type.pack(side="left")
        self.watch_value = ctk.CTkEntry(row, placeholder_text="关键词 / 博主 ID 或主页", font=self.small, height=34)
        self.watch_value.pack(side="left", fill="x", expand=True, padx=8)
        self.watch_value.bind("<Return>", lambda event: self._add_watch())

        def number(label, default):
            self.label(row, label, self.small).pack(side="left", padx=(4, 3))
            field = ctk.CTkEntry(row, font=self.small, width=54, height=34)
            field.pack(side="left", padx=(0, 6))
            field.insert(0, default)
            return field

        self.watch_limit = number("上限", "10")
        self.watch_pages = number("页数", "1")
        self.watch_hours = number("间隔（小时）", "12")
        self.button(row, "＋ 添加", self._add_watch, True, 78).pack(side="left")
        self.button(row, "删除选中", self._delete_watch, width=90).pack(side="left", padx=(6, 0))
        row = self.row(tab, 9)
        self.watch_table = self._table(row, [("类型", 80), ("关键词 / 博主 ID", 225), ("上限", 58),
                                            ("页数", 58), ("间隔（小时）", 100), ("下次巡检", 150)], 4)
        row = self.row(tab, 10)
        self.run_btn = self.button(row, "⚡  立即巡检全部", self._run_now, True, 153)
        self.run_btn.pack(side="left")
        self.watch_stop = self.button(row, "停止本轮", self.cancel, width=92)
        self.watch_stop.pack(side="left", padx=8)
        self.watch_stop.configure(state="disabled")
        self.auto = ctk.CTkSwitch(row, text="开启后台定时监控", font=self.small, text_color="#162B46",
                                  command=self._toggle_watch, progress_color="#185ED2")
        self.auto.pack(side="left", padx=7)
        self.watch_status = self.label(row, "", self.small, "#08765C")
        self.watch_status.pack(side="right")
        self.label(self.row(tab, 3), "仅在程序运行时定时巡检。博主优先使用 RSS，关键词按最新发布查询。巡检始终跳过已有文章。",
                   self.small, "#536983").pack(side="left")
        if self.settings.monitor_enabled:
            self.auto.select()
        self._refresh_watch()

    def _kind_changed(self, kind):
        self.watch_pages.configure(state="normal" if kind == "关键词" else "disabled")

    def _watch_settings(self, **changes):
        try:
            updated = replace(self.settings, **changes)
            save_settings(updated)
        except (ValueError, OSError) as exc:
            messagebox.showerror("监控设置未保存", str(exc), parent=self)
            return False
        self.settings = updated
        self._refresh_watch()
        return True

    def _add_watch(self):
        try:
            keyword = self.watch_type.get() == "关键词"
            item = WatchItem("keyword" if keyword else "author", self.watch_value.get(),
                             int(self.watch_limit.get()), float(self.watch_hours.get()),
                             int(self.watch_pages.get()) if keyword else 1)
        except (ValueError, OverflowError) as exc:
            messagebox.showwarning("请检查监控项", str(exc), parent=self)
            return
        if self._watch_settings(watch_items=(*self.settings.watch_items, item)):
            self.watch_value.delete(0, "end")
            self.log(f"已添加监控 · {item.value}")

    def _delete_watch(self):
        selected = self.watch_table.selection()
        if not selected:
            return
        items = list(self.settings.watch_items)
        removed = items.pop(int(selected[0]))
        if self._watch_settings(watch_items=tuple(items), monitor_enabled=bool(items and self.settings.monitor_enabled)):
            self.log(f"已移除监控 · {removed.value}，保留本地文章。")

    def _toggle_watch(self):
        enabled = bool(self.auto.get())
        if enabled and (not self.settings.watch_items or self.watch_blocked):
            self.auto.deselect()
            self.log("请先重新导入并测试会话。" if self.watch_blocked else "请先添加监控项。")
            return
        if not self._watch_settings(monitor_enabled=enabled):
            self._refresh_watch()
        elif not enabled and self.patrolling:
            self.cancel()

    def _refresh_watch(self):
        enabled = self.settings.monitor_enabled and not self.watch_blocked
        self.schedule.configure(self.settings.watch_items, enabled)
        if enabled:
            self.auto.select()
        else:
            self.auto.deselect()
        self.watch_table.delete(*self.watch_table.get_children())
        for i, w in enumerate(self.settings.watch_items):
            when = self.schedule.times.get(w)
            keyword = w.kind == "keyword"
            self.watch_table.insert("", "end", iid=str(i), values=(
                "关键词" if keyword else "博主", w.value, w.limit, w.pages if keyword else "RSS",
                f"{w.interval_hours:g}", when.strftime("%m-%d %H:%M:%S") if when else "—"))
        self._watch_status()

    def _watch_status(self):
        next_run = min(self.schedule.times.values(), default=None)
        if self.watch_blocked:
            status = "会话失效 · 已暂停"
        elif self.patrolling:
            status = "正在巡检"
        elif next_run:
            status = f"定时中 · 下次 {next_run:%m-%d %H:%M:%S}"
        else:
            status = "定时已关闭"
        self.watch_status.configure(text=f"{status}  |  本次启动累计新增 {self.total_added} 篇")

    def _tick(self):
        if not self.busy and not self.watch_blocked and not self.syncing:
            due = self.schedule.due()
            if due:
                self._start_patrol(due)
        self.after(1000, self._tick)

    def _run_now(self):
        if self.watch_blocked:
            self.log("请先重新导入会话并测试连接。")
        elif not self.settings.watch_items:
            self.log("请先添加关键词或博主。")
        elif not self.busy:
            self._start_patrol(self.settings.watch_items)

    def _start_patrol(self, items):
        self.busy = self.patrolling = True
        self.stop.clear()
        self.controls()
        self._watch_status()
        self.phase.configure(text="巡检中")
        self.log(f"开始巡检 · {len(items)} 项")
        threading.Thread(target=self._patrol_worker, args=(tuple(items), self.settings), daemon=True).start()

    def _patrol_worker(self, items, settings):
        end = "巡检完成"
        log = lambda line: self.emit("log", line)
        try:
            with closing(KnowledgeBase(settings.output_path)) as kb, closing(
                Downloader(settings.min_delay, settings.max_delay, stop=self.stop)
            ) as downloader:
                kb.sync_from_output_dir(log)
                patrol(downloader, kb, LocalMarkdownStore(settings.output_path), items, settings, log,
                       lambda: self.emit("added"))
        except WafChallengeError as exc:
            self.emit("blocked", str(exc))
            end = "已暂停"
        except Stopped:
            end = "巡检已停止"
        except Exception as exc:
            log(f"巡检异常 · {type(exc).__name__} · {exc}")
            end = "巡检失败"
        finally:
            self.emit("patrol_end", items)
            self.emit("end", (end, False))

    def _block_watch(self):
        self.watch_blocked = True
        self.schedule.pause()
        if self.settings.monitor_enabled:
            self.settings = replace(self.settings, monitor_enabled=False)
            try:
                save_settings(self.settings)
            except OSError:
                self.log("写入配置失败，已暂停本次运行中的全部巡检。")
        self._refresh_watch()

    def _library_panel(self, tab):
        self.syncing = False
        self.library_serial = 0
        self.hits = []
        self.current_hit = None
        self.library_root = self.settings.output_path
        row = self.row(tab, 8)
        self.term = ctk.CTkEntry(row, font=self.font, height=34, placeholder_text="标题、作者、标签或正文")
        self.term.pack(side="left", fill="x", expand=True, padx=(0, 7))
        self.term.bind("<Return>", lambda event: self.query_library())
        self.button(row, "🔍  全文搜索", self.query_library, True, 116).pack(side="left")
        self.sync_btn = self.button(row, "重新扫描本地目录", lambda: self.query_library(True), width=154)
        self.sync_btn.pack(side="left", padx=7)
        self.button(row, "打开 INDEX.md", self.open_index, width=147).pack(side="left")
        self.overview = self.label(self.row(tab, 3), "正在读取本地知识库", self.small, "#536983")
        self.overview.pack(side="left")
        row = self.row(tab, 3)
        left = ctk.CTkFrame(row, fg_color="transparent", width=345, height=168)
        left.pack(side="left", fill="y", padx=(0, 10))
        left.pack_propagate(False)
        self.result_table = self._table(left, [("文章标题", 215), ("分类", 90)], 5)
        self.result_table.bind("<<TreeviewSelect>>", self._preview)
        self.preview = ctk.CTkTextbox(row, height=168, wrap="word", font=self.small,
                                      fg_color="#F2F6FC", text_color="#162B46")
        self.preview.pack(side="left", fill="both", expand=True)
        self.preview.tag_config("hit", foreground="#863E00", background="#FFEBAD")
        self.preview.configure(state="disabled")
        row = self.row(tab, 6)
        self.links = []
        for name, cmd in (("打开 Markdown 文件", "md"), ("定位所在文件夹", "folder"), ("打开原网页", "web")):
            button = self.button(row, name, lambda action=cmd: self.open_hit(action), width=165)
            button.pack(side="left", padx=(0, 8))
            button.configure(state="disabled")
            self.links.append(button)

    def query_library(self, sync=False, root=None):
        if self.syncing:
            return
        if sync:
            self.syncing = True
            self.sync_btn.configure(state="disabled")
            self.overview.configure(text="正在扫描本地 Markdown 文件")
        if root is not None:
            self.library_root = root.resolve()
        self.library_serial += 1
        threading.Thread(target=self._library_worker, args=(
            self.library_serial, self.library_root, self.term.get().strip(), sync), daemon=True).start()

    def _library_worker(self, serial, root, query, sync):
        try:
            with closing(KnowledgeBase(root)) as kb:
                if sync:
                    updated = kb.sync_from_output_dir(lambda line: self.emit("log", line))
                    self.emit("log", f"本地同步完成 · 新增或更新 {updated} 篇 · {root}")
                self.emit("library", (serial, kb.stats(), kb.search(query), query))
        except Exception as exc:
            self.emit("library_error", (serial, str(exc)))
        finally:
            if sync:
                self.emit("synced")

    def show_library(self, payload):
        serial, (count, categories, chars), hits, query = payload
        if serial != self.library_serial:
            return
        self.hits = hits
        self.current_hit = None
        self.overview.configure(text=f"已入库 {count} 篇    |    {categories} 个分类    |    正文 {chars:,} 字    |    "
                                    f"{'搜索结果' if query else '最近文章'} {len(hits)} 篇（最多显示 200 篇）")
        self.result_table.delete(*self.result_table.get_children())
        for i, hit in enumerate(hits):
            self.result_table.insert("", "end", iid=str(i), values=(hit["title"], hit["category"]))
        if hits:
            self.result_table.selection_set("0")
            self.result_table.focus("0")
        self._preview()

    def _preview(self, event=None):
        selected = self.result_table.selection()
        hit = self.hits[int(selected[0])] if selected and int(selected[0]) < len(self.hits) else None
        self.current_hit = hit
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        if hit:
            self.preview.insert("end", f"{hit['title']}\n{hit['author']}  |  {hit['published_at']}  |  {', '.join(hit['tags'])}\n\n")
            snippet = hit["snippet"]
            before, start, rest = snippet.partition("【")
            word, stop, after = rest.partition("】")
            if start and stop:
                self.preview.insert("end", before)
                self.preview.insert("end", word, "hit")
                self.preview.insert("end", after)
            else:
                self.preview.insert("end", snippet)
            self.preview.insert("end", "\n\n正文预览\n" + hit["preview"])
        else:
            self.preview.insert("end", "没有匹配的文章。可换用其他关键词，或重新扫描本地目录。")
        self.preview.configure(state="disabled")
        for i, button in enumerate(self.links):
            button.configure(state="normal" if hit and (i < 2 or hit["url"]) else "disabled")

    def open_hit(self, action):
        hit = self.current_hit
        if not hit:
            return
        if action == "web" and hit["url"]:
            webbrowser.open(hit["url"])
            return
        path = hit["path"]
        if path.is_file() and path.resolve().is_relative_to(self.library_root):
            os.startfile(str(path if action == "md" else path.parent))
        else:
            self.log("文件已移动或删除，请重新扫描本地目录。")

    def open_index(self):
        path = self.library_root / "INDEX.md"
        if path.is_file():
            os.startfile(str(path))
        else:
            self.query_library(True)
            self.log("正在生成总目录，同步完成后请再次打开。")
