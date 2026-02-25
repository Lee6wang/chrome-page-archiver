"""
gui_app.py - Tkinter GUI for the Chrome archiving tool.
All Tkinter operations happen on the main thread.
Background work posts to a queue.Queue; the main thread polls via root.after().
"""

import logging
import os
import queue
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Optional

from chrome_client import ChromeClient, ChromeConnectionError, TabInfo
from crawler import CrawlConfig, CrawlEngine, PageResult

logger = logging.getLogger(__name__)

# Treeview column definitions: (id, heading, width, anchor)
_TV_COLUMNS = [
    ("index",  "#",      45,  "center"),
    ("title",  "标题",   260,  "w"),
    ("url",    "URL",    320,  "w"),
    ("depth",  "深度",    50,  "center"),
    ("status", "状态",    70,  "center"),
]

# Tag colours for Treeview rows
_TAG_COLOURS = {
    "ok":       "#006600",
    "timeout":  "#CC6600",
    "error":    "#CC0000",
    "asset_ok": "#005599",
}


class ArchiveApp:
    """Main application widget that owns the entire UI."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.client = ChromeClient()
        self._tabs: list[TabInfo] = []
        self._worker_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._q: queue.Queue = queue.Queue()

        self._build_ui()
        self.root.after(100, self._poll_queue)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        # Row weights: rows 4 and 5 expand
        for r, w in [(0, 0), (1, 0), (2, 0), (3, 0), (4, 2), (5, 1)]:
            self.root.rowconfigure(r, weight=w)

        self._build_connection_frame(row=0)
        self._build_tabs_frame(row=1)
        self._build_params_frame(row=2)
        self._build_control_frame(row=3)
        self._build_results_frame(row=4)
        self._build_log_frame(row=5)

    # Row 0 ─ Chrome 连接
    def _build_connection_frame(self, row: int) -> None:
        lf = ttk.LabelFrame(self.root, text="Chrome 连接", padding=6)
        lf.grid(row=row, column=0, sticky="ew", padx=8, pady=(8, 4))
        lf.columnconfigure(3, weight=1)

        # Line 0: host / port / connect / status
        ttk.Label(lf, text="Host:").grid(row=0, column=0, sticky="e")
        self._host_var = tk.StringVar(value="127.0.0.1")
        ttk.Entry(lf, textvariable=self._host_var, width=14).grid(
            row=0, column=1, padx=(2, 8))

        ttk.Label(lf, text="Port:").grid(row=0, column=2, sticky="e")
        self._port_var = tk.StringVar(value="9222")
        ttk.Entry(lf, textvariable=self._port_var, width=7).grid(
            row=0, column=3, padx=(2, 8), sticky="w")

        self._connect_btn = ttk.Button(lf, text="连接 Chrome", command=self._on_connect)
        self._connect_btn.grid(row=0, column=4, padx=(0, 8))

        self._conn_status_var = tk.StringVar(value="未连接")
        ttk.Label(lf, textvariable=self._conn_status_var, foreground="gray").grid(
            row=0, column=5, sticky="w")

        # Line 1: launch debug Chrome
        ttk.Label(lf, text="用户数据目录:").grid(row=1, column=0, sticky="e", pady=(6, 0))
        self._profile_dir_var = tk.StringVar(value=r"C:\ChromeDebugProfile")
        ttk.Entry(lf, textvariable=self._profile_dir_var, width=30).grid(
            row=1, column=1, columnspan=3, sticky="ew", padx=(2, 8), pady=(6, 0))
        self._launch_btn = ttk.Button(
            lf, text="启动调试版 Chrome", command=self._on_launch_chrome)
        self._launch_btn.grid(row=1, column=4, pady=(6, 0))

    # Row 1 ─ 标签页列表
    def _build_tabs_frame(self, row: int) -> None:
        lf = ttk.LabelFrame(self.root, text="已开启标签页", padding=6)
        lf.grid(row=row, column=0, sticky="ew", padx=8, pady=4)
        lf.columnconfigure(0, weight=1)

        frame = ttk.Frame(lf)
        frame.grid(row=0, column=0, sticky="ew")
        frame.columnconfigure(0, weight=1)

        scrollbar = ttk.Scrollbar(frame, orient="vertical")
        self._tabs_listbox = tk.Listbox(
            frame, height=6, yscrollcommand=scrollbar.set,
            selectmode="browse", activestyle="dotbox",
        )
        scrollbar.config(command=self._tabs_listbox.yview)
        self._tabs_listbox.grid(row=0, column=0, sticky="ew")
        scrollbar.grid(row=0, column=1, sticky="ns")

        self._refresh_btn = ttk.Button(lf, text="刷新标签页", command=self._on_refresh_tabs)
        self._refresh_btn.grid(row=0, column=1, padx=(8, 0), sticky="n")

    # Row 2 ─ 爬取参数
    def _build_params_frame(self, row: int) -> None:
        lf = ttk.LabelFrame(self.root, text="爬取参数", padding=6)
        lf.grid(row=row, column=0, sticky="ew", padx=8, pady=4)
        for c in range(6):
            lf.columnconfigure(c, weight=0)
        lf.columnconfigure(5, weight=1)

        # Line 1: depth / max_pages
        ttk.Label(lf, text="最大深度:").grid(row=0, column=0, sticky="e", padx=(0, 2))
        self._depth_var = tk.IntVar(value=2)
        ttk.Spinbox(lf, from_=0, to=10, textvariable=self._depth_var, width=5).grid(
            row=0, column=1, padx=(0, 12), sticky="w")

        ttk.Label(lf, text="最大页面数:").grid(row=0, column=2, sticky="e", padx=(0, 2))
        self._max_pages_var = tk.IntVar(value=50)
        ttk.Spinbox(lf, from_=1, to=9999, textvariable=self._max_pages_var, width=6).grid(
            row=0, column=3, padx=(0, 12), sticky="w")

        # Line 2: wait / timeout
        ttk.Label(lf, text="额外等待(s):").grid(row=1, column=0, sticky="e", padx=(0, 2))
        self._extra_wait_var = tk.StringVar(value="1.5")
        ttk.Entry(lf, textvariable=self._extra_wait_var, width=6).grid(
            row=1, column=1, padx=(0, 12), sticky="w")

        ttk.Label(lf, text="超时(s):").grid(row=1, column=2, sticky="e", padx=(0, 2))
        self._timeout_var = tk.StringVar(value="15")
        ttk.Entry(lf, textvariable=self._timeout_var, width=6).grid(
            row=1, column=3, padx=(0, 12), sticky="w")

        # Line 3: checkboxes
        self._export_pdf_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(lf, text="导出 PDF 附件", variable=self._export_pdf_var).grid(
            row=2, column=0, columnspan=2, sticky="w")

        self._download_assets_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(lf, text="下载静态文件（图片/zip等）到 assets/",
                        variable=self._download_assets_var).grid(
            row=2, column=2, columnspan=3, sticky="w")

        # Line 4: output dir
        ttk.Label(lf, text="输出目录:").grid(row=3, column=0, sticky="e", padx=(0, 2))
        self._output_dir_var = tk.StringVar(value="")
        out_entry = ttk.Entry(lf, textvariable=self._output_dir_var, state="readonly")
        out_entry.grid(row=3, column=1, columnspan=4, sticky="ew", padx=(0, 4))
        ttk.Button(lf, text="浏览...", command=self._on_browse_output).grid(
            row=3, column=5, sticky="w")

    # Row 3 ─ 控制
    def _build_control_frame(self, row: int) -> None:
        frame = ttk.Frame(self.root, padding=(8, 4))
        frame.grid(row=row, column=0, sticky="ew")
        frame.columnconfigure(3, weight=1)

        self._start_btn = ttk.Button(frame, text="开始归档", command=self._on_start)
        self._start_btn.grid(row=0, column=0, padx=(0, 4))

        self._stop_btn = ttk.Button(frame, text="停止", command=self._on_stop,
                                    state="disabled")
        self._stop_btn.grid(row=0, column=1, padx=(0, 12))

        self._progress_label_var = tk.StringVar(value="0/0")
        ttk.Label(frame, textvariable=self._progress_label_var).grid(
            row=0, column=2, padx=(0, 8))

        self._progress_bar = ttk.Progressbar(frame, mode="determinate", length=200)
        self._progress_bar.grid(row=0, column=3, sticky="ew")

    # Row 4 ─ 结果 Treeview
    def _build_results_frame(self, row: int) -> None:
        lf = ttk.LabelFrame(self.root, text="结果", padding=6)
        lf.grid(row=row, column=0, sticky="nsew", padx=8, pady=4)
        lf.rowconfigure(0, weight=1)
        lf.columnconfigure(0, weight=1)

        cols = [c[0] for c in _TV_COLUMNS]
        self._tree = ttk.Treeview(lf, columns=cols, show="headings", height=8)
        for col_id, heading, width, anchor in _TV_COLUMNS:
            self._tree.heading(col_id, text=heading)
            self._tree.column(col_id, width=width, anchor=anchor, stretch=(col_id == "title"))

        # Configure colour tags
        for tag, colour in _TAG_COLOURS.items():
            self._tree.tag_configure(tag, foreground=colour)

        vsb = ttk.Scrollbar(lf, orient="vertical", command=self._tree.yview)
        hsb = ttk.Scrollbar(lf, orient="horizontal", command=self._tree.xview)
        self._tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)

        self._tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")

    # Row 5 ─ 日志
    def _build_log_frame(self, row: int) -> None:
        lf = ttk.LabelFrame(self.root, text="日志", padding=6)
        lf.grid(row=row, column=0, sticky="nsew", padx=8, pady=(4, 8))
        lf.rowconfigure(0, weight=1)
        lf.columnconfigure(0, weight=1)

        self._log_text = scrolledtext.ScrolledText(
            lf, height=8, state="disabled",
            wrap="word", font=("Consolas", 9),
        )
        self._log_text.grid(row=0, column=0, sticky="nsew")

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def _find_chrome(self) -> str | None:
        """Return path to chrome.exe, or None if not found."""
        candidates = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%PROGRAMFILES(X86)%\Google\Chrome\Application\chrome.exe"),
        ]
        for path in candidates:
            if os.path.isfile(path):
                return path
        return None

    def _on_launch_chrome(self) -> None:
        chrome_path = self._find_chrome()
        if not chrome_path:
            messagebox.showerror(
                "找不到 Chrome",
                "未能自动找到 chrome.exe。\n"
                "请确认 Google Chrome 已安装，或手动修改代码中的路径。"
            )
            return

        port = self._port_var.get().strip() or "9222"
        profile_dir = self._profile_dir_var.get().strip() or r"C:\ChromeDebugProfile"

        try:
            subprocess.Popen(
                [
                    chrome_path,
                    f"--remote-debugging-port={port}",
                    f"--user-data-dir={profile_dir}",
                ],
                # detach so closing the tool doesn't kill Chrome
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                close_fds=True,
            )
            self._log_append(
                f"已启动调试版 Chrome（port={port}, profile={profile_dir}）\n"
                f"  路径: {chrome_path}"
            )
        except Exception as exc:
            messagebox.showerror("启动失败", str(exc))
            self._log_append(f"Chrome 启动失败: {exc}")

    def _on_connect(self) -> None:
        host = self._host_var.get().strip()
        port_str = self._port_var.get().strip()
        try:
            port = int(port_str)
        except ValueError:
            messagebox.showerror("错误", f"端口号无效: {port_str!r}")
            return

        self._connect_btn.config(state="disabled")
        self._conn_status_var.set("连接中…")
        self.client.disconnect()
        self.client = ChromeClient(host=host, port=port)

        def _worker():
            try:
                self.client.connect()
                self._q.put(("connect_ok", host, port))
            except ChromeConnectionError as exc:
                self._q.put(("connect_fail", str(exc)))

        threading.Thread(target=_worker, daemon=True, name="ConnectWorker").start()

    def _on_refresh_tabs(self) -> None:
        if not self.client.is_connected():
            messagebox.showwarning("未连接", "请先连接 Chrome。")
            return
        self._refresh_btn.config(state="disabled")

        def _worker():
            try:
                tabs = self.client.list_tabs()
                self._q.put(("tabs_ok", tabs))
            except Exception as exc:
                self._q.put(("tabs_fail", str(exc)))

        threading.Thread(target=_worker, daemon=True, name="TabsWorker").start()

    def _on_browse_output(self) -> None:
        directory = filedialog.askdirectory(title="选择输出目录")
        if directory:
            self._output_dir_var.set(directory)

    def _on_start(self) -> None:
        # Validate
        if not self.client.is_connected():
            messagebox.showwarning("未连接", "请先连接 Chrome。")
            return

        sel = self._tabs_listbox.curselection()
        if not sel:
            messagebox.showwarning("未选择", "请在标签页列表中选择一个起始页面。")
            return
        tab = self._tabs[sel[0]]

        output_dir = self._output_dir_var.get().strip()
        if not output_dir:
            messagebox.showwarning("未设置", "请选择输出目录。")
            return

        try:
            extra_wait = float(self._extra_wait_var.get())
            wait_timeout = float(self._timeout_var.get())
        except ValueError:
            messagebox.showerror("参数错误", "额外等待和超时必须为数字。")
            return

        config = CrawlConfig(
            start_url=tab.url,
            output_dir=output_dir,
            max_depth=self._depth_var.get(),
            max_pages=self._max_pages_var.get(),
            wait_timeout=wait_timeout,
            extra_wait=extra_wait,
            export_pdf=self._export_pdf_var.get(),
            download_assets=self._download_assets_var.get(),
        )

        # Switch Chrome to the selected tab first
        self._log_append(f"Switching to tab: {tab.title!r}")
        switched = self.client.switch_to_tab(tab)
        if not switched:
            self._log_append("Warning: could not switch to tab, will navigate directly.")

        # Reset UI state
        self._stop_event.clear()
        self._tree.delete(*self._tree.get_children())
        self._progress_bar["value"] = 0
        self._progress_bar["maximum"] = config.max_pages
        self._progress_label_var.set(f"0/{config.max_pages}")
        self._start_btn.config(state="disabled")
        self._stop_btn.config(state="normal")

        engine = CrawlEngine(self.client, config, self._q, self._stop_event)
        self._worker_thread = threading.Thread(
            target=engine.run, daemon=True, name="CrawlWorker"
        )
        self._worker_thread.start()
        self._log_append(f"Crawl started. Start URL: {tab.url}")

    def _on_stop(self) -> None:
        self._stop_event.set()
        self._log_append("Stop requested…")
        self._stop_btn.config(state="disabled")

    # ------------------------------------------------------------------
    # Queue polling (main thread)
    # ------------------------------------------------------------------

    def _poll_queue(self) -> None:
        try:
            while True:
                msg = self._q.get_nowait()
                self._handle_message(msg)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_queue)

    def _handle_message(self, msg: tuple) -> None:
        kind = msg[0]

        if kind == "connect_ok":
            _, host, port = msg
            self._conn_status_var.set("已连接")
            self._connect_btn.config(state="normal")
            self._log_append(f"Connected to Chrome at {host}:{port}")
            self._on_refresh_tabs()

        elif kind == "connect_fail":
            self._conn_status_var.set("连接失败")
            self._connect_btn.config(state="normal")
            self._log_append(f"Connection failed: {msg[1]}")
            messagebox.showerror("连接失败", msg[1])

        elif kind == "tabs_ok":
            tabs = msg[1]
            self._tabs = tabs
            self._tabs_listbox.delete(0, "end")
            for tab in tabs:
                self._tabs_listbox.insert("end", tab.display_text())
            self._refresh_btn.config(state="normal")
            self._log_append(f"Found {len(tabs)} tab(s).")

        elif kind == "tabs_fail":
            self._refresh_btn.config(state="normal")
            messagebox.showerror("错误", f"无法获取标签页列表:\n{msg[1]}")

        elif kind == "log":
            self._log_append(msg[1])

        elif kind == "page_done":
            result: PageResult = msg[1]
            self._add_tree_row(result)

        elif kind == "progress":
            current, total = msg[1], msg[2]
            self._progress_bar["value"] = current
            self._progress_bar["maximum"] = total
            self._progress_label_var.set(f"{current}/{total}")

        elif kind == "crawl_done":
            results: list[PageResult] = msg[1]
            ok = sum(1 for r in results if r.status == "ok")
            self._log_append(
                f"Crawl finished. Total: {len(results)}, OK: {ok}, "
                f"Errors: {len(results) - ok}"
            )
            self._start_btn.config(state="normal")
            self._stop_btn.config(state="disabled")
            self._progress_label_var.set(f"{len(results)}/{len(results)}")

    # ------------------------------------------------------------------
    # Treeview helpers
    # ------------------------------------------------------------------

    def _add_tree_row(self, result: PageResult) -> None:
        if result.type == "asset":
            label = os.path.basename(result.local_path) if result.local_path else result.url
            tag = "asset_ok" if result.status == "ok" else "error"
            values = (
                result.index,
                f"[asset] {label}",
                result.url,
                result.depth,
                result.status,
            )
        else:
            tag = result.status if result.status in _TAG_COLOURS else "error"
            values = (
                result.index,
                result.title or result.url,
                result.url,
                result.depth,
                result.status,
            )
        self._tree.insert("", "end", values=values, tags=(tag,))
        # Auto-scroll to last row
        children = self._tree.get_children()
        if children:
            self._tree.see(children[-1])

    # ------------------------------------------------------------------
    # Log helpers
    # ------------------------------------------------------------------

    def _log_append(self, message: str) -> None:
        self._log_text.config(state="normal")
        self._log_text.insert("end", message + "\n")
        self._log_text.see("end")
        self._log_text.config(state="disabled")
