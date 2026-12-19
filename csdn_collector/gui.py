import os
import queue
import threading
import webbrowser
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from tkinter import TclError, filedialog, messagebox

import customtkinter as ctk
from bs4 import BeautifulSoup

from .cleaner import ArticleTruncatedError, SkipArticleError, clean_csdn_html
from .collector import collect_one
from .config import Settings, load_settings, save_settings
from .downloader import Downloader, Stopped, WafChallengeError
from .desktop_panels import DesktopPanels
from .kb_db import KnowledgeBase, DuplicateContentError
from .monitor import discover_author, normalize_author
from .models import SearchItem, UiMessage, parse_csdn_url
from .searcher import search_csdn_blogs
from .session_importer import BASE_DIR, SESSION_PATH, TEST_URL, load_session, parse_session, save_session
from .storage import LocalMarkdownStore

INK = "#162B46"
MUTED = "#536983"
BLUE = "#185ED2"
PALE = "#EAF1FC"
GREEN = "#08765C"
RED = "#B63C32"
LABELS = ("已发现", "成功保存", "已存在", "受限跳过", "验证阻断", "其他失败", "雷同跳过")


class Collector(DesktopPanels, ctk.CTk):
    def __init__(self):
        ctk.set_appearance_mode("light")
        super().__init__()
        self.title("CSDN 采集清洗工具")
        self.geometry("1060x795")
        self.minsize(990, 750)
        self.configure(fg_color="#F1F5FA")
        self.font = ctk.CTkFont("Microsoft YaHei UI", 14)
        self.small = ctk.CTkFont("Microsoft YaHei UI", 13)
        self.bold = ctk.CTkFont("Microsoft YaHei UI", 16, "bold")
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.busy = False
        self.paused = False
        settings_issue = None
        try:
            self.settings = load_settings()
            self.settings.output_path
        except (ValueError, RuntimeError, OSError):
            self.settings = Settings()
            settings_issue = "config.yaml 无法加载，暂用默认参数。请在设置页检查并保存。"
        self._session_panel()
        self._workspace()
        self._logs()
        if settings_issue:
            self.log(settings_issue)
        self.protocol("WM_DELETE_WINDOW", self._close)
        try:
            session = load_session()
            if session:
                self.status("已导入 · 待测试", BLUE)
            self.log("仅保存可完整阅读的文章。会话以明文保存在本机 session.json，请勿分享。")
        except (ValueError, OSError):
            self.status("无法读取 · 请重新导入", RED)
        self.after(100, self._poll)
        self.after(120, lambda: self.query_library(True))
        self.after(1000, self._tick)

    def label(self, parent, text, font=None, color=INK):
        return ctk.CTkLabel(parent, text=text, font=font or self.font, text_color=color, anchor="w")

    def button(self, parent, text, action, primary=False, width=110):
        return ctk.CTkButton(parent, text=text, command=action, font=self.font, height=35,
                             width=width, corner_radius=7, fg_color=BLUE if primary else PALE,
                             hover_color="#144DAB" if primary else "#D9E7FC",
                             text_color="white" if primary else "#164D99",
                             text_color_disabled="#8FA5C0")

    def row(self, parent, top=0):
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        frame.pack(fill="x", padx=18, pady=(top, 0))
        return frame

    def _session_panel(self):
        panel = ctk.CTkFrame(self, fg_color="white", corner_radius=13)
        panel.pack(fill="x", padx=20, pady=(16, 0))
        head = self.row(panel, 10)
        self.label(head, "🔑  浏览器会话", self.bold).pack(side="left")
        self.badge = self.label(head, "●  未导入会话", self.small, MUTED)
        self.badge.pack(side="left", padx=16)
        self.clear_btn = self.button(head, "清除会话", self.clear_session, width=85)
        self.clear_btn.pack(side="right")
        self.button(head, "手动粘贴", self.manual, width=85).pack(side="right", padx=8)
        actions = self.row(panel, 9)
        self.button(actions, "🌐  1. 打开浏览器", lambda: webbrowser.open(TEST_URL), width=165).pack(side="left")
        self.import_btn = self.button(actions, "📋  2. 从剪贴板导入 cURL / Cookie 并测试",
                                      self.import_clipboard, True, 320)
        self.import_btn.pack(side="left", padx=10, expand=True, fill="x")
        self.test_btn = self.button(actions, "🩺  3. 测试连接", lambda: self.launch(True), width=150)
        self.test_btn.pack(side="left")
        self.button(actions, "❓ 三步复制教程", self.help, width=145).pack(side="right", padx=(10, 0))
        self.manual_box = ctk.CTkFrame(panel, fg_color="transparent")
        self.editor = ctk.CTkTextbox(self.manual_box, height=60, font=self.small, fg_color="#F3F6FA")
        self.editor.pack(side="left", expand=True, fill="x")
        self.button(self.manual_box, "导入并测试", lambda: self.ingest(self.editor.get("1.0", "end")), True).pack(side="right", padx=(10, 0))
        self.label(panel, "仅导入你本人的 CSDN 请求。会话明文保存在本机，可随时清除。", self.small, MUTED).pack(anchor="w", padx=18, pady=(3, 6))

    def _workspace(self):
        tabs = ctk.CTkTabview(self, height=370, fg_color="white", corner_radius=13,
                             segmented_button_selected_color=BLUE, segmented_button_fg_color="#DFE9F8",
                             segmented_button_unselected_color="#415A79", text_color="white")
        tabs.pack(fill="x", padx=20, pady=(6, 0))
        self.tabs = tabs
        tab = tabs.add("🔍  搜索与单篇采集")
        self._settings_panel(tabs.add("⚙  图片与高级设置"))
        self._monitor_panel(tabs.add("📡  定时监控"))
        self._library_panel(tabs.add("📚  本地知识库"))
        row = self.row(tab, 11)
        self.source = ctk.CTkOptionMenu(row, values=["关键词 / 文章", "博主最新", "博主历史"],
                                        font=self.font, width=137, height=36)
        self.source.pack(side="left", padx=(0, 9))
        self.query = ctk.CTkEntry(row, font=self.font, height=36, placeholder_text="关键词 / 文章链接 / 博主 ID 或主页")
        self.query.pack(side="left", fill="x", expand=True)
        self.query.insert(0, "脑电信号处理")
        self.label(row, "数量", self.small).pack(side="left", padx=(14, 6))
        def menu(values, width):
            widget = ctk.CTkOptionMenu(row, values=values, font=self.font, width=width, height=35,
                                       fg_color=PALE, text_color=INK, button_color="#456C9D")
            widget.pack(side="left", padx=(0, 5))
            return widget
        self.limit = menu(["3", "5", "10", "20", "50", "100"], 78)
        self.sort = menu(["综合推荐", "最新发布"], 126)
        row = self.row(tab, 10)
        self.label(row, "保存到", self.small, MUTED).pack(side="left", padx=(0, 10))
        self.folder = ctk.CTkEntry(row, font=self.small, height=35)
        self.folder.insert(0, str(self.settings.output_path))
        self.folder.pack(side="left", fill="x", expand=True)
        self.button(row, "选择目录", self.choose, width=92).pack(side="left", padx=9)
        self.button(row, "📂  打开输出目录", self.open_dir, width=142).pack(side="left")
        row = self.row(tab, 13)
        self.start_btn = self.button(row, "▶  开始采集", self.launch, True, 152)
        self.start_btn.pack(side="left")
        self.stop_btn = self.button(row, "■  停止", self.cancel, width=95)
        self.stop_btn.pack(side="left", padx=10)
        self.stop_btn.configure(state="disabled")
        self.meter = ctk.CTkProgressBar(row, height=8, fg_color="#DDE8F6", progress_color=GREEN)
        self.meter.pack(side="left", fill="x", expand=True, padx=12)
        self.meter.set(0)
        self.phase = self.label(row, "就绪", self.small, MUTED)
        self.phase.pack(side="right")
        row = self.row(tab, 13)
        self.stats = []
        for name, color in zip(LABELS, (INK, GREEN, MUTED, "#995E09", RED, RED, "#7456A0")):
            cell = ctk.CTkFrame(row, fg_color="#F3F6FA", corner_radius=8)
            cell.pack(side="left", fill="x", expand=True, padx=3)
            number = self.label(cell, "0", self.bold, color)
            number.pack(pady=(4, 0))
            self.label(cell, name, self.small, MUTED).pack(pady=(0, 3))
            self.stats.append(number)

        self.label(self.row(tab, 8), "博主最新优先读取 RSS，博主历史按数量分页回溯。博主 ID 请先选择对应的采集模式。",
                   self.small, MUTED).pack(side="left")

    def _settings_panel(self, tab):
        columns = self.row(tab, 10)
        left = ctk.CTkFrame(columns, fg_color="transparent")
        right = ctk.CTkFrame(columns, fg_color="transparent")
        left.pack(side="left", fill="both", expand=True)
        right.pack(side="right", fill="both", expand=True)
        self.switches = []
        for name in ("下载正文图片到本地 (assets/)", "自动去除 CSDN 图片水印 (x-oss-process)",
                     "覆盖重新采集本地已存在的文章"):
            switch = ctk.CTkSwitch(left, text=name, font=self.font, text_color=INK,
                                   progress_color=BLUE, switch_width=39, switch_height=21)
            switch.pack(anchor="w", pady=6)
            self.switches.append(switch)
        self.simhash = ctk.CTkSwitch(left, text="开启 SimHash 防洗稿近似去重", font=self.font, text_color=INK,
                                     progress_color=BLUE, switch_width=39, switch_height=21)
        self.simhash.pack(anchor="w", pady=6)
        self.label(right, "文章请求间隔（秒）", self.small, MUTED).pack(anchor="w")
        delays = ctk.CTkFrame(right, fg_color="transparent")
        delays.pack(fill="x", pady=3)
        self.delays = []
        for label in ("最小", "最大"):
            self.label(delays, label, self.small).pack(side="left", padx=(0, 7))
            entry = ctk.CTkEntry(delays, width=85, font=self.font, height=32)
            entry.pack(side="left", padx=(0, 18))
            self.delays.append(entry)
        self.label(right, "图片间隔为 0.15 至 0.35 秒，单张失败保留原链接。", self.small, MUTED).pack(anchor="w")
        threshold = ctk.CTkFrame(right, fg_color="transparent")
        threshold.pack(fill="x", pady=(5, 0))
        self.label(threshold, "汉明距离阈值（默认 3）", self.small).pack(side="left")
        self.threshold = ctk.CTkEntry(threshold, width=72, height=31, font=self.font)
        self.threshold.pack(side="left", padx=6)
        row = self.row(tab, 6)
        self.label(row, "默认输出目录", self.small).pack(side="left", padx=(0, 10))
        self.default_dir = ctk.CTkEntry(row, font=self.small, height=33)
        self.default_dir.pack(side="left", expand=True, fill="x")
        self.button(row, "选择目录", lambda: self.choose(self.default_dir), width=95).pack(side="right", padx=(8, 0))
        row = self.row(tab, 12)
        self.button(row, "💾  保存设置", self.save_options, True, 135).pack(side="left")
        self.button(row, "↺  恢复默认", self.reset_options, width=120).pack(side="left", padx=10)
        self.notice = self.label(row, "相对路径按程序所在目录解析。", self.small, MUTED)
        self.notice.pack(side="left", padx=6)
        self.fill_options(self.settings)

    @staticmethod
    def fill_field(widget, value):
        widget.delete(0, "end")
        widget.insert(0, str(value))

    def fill_options(self, settings):
        flags = (settings.download_images, settings.strip_watermark, settings.overwrite)
        for switch, state in zip(self.switches, flags):
            if state:
                switch.select()
            else:
                switch.deselect()
        for field, value in zip(self.delays, (settings.min_delay, settings.max_delay)):
            self.fill_field(field, value)
        self.fill_field(self.default_dir, settings.output_dir)
        self.fill_field(self.threshold, settings.simhash_threshold)
        if settings.simhash_enabled:
            self.simhash.select()
        else:
            self.simhash.deselect()

    def reset_options(self):
        self.fill_options(Settings())
        self.save_options()

    def save_options(self):
        try:
            flags = [bool(s.get()) for s in self.switches]
            settings = replace(self.settings, download_images=flags[0], strip_watermark=flags[1],
                               overwrite=flags[2], min_delay=float(self.delays[0].get()),
                               max_delay=float(self.delays[1].get()), output_dir=self.default_dir.get().strip(),
                               simhash_enabled=bool(self.simhash.get()), simhash_threshold=int(self.threshold.get()))
            directory = settings.output_path
            if directory.exists() and not directory.is_dir():
                raise ValueError("输出路径必须是目录")
            save_settings(settings)
        except (ValueError, OSError, RuntimeError) as exc:
            messagebox.showerror("未保存设置", f"请检查间隔、输出目录和文件权限。\n{exc}", parent=self)
            return
        self.settings = settings
        self.fill_field(self.folder, directory)
        if directory != self.library_root:
            self.query_library(True, directory)
        note = "已保存，当前任务结束后使用新设置。" if self.busy else "设置已保存并生效。"
        self.notice.configure(text=note, text_color=GREEN)
        self.log(note + (" 覆盖重采已开启。" if settings.overwrite else " 将跳过本地已有文章。"))

    def _logs(self):
        row = self.row(self, 6)
        self.label(row, "运行日志", self.bold).pack(side="left", padx=4)
        self.label(row, "Markdown   /   UTF-8", self.small, MUTED).pack(side="right")
        self.logs = ctk.CTkTextbox(self, fg_color="#132842", text_color="#E2EFFC", corner_radius=11,
                                   font=self.small, wrap="word", height=125)
        self.logs.pack(fill="both", expand=True, padx=20, pady=(5, 16))
        self.logs.configure(state="disabled")

    def log(self, line):
        self.logs.configure(state="normal")
        self.logs.insert("end", f"{datetime.now():%H:%M:%S}   {line}\n")
        self.logs.see("end")
        self.logs.configure(state="disabled")

    def status(self, text, color):
        self.badge.configure(text="●  " + text, text_color=color)

    def help(self):
        messagebox.showinfo("三步导入本人会话",
            "1. 打开浏览器，在 CSDN 正常登录、完成必要验证并打开文章。\n\n"
            "2. 按 F12 → 网络 (Network) → F5，右键文章主文档请求 → 复制为 cURL (cmd / bash) 或 PowerShell。\n\n"
            "3. 回到软件点击「从剪贴板导入」并等待测试。也可手动粘贴 Cookie，但它不包含浏览器请求头。\n\n"
            "请勿把凭证发给他人。导入后可复制无关文字覆盖剪贴板。", parent=self)

    def manual(self):
        if self.manual_box.winfo_manager():
            self.editor.delete("1.0", "end")
            self.manual_box.pack_forget()
        elif not self.busy:
            self.manual_box.pack(fill="x", padx=18, pady=6)
            self.editor.focus_set()

    def import_clipboard(self):
        try:
            text = self.clipboard_get()
        except TclError:
            messagebox.showwarning("没有文本", "请先复制文章主请求。", parent=self)
            return
        self.ingest(text)

    def ingest(self, text):
        if self.busy:
            return
        try:
            session = parse_session(text)
            save_session(session)
        except (OSError, ValueError):
            messagebox.showerror("未导入", "请核对文章主请求、Cookie 格式及程序目录写入权限。", parent=self)
            return
        if self.manual_box.winfo_manager():
            self.manual()
        self.status("已导入 · 正在测试", BLUE)
        if "User-Agent" not in session.headers:
            self.log("未提供 User-Agent，无法核对浏览器身份。建议复制完整 cURL。")
        self.launch(True)

    def clear_session(self):
        if not self.busy and messagebox.askyesno("清除会话", "删除本机 session.json？", parent=self):
            SESSION_PATH.unlink(missing_ok=True)
            self.editor.delete("1.0", "end")
            self.status("未导入会话", MUTED)
            self.log("已清除本机会话。")

    def choose(self, entry=None):
        folder = filedialog.askdirectory(parent=self)
        if folder:
            self.fill_field(entry if entry is not None else self.folder, folder)

    def open_dir(self):
        path = Path(self.folder.get().strip() or self.settings.output_path)
        path.mkdir(exist_ok=True, parents=True)
        os.startfile(str(path.resolve()))

    def launch(self, test=False):
        if self.busy:
            return
        query = self.query.get().strip()
        source = self.source.get()
        if not test:
            try:
                if not query:
                    raise ValueError("请输入关键词、文章链接或博主 ID")
                if source != "关键词 / 文章" or ("://" in query and not parse_csdn_url(query)):
                    query = normalize_author(query)
                    if source == "关键词 / 文章":
                        source = "博主最新"
            except ValueError as exc:
                messagebox.showwarning("输入有误", str(exc), parent=self)
                return
        if self.manual_box.winfo_manager():
            self.manual()
        self.stop.clear()
        self.busy = True
        self.testing = test
        self.controls()
        self.phase.configure(text="连接测试" if test else "正在采集")
        mode = "覆盖已有文章" if self.settings.overwrite else "跳过已有文章"
        self.log("测试文章连接。" if test else f"开始采集 · {mode}")
        if not test:
            self.update_counts([0] * len(LABELS))
        args = (test, query, int(self.limit.get()), "new" if self.sort.get() == "最新发布" else "0",
                Path(self.folder.get().strip() or self.settings.output_path), self.settings, source)
        self.task_root = args[4]
        threading.Thread(target=self._work, args=args, daemon=True).start()

    def controls(self):
        for btn in (self.start_btn, self.import_btn, self.test_btn, self.clear_btn):
            btn.configure(state="disabled" if self.busy else "normal")
        self.stop_btn.configure(state="normal" if self.busy else "disabled")
        self.run_btn.configure(state="disabled" if self.busy else "normal")
        self.watch_stop.configure(state="normal" if self.patrolling else "disabled")
        self.start_btn.configure(text="▶  继续采集" if self.paused else "▶  开始采集")

    def cancel(self):
        self.stop.set()
        self.phase.configure(text="正在停止")
        self.log("已请求停止，当前网络请求结束后不再处理。")

    def emit(self, kind, value=None):
        self.events.put(UiMessage(kind, value))

    def _test(self, d):
        html = d.get_text(TEST_URL)
        soup = BeautifulSoup(html, "html.parser")
        content = soup.select_one("#content_views")
        if not content or not content.get_text(strip=True):
            raise RuntimeError("测试页未找到有效正文")
        title = soup.select_one("#articleContentId, h1.title-article, title")
        info = f"{title.get_text(strip=True) if title else '测试文章'} · 可见文本 {len(content.get_text(strip=True))} 字"
        try:
            clean_csdn_html(html, TEST_URL)
        except ArticleTruncatedError as exc:
            info += f" · {exc.reason_code} {exc}，不保存测试页"
        self.emit("connected", ("会话可连接" if d.browser else "匿名可连接", info))

    def _work(self, test, query, limit, sort, out, settings, source):
        counts = [0] * len(LABELS)
        kb = None
        end = "测试完成" if test else "采集完成"
        try:
            with closing(Downloader(settings.min_delay, settings.max_delay, stop=self.stop)) as d:
                if test:
                    self._test(d)
                    return
                kb = KnowledgeBase(out)
                kb.sync_from_output_dir(lambda line: self.emit("log", line))
                store = LocalMarkdownStore(out)
                parsed = parse_csdn_url(query)
                if parsed:
                    url, author, aid = parsed
                    folder = store.single_folder(author, aid)
                    items = [SearchItem(aid, url, "", author)]
                elif source in ("博主最新", "博主历史"):
                    folder = query
                    items = discover_author(d, query, limit, history=source == "博主历史",
                                            log=lambda line: self.emit("log", line))
                else:
                    folder = query
                    items = search_csdn_blogs(d, query, limit, sort)
                counts[0] = len(items)
                self.emit("counts", counts.copy())
                self.emit("log", f"已发现 {len(items)} 篇文章。")
                for item in items:
                    d.check_stop()
                    name = item.title or item.article_id
                    try:
                        result = collect_one(d, store, folder, item, settings, lambda line: self.emit("log", line), kb=kb)
                        if result is None:
                            counts[2] += 1
                            self.emit("log", f"本地已存在 · {name}")
                        else:
                            post, path = result
                            counts[1] += 1
                            self.emit("log", f"已保存 · {post.title}  |  {post.author_name}  |  {post.published_at}  |  {', '.join(post.tags)}\n    {path}")
                    except (WafChallengeError, Stopped):
                        raise
                    except DuplicateContentError as exc:
                        counts[6] += 1
                        self.emit("log", f"{name} · {exc}")
                    except ArticleTruncatedError as exc:
                        counts[3] += 1
                        self.emit("log", f"{exc.reason_code} · {name} · {exc}")
                    except (SkipArticleError, OSError, ValueError, RuntimeError) as exc:
                        counts[5] += 1
                        self.emit("log", f"未保存 · {name} · {exc}")
                    self.emit("counts", counts.copy())
        except WafChallengeError as exc:
            end = "已暂停"
            if not test:
                counts[4] += 1
                self.emit("counts", counts.copy())
            self.emit("blocked", str(exc))
        except Stopped:
            end = "已停止"
        except Exception as exc:
            end = "测试失败" if test else "任务失败"
            if not test:
                counts[5] += 1
                self.emit("counts", counts.copy())
            detail = str(exc) if isinstance(exc, (RuntimeError, OSError, ValueError, SkipArticleError)) else type(exc).__name__
            self.emit("log", f"{end} · {detail}")
        finally:
            if kb is not None:
                kb.close()
            self.emit("end", (end, test))

    def update_counts(self, counts):
        for widget, n in zip(self.stats, counts):
            widget.configure(text=str(n))
        self.meter.set(min(1, (sum(counts[1:4]) + sum(counts[5:])) / max(1, counts[0])))

    def _poll(self):
        while not self.events.empty():
            msg = self.events.get_nowait()
            val = msg.value
            if msg.kind == "library":
                self.show_library(val)
            elif msg.kind == "library_error":
                if self.library_serial == val[0]:
                    self.overview.configure(text="本地索引读取失败")
                    self.log(f"知识库异常 · {val[1]}")
            elif msg.kind == "synced":
                self.syncing = False
                self.sync_btn.configure(state="normal")
            elif msg.kind == "added":
                self.total_added += 1
                self._watch_status()
            elif msg.kind == "patrol_end":
                self.patrolling = False
                self.schedule.completed(val)
                self.task_root = self.settings.output_path
                self._refresh_watch()
            elif msg.kind == "counts":
                self.update_counts(val)
            elif msg.kind == "log":
                self.log(val)
            elif msg.kind == "connected":
                self.watch_blocked = False
                self._refresh_watch()
                self.status(val[0] + " · 阅读权限按文章判断", GREEN)
                self.log(val[1])
            elif msg.kind == "blocked":
                self.paused = True
                self._block_watch()
                self.status("会话过期或访问受限 · 请重新导入", RED)
                self.log(val)
            elif msg.kind == "end":
                end, test = val
                self.busy = False
                if not test and end != "已暂停":
                    self.paused = False
                if test and end in ("测试失败", "已停止"):
                    self.status("连接未确认", MUTED)
                self.controls()
                self.phase.configure(text=end)
                self.log(end)
                if not test:
                    self.query_library(root=self.task_root)
                if end == "已暂停":
                    messagebox.showwarning("访问验证",
                        "站点要求验证或会话已过期。请打开浏览器，正常完成验证后重新导入会话。\n"
                        "点击「继续采集」将按当前条件重新查询，并跳过已保存的文章。", parent=self)
        self.after(100, self._poll)

    def _close(self):
        self.stop.set()
        self.destroy()
