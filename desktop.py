"""MiniToo Desktop Companion for Windows."""
import argparse
import ctypes
from datetime import datetime
import json
from pathlib import Path
from queue import Empty, Queue
import re
import subprocess
import sys
from time import monotonic
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import uuid

from PIL import Image, ImageDraw, ImageTk
import win32api
import win32com.client
import win32con
import win32event
import win32gui

from antigravity_quota import detect_desktop, locate_official_cli
from classic_inquiry import discover_devices
from content import expired, percent, tr, window_label
from engine import DataWorker, Plan, ScreenWorker, selected_address
from quota import codex_path, QuotaError
from settings import defaults, load_settings, save_settings, state_dir, group_enabled, group_gate

TITLE = "MiniToo Desktop Companion"
VERSION = "1.0.0-rc2"
BG, PANEL, LINE = "#0B1424", "#152338", "#30425C"
TEXT, MUTED, ACCENT = "#EDF5FF", "#A8BBCD", "#70DBEC"
PAGES = {"quota": ("AI quotas", "AI 额度总览"), "codex": ("Codex quotas", "Codex 独立额度"),
         "antigravity": ("Antigravity quotas", "Antigravity 独立额度"),
         "hardware": ("PC status", "硬件监控"), "clock": ("Date and time", "日期与时间")}
SELECTIONS = {"@gemini": "Gemini Models", "@claude": "Claude / GPT (shared)",
              "@future": "Future Antigravity groups"}


def icon_file(directory):
    target = directory / "screen.ico"
    if not target.exists():
        directory.mkdir(parents=True, exist_ok=True)
        image = Image.new("RGBA", (64, 64))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((3, 3, 61, 61), 12, fill=BG, outline=ACCENT, width=3)
        draw.rounded_rectangle((13, 15, 51, 41), 5, fill=PANEL, outline=ACCENT, width=2)
        for x, y, color in ((21, 28, ACCENT), (29, 22, "#75DEB3"), (37, 26, "#FFD09E")):
            draw.rectangle((x, y, x+4, 35), fill=color)
        draw.line((23, 49, 41, 49), fill=ACCENT, width=3)
        image.save(target, sizes=[(16, 16), (32, 32), (48, 48), (64, 64)])
    return target


def startup_shortcut():
    shell = win32com.client.Dispatch("WScript.Shell")
    return shell, Path(shell.SpecialFolders("Startup")) / f"{TITLE} RC2.lnk"


def set_startup(enabled, icon_path):
    shell, path = startup_shortcut()
    if not enabled:
        path.unlink(missing_ok=True)
        return
    link = shell.CreateShortcut(str(path))
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):
        target, args = exe, ["--tray"]
    else:
        target = exe.with_name("pythonw.exe")
        args = [str(Path(__file__).resolve()), "--tray"]
    link.TargetPath = str(target)
    link.Arguments = subprocess.list2cmdline(args)
    link.WorkingDirectory = str(exe.parent if getattr(sys, "frozen", False) else Path(__file__).parent)
    link.IconLocation = str(icon_path) + ",0"
    link.Save()


def unregister(directory):
    set_startup(False, directory / "screen.ico")
    for filename in ("settings.json", "screen.ico"):
        (directory / filename).unlink(missing_ok=True)
    if directory.is_dir() and not any(directory.iterdir()):
        directory.rmdir()


class Tray:
    def __init__(self, app, icon):
        self.app = app
        self.message = win32con.WM_APP + 10
        self.icon = win32gui.LoadImage(0, str(icon), win32con.IMAGE_ICON, 0, 0,
                                       win32con.LR_LOADFROMFILE | win32con.LR_DEFAULTSIZE)
        wc = win32gui.WNDCLASS()
        wc.hInstance = win32api.GetModuleHandle(None)
        wc.lpszClassName = "MiniTooCompanionV1.Tray"
        self.window_class = wc.lpszClassName
        self.window_module = wc.hInstance
        wc.lpfnWndProc = {self.message: self.on_click,
                          win32gui.RegisterWindowMessage("TaskbarCreated"): self.add,
                          0x0218: self.power}
        win32gui.RegisterClass(wc)
        self.hwnd = win32gui.CreateWindow(wc.lpszClassName, TITLE, 0, 0, 0, 0, 0, 0, 0, wc.hInstance, None)
        self.item = (self.hwnd, 1, win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP,
                     self.message, self.icon, TITLE)
        self.add()

    def add(self, *args):
        win32gui.Shell_NotifyIcon(win32gui.NIM_ADD, self.item)
        return 0

    def power(self, hwnd, msg, code, info):
        if code in (0x0007, 0x0012):
            self.app.root.after(1800, self.app.wake)
        return 1

    def on_click(self, hwnd, msg, wparam, lparam):
        if lparam == win32con.WM_LBUTTONUP:
            self.app.show()
        elif lparam == win32con.WM_RBUTTONUP:
            menu = win32gui.CreatePopupMenu()
            commands = [(self.app.t("Open", "打开"), self.app.show),
                        (self.app.t("Pause / resume", "暂停 / 继续"), self.app.toggle_pause),
                        (self.app.t("Quit", "退出"), self.app.exit)]
            try:
                for index, (name, _) in enumerate(commands, 1):
                    win32gui.AppendMenu(menu, win32con.MF_STRING, index, name)
                x, y = win32gui.GetCursorPos()
                win32gui.SetForegroundWindow(hwnd)
                choice = win32gui.TrackPopupMenu(menu, win32con.TPM_RETURNCMD | win32con.TPM_RIGHTBUTTON,
                                                x, y, 0, hwnd, None)
                if choice:
                    commands[choice-1][1]()
                win32gui.PostMessage(hwnd, win32con.WM_NULL, 0, 0)
            finally:
                win32gui.DestroyMenu(menu)
        return 0

    def close(self):
        win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (self.hwnd, 1))
        win32gui.DestroyWindow(self.hwnd)
        win32gui.UnregisterClass(self.window_class, self.window_module)
        win32gui.DestroyIcon(self.icon)


class App:
    def __init__(self, root, path, icon, activate, hidden=False, demo=False):
        self.root, self.path, self.icon, self.activate, self.demo = root, path, icon, activate, demo
        self.config = defaults() if demo else load_settings(path)
        if demo:
            self.config["language"] = "en"
        elif self.config["language"] == "auto":
            language = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            self.config["language"] = "zh" if language & 0x3ff == 4 else "en"
        self.next_language = self.config["language"]
        self.plan = Plan(self.config)
        self.events = Queue()
        self.connected, self.paused, self.exiting = False, False, False
        self.screen_fault = False
        self.sequence = self.picture = None
        self.view_at = self.wake_at = 0
        self.status = tk.StringVar(value=self.t("Preview only", "本地预览"))
        self.pause_text = tk.StringVar(value=self.t("Pause", "暂停"))
        self.preview_status = tk.StringVar(value="")
        self.devices = {}
        self.discovered_groups = {}
        self.button_vars = {}
        self.wizard = None
        self.build()
        self.tray = Tray(self, icon)
        self.screen = None if demo else ScreenWorker(self.events_report)
        self.data = None if demo else DataWorker(lambda: dict(self.config), self.events_report)
        if demo:
            self.set_demo()
        if hidden:
            root.withdraw()
        root.protocol("WM_DELETE_WINDOW", root.withdraw)
        root.bind("<F5>", lambda _: self.plan.request_refresh())
        if not demo and not self.config["configured"] and not hidden:
            root.after(100, self.open_wizard)
        if self.config["configured"] and self.config["auto_connect"] and not demo:
            root.after(500, lambda: self.connect(quiet=True))
        root.after(100, self.tick)

    def t(self, en, zh):
        return tr(self.config["language"], en, zh)

    def build(self):
        root = self.root
        root.geometry("1020x735")
        root.minsize(935, 685)
        root.title(TITLE + (" — DEMO" if self.demo else ""))
        root.configure(bg=BG)
        root.iconbitmap(str(self.icon))
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("TFrame", background=PANEL)
        style.configure("TLabel", background=PANEL, foreground=TEXT)
        style.configure("TButton", background=LINE, foreground=TEXT, relief="flat",
                        bordercolor=LINE, lightcolor=LINE, darkcolor=LINE, padding=(9, 5))
        style.map("TButton", background=[("active", "#3C5877"), ("pressed", "#254662")],
                  foreground=[("disabled", MUTED)])
        style.configure("TCheckbutton", background=PANEL, foreground=TEXT, padding=3)
        style.map("TCheckbutton", background=[("active", PANEL)])
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=PANEL, foreground=TEXT, padding=(16, 10))
        style.map("TNotebook.Tab", foreground=[("selected", BG)], background=[("selected", ACCENT)])
        style.configure("Treeview", background=BG, fieldbackground=BG, foreground=TEXT,
                        rowheight=30, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE)
        style.map("Treeview", background=[("selected", "#264661")], foreground=[("selected", TEXT)])
        style.configure("Treeview.Heading", background=LINE, foreground=TEXT, relief="flat",
                        bordercolor=LINE, lightcolor=LINE, darkcolor=LINE)
        header = tk.Frame(root, bg=BG, padx=22, pady=14)
        header.pack(fill="x")
        self.label(header, "MiniToo", size=25, color=TEXT, bg=BG).pack(side="left")
        self.label(header, self.t("Desktop Companion", "桌面伴侣"), bg=BG).pack(side="left", padx=12)
        for text, handler, variable in (
            (self.t("Quit", "退出"), self.exit, None),
            (self.t("Pause", "暂停"), self.toggle_pause, self.pause_text),
            (self.t("Connect & show", "连接并上屏"), self.connect, None),
        ):
            ttk.Button(header, text=text, textvariable=variable, command=handler).pack(side="right", padx=4)
        self.tabs = ttk.Notebook(root)
        self.tabs.pack(fill="both", expand=True, padx=22)
        for attribute, title, builder in (
            ("page_tab", self.t("Pages", "页面"), self.build_pages),
            ("quota_tab", self.t("Quota sources", "额度数据源"), self.build_sources),
            ("settings_tab", self.t("Settings", "设置"), self.build_settings),
        ):
            frame = tk.Frame(self.tabs, bg=PANEL, padx=14, pady=12)
            setattr(self, attribute, frame)
            self.tabs.add(frame, text=title)
            builder(frame)
        self.label(root, variable=self.status, bg=BG, size=10).pack(anchor="w", padx=22, pady=10)

    def label(self, parent, text="", *, variable=None, bg=PANEL, color=MUTED, size=11):
        return tk.Label(parent, text=text, textvariable=variable, bg=bg, fg=color,
                        font=("Segoe UI", size), anchor="w")

    def build_pages(self, frame):
        left = tk.Frame(frame, bg=PANEL)
        right = tk.Frame(frame, bg=PANEL)
        right.pack(side="right", fill="y")
        left.pack(side="left", fill="both", expand=True, padx=(0, 16))
        self.page_list = ttk.Treeview(left, columns=("page", "time", "enabled"), show="headings",
                                      selectmode="browse")
        for key, title, width in (
            ("page", self.t("LCD page", "屏幕页面"), 210),
            ("time", self.t("Seconds", "秒数"), 60),
            ("enabled", self.t("Enabled", "启用"), 60),
        ):
            self.page_list.heading(key, text=title, anchor="w")
            self.page_list.column(key, width=width, stretch=key == "page")
        self.page_list.pack(fill="both", expand=True)
        self.page_list.bind("<Double-Button-1>", lambda _: self.choose_page())
        self.page_list.bind("<<TreeviewSelect>>", self.show_duration)
        buttons = ttk.Frame(left)
        buttons.pack(fill="x", pady=(10, 2))
        for title, command in (
            (self.t("Show", "显示"), self.choose_page), (self.t("Enable / disable", "启用 / 禁用"), self.toggle_page),
            ("↑", lambda: self.move(-1)), ("↓", lambda: self.move(1)),
            (self.t("Add image", "添加图片"), self.add_image), (self.t("Remove", "移除"), self.remove_image),
        ):
            ttk.Button(buttons, text=title, command=command).pack(side="left", padx=2)
        bar = ttk.Frame(left)
        bar.pack(fill="x", pady=7)
        self.duration = tk.StringVar(value="45")
        ttk.Entry(bar, textvariable=self.duration, width=6).pack(side="left")
        ttk.Button(bar, text=self.t("Save duration", "保存停留时间"), command=self.save_duration).pack(side="left", padx=4)
        self.rotate = tk.BooleanVar(value=self.config["rotate"])
        ttk.Checkbutton(bar, text=self.t("Auto rotate", "自动轮播"), variable=self.rotate,
                        command=self.change_rotation).pack(side="right")
        self.label(right, self.t("LCD preview", "屏幕预览"), size=16, color=TEXT).pack(anchor="w", pady=(0, 8))
        self.screen_preview = tk.Label(right, bg="#070E1A", relief="flat", padx=7, pady=7)
        self.screen_preview.pack()
        self.label(right, variable=self.preview_status).pack(anchor="w", pady=8)
        self.load_pages()

    def build_sources(self, frame):
        top = tk.Frame(frame, bg=PANEL)
        top.pack(fill="x", pady=(0, 9))
        self.codex_enabled = tk.BooleanVar(value=self.config["codex_enabled"])
        ttk.Checkbutton(top, text="OpenAI Codex", variable=self.codex_enabled,
                        command=self.update_sources).grid(row=0, column=0, sticky="w", padx=(0, 12))
        self.agy_enabled = tk.BooleanVar(value=self.config["agy_enabled"])
        ttk.Checkbutton(top, text="Google Antigravity", variable=self.agy_enabled,
                        command=self.update_sources).grid(row=1, column=0, sticky="w", padx=(0, 12))
        self.source_checks = ttk.Frame(top)
        self.source_checks.grid(row=0, column=1, rowspan=2, sticky="ew")
        self.refresh_sources()
        self.quota_table = ttk.Treeview(frame, columns=("model", "window", "remaining", "reset", "last"),
                                        show="headings")
        for key, en, zh, width in (
            ("model", "Model or shared group", "模型或共享组", 238),
            ("window", "Window", "窗口", 96), ("remaining", "Remaining", "剩余", 110),
            ("reset", "Resets", "恢复时间", 145), ("last", "Updated / source", "更新时间 / 来源", 210),
        ):
            self.quota_table.heading(key, text=self.t(en, zh), anchor="w")
            self.quota_table.column(key, width=width, anchor="w")
        self.quota_table.pack(fill="both", expand=True)
        self.quota_table.tag_configure("stale", foreground="#FFD09E")
        self.provider_status = tk.StringVar()
        self.label(frame, variable=self.provider_status, size=10).pack(anchor="w", pady=8)

    def build_settings(self, frame):
        self.device_value = tk.StringVar(value=self.config["address"])
        self.device_input = ttk.Combobox(frame, textvariable=self.device_value, width=54)
        self.add_setting(frame, 0, self.t("Windows Bluetooth device", "Windows 蓝牙设备"), self.device_input)
        ttk.Button(frame, text=self.t("Discover", "发现设备"), command=self.find_devices).grid(row=0, column=2)
        self.paths = {}
        for row, (key, label) in enumerate((("codex", "Codex EXE"), ("agy", "Antigravity CLI EXE")), 1):
            value = tk.StringVar(value=self.config[key])
            self.paths[key] = value
            self.add_setting(frame, row, label, ttk.Entry(frame, textvariable=value, width=57))
            ttk.Button(frame, text=self.t("Browse", "浏览"),
                       command=lambda v=value: self.pick_exe(v)).grid(row=row, column=2)
        self.fields = {}
        for row, (key, label) in enumerate((
            ("refresh", self.t("Quota poll interval (s)", "额度查询间隔（秒）")),
            ("hardware_refresh", self.t("PC status refresh (s)", "硬件状态刷新（秒）")),
            ("threshold", self.t("Low quota alert (%)", "低额度提醒（%）")),
        ), 3):
            var = tk.StringVar(value=str(self.config[key]))
            self.fields[key] = var
            self.add_setting(frame, row, label, ttk.Entry(frame, textvariable=var, width=12))
        self.language = tk.StringVar(value=self.config["language"])
        self.add_setting(frame, 6, self.t("Language (restart to apply)", "语言（重启软件后生效）"),
                         ttk.Combobox(frame, textvariable=self.language, values=("en", "zh"), state="readonly"))
        self.flags = {}
        for row, (key, title) in enumerate((
            ("auto_connect", self.t("Connect automatically when Windows already has the device", "Windows 已连接设备时自动连接屏幕")),
            ("autostart", self.t("Start in the tray at Windows sign-in", "登录 Windows 后启动到托盘")),
            ("use_existing_ants_proxy", self.t("Reuse an existing Antigravity local proxy", "沿用 Antigravity 已运行的本地代理")),
        ), 7):
            var = tk.BooleanVar(value=self.config[key])
            self.flags[key] = var
            ttk.Checkbutton(frame, text=title, variable=var).grid(row=row, column=0, columnspan=3, sticky="w", pady=5)
        for column, (title, handler) in enumerate((
            (self.t("Save settings", "保存设置"), self.apply_settings),
            (self.t("Setup wizard", "首次使用向导"), self.open_wizard),
            (self.t("Disconnect screen", "断开屏幕"), self.disconnect),
        )):
            ttk.Button(frame, text=title, command=handler).grid(row=11, column=column, sticky="w", pady=14)

    def add_setting(self, frame, row, label, widget):
        self.label(frame, label).grid(row=row, column=0, sticky="w", padx=(0, 12), pady=6)
        widget.grid(row=row, column=1, sticky="w", padx=(0, 8), pady=6)

    def pick_exe(self, field):
        picked = filedialog.askopenfilename(parent=self.root, filetypes=[("Windows EXE", "*.exe")])
        if picked:
            field.set(picked)

    def find_devices(self):
        try:
            rows = discover_devices()
        except OSError:
            rows = []
        self.devices = {f'{row["name"]} ({row["address"]})': row["address"] for row in rows}
        self.device_input["values"] = tuple(self.devices)
        if len(rows) == 1 and not self.device_value.get():
            self.device_value.set(next(iter(self.devices)))
        self.status.set(self.t(f"Windows found {len(rows)} MiniToo device(s)", f"Windows 检测到 {len(rows)} 台 MiniToo"))
        return rows

    def apply_settings(self):
        if self.demo:
            return False
        try:
            raw = self.device_value.get()
            address = re.sub(r"[:-]", "", self.devices.get(raw, raw)).strip().upper()
            if address and not re.fullmatch(r"[0-9A-F]{12}", address):
                raise ValueError(self.t("Enter a valid 12-digit Classic address", "请输入有效的 12 位经典蓝牙地址"))
            values = {key: int(var.get()) for key, var in self.fields.items()}
            for key, lo, hi in (("refresh", 30, 3600), ("hardware_refresh", 10, 600), ("threshold", 0, 100)):
                if not lo <= values[key] <= hi:
                    raise ValueError(f"{key}: {lo}–{hi}")
            paths = {key: field.get().strip() for key, field in self.paths.items()}
            for path in filter(None, paths.values()):
                if not Path(path).is_absolute() or not Path(path).is_file() or Path(path).suffix.lower() != ".exe":
                    raise ValueError(self.t("Select an installed official EXE", "请选择已安装的官方 EXE"))
            flags = {key: var.get() for key, var in self.flags.items()}
            if flags["autostart"] != self.config["autostart"]:
                set_startup(flags["autostart"], self.icon)
            self.config.update(values, **paths, **flags, address=address)
            self.next_language = self.language.get()
            self.save()
            self.status.set(self.t("Settings saved", "设置已保存"))
            return True
        except Exception as error:
            self.status.set(str(error) if isinstance(error, ValueError) else self.t("Could not save settings", "无法保存设置"))
            return False

    def save(self):
        if not self.demo:
            save_settings(self.path, {**self.config, "language": self.next_language})

    def title(self, page):
        return self.t(*PAGES[page["kind"]]) if page["kind"] in PAGES else page["title"]

    def load_pages(self, selection=None):
        self.page_list.delete(*self.page_list.get_children())
        for page in self.config["pages"]:
            self.page_list.insert("", "end", iid=page["id"],
                                  values=(self.title(page), page["seconds"], "✓" if page["enabled"] else ""))
        if selection and self.page_list.exists(selection):
            self.page_list.selection_set(selection)

    def page(self):
        selection = self.page_list.selection()
        return next((p for p in self.config["pages"] if selection and p["id"] == selection[0]), None)

    def show_duration(self, event=None):
        if row := self.page():
            self.duration.set(str(row["seconds"]))

    def save_duration(self):
        if row := self.page():
            try:
                seconds = int(self.duration.get())
                if not 10 <= seconds <= 600:
                    raise ValueError
            except ValueError:
                self.status.set(self.t("Duration must be 10–600 seconds", "停留时间须为 10–600 秒"))
                return
            row["seconds"] = seconds
            self.save()
            self.load_pages(row["id"])

    def choose_page(self):
        if (page := self.page()) and page["enabled"]:
            self.plan.select(page["id"])
            self.plan.request_refresh()

    def toggle_page(self):
        if row := self.page():
            row["enabled"] = not row["enabled"]
            self.plan.last = None
            self.save()
            self.load_pages(row["id"])

    def move(self, delta):
        if row := self.page():
            pages = self.config["pages"]
            index = pages.index(row)
            if 0 <= index + delta < len(pages):
                pages[index], pages[index+delta] = pages[index+delta], pages[index]
                self.save()
                self.load_pages(row["id"])

    def change_rotation(self):
        self.config["rotate"] = self.rotate.get()
        self.save()

    def add_image(self):
        path = filedialog.askopenfilename(parent=self.root,
            filetypes=[("Images", "*.png *.jpg *.jpeg *.bmp *.gif *.webp")])
        if path:
            page = dict(id=uuid.uuid4().hex, kind="image", enabled=True, seconds=30,
                        item=path, title=Path(path).stem)
            self.config["pages"].append(page)
            self.save()
            self.load_pages(page["id"])
            self.plan.select(page["id"])

    def remove_image(self):
        if (row := self.page()) and row["kind"] == "image":
            self.config["pages"].remove(row)
            self.save()
            self.load_pages()

    def refresh_sources(self):
        for child in self.source_checks.winfo_children():
            child.destroy()
        for row in self.plan.data["antigravity"]:
            self.discovered_groups[row["group_id"]] = row["group"]
        known = self.discovered_groups
        labels = {**SELECTIONS, **known}
        self.button_vars = {}
        for index, (key, title) in enumerate(labels.items()):
            if key == "@future":
                title = self.t("Future Antigravity groups", "Antigravity 未来模型组")
            if key == "@claude":
                title = self.t("Claude / GPT shared", "Claude / GPT 共享")
            if key in SELECTIONS and key != "@future" and any(group_gate(name) == key for name in known.values()):
                continue
            gate = group_gate(known[key]) if key in known else key
            value = self.config["agy_sources"].get(key, self.config["agy_sources"].get(gate, False))
            var = tk.BooleanVar(value=value)
            self.button_vars[key] = var
            ttk.Checkbutton(self.source_checks, text=title, variable=var, command=self.update_sources).grid(
                row=index//3, column=index%3, padx=(0, 8), sticky="w")

    def update_sources(self):
        self.config["codex_enabled"] = self.codex_enabled.get()
        self.config["agy_enabled"] = self.agy_enabled.get()
        flags = self.config["agy_sources"].copy()
        flags.update({key: var.get() for key, var in self.button_vars.items()})
        for gate in ("@gemini", "@claude"):
            mapped = {key for key, name in self.discovered_groups.items() if group_gate(name) == gate}
            if mapped:
                flags[gate] = any(flags.get(key, False) for key in mapped)
        self.config["agy_sources"] = flags
        self.plan.last = None
        self.save()
        self.show_quota()

    def show_quota(self):
        rows = self.plan.data["codex"] + self.plan.data["antigravity"]
        current = datetime.now().astimezone()
        self.quota_table.delete(*self.quota_table.get_children())
        for row in rows:
            if not group_enabled(self.config, row):
                continue
            old = expired(row, current)
            reset = datetime.fromisoformat(row["reset"]).strftime("%m-%d %H:%M") if row["reset"] else "—"
            seen = datetime.fromisoformat(row["observed"]).strftime("%H:%M:%S")
            self.quota_table.insert("", "end", values=(
                row["group"], window_label(row["window"], self.config["language"]),
                self.t("STALE", "已过期") if old else percent(row["remaining"]),
                reset, f'{seen} · {row["source"]}',
            ), tags=("stale",) if old else ())
        self.provider_status.set(" · ".join(
            f"{provider}: {reason}" for provider, reason in self.plan.errors.items()
            if provider != "hardware"
        ))

    def open_wizard(self):
        if self.demo:
            return
        if self.wizard and self.wizard.winfo_exists():
            self.wizard.deiconify()
            self.wizard.lift()
            return
        win = self.wizard = tk.Toplevel(self.root)
        win.title(self.t("MiniToo setup", "MiniToo 首次使用"))
        self.find_devices()
        try:
            codex_ok = bool(codex_path(self.config["codex"]))
        except QuotaError:
            codex_ok = False
        agy_ok = bool(locate_official_cli(self.config["agy"]))
        agy_app = detect_desktop()
        detail = self.t(
            "Connect MiniToo-Audio in Windows Settings, then pick a device.\n"
            "Install and sign in to the official clients to read live quotas.\n"
            "Open Quota sources to choose models and Pages to preview the LCD.",
            "请在 Windows 设置连接 MiniToo-Audio，然后选择设备。\n"
            "通过官方客户端安装并登录后可读真实额度。\n"
            "在「额度数据源」勾选模型，在「页面」预览 LCD。")
        ttk.Label(win, text=detail, padding=18, justify="left").pack(anchor="w")
        ttk.Label(win, text=f'Codex     {"✓" if codex_ok else "—"}     Antigravity App     {"✓" if agy_app else "—"}'
                            f'     CLI     {"✓" if agy_ok else "—"}', padding=(18, 2)).pack(anchor="w")
        wizard_state = tk.StringVar()
        ttk.Label(win, textvariable=wizard_state, padding=(18, 8)).pack(anchor="w")
        selection = ttk.Combobox(win, textvariable=self.device_value, values=tuple(self.devices), width=52)
        selection.pack(anchor="w", padx=18, pady=4)
        for key, en, zh in (("autostart", "Start in tray at sign-in", "登录后启动到托盘"),
                            ("auto_connect", "Connect when Windows already has device", "Windows 已连接时自动连接屏幕")):
            ttk.Checkbutton(win, text=self.t(en, zh), variable=self.flags[key]).pack(anchor="w", padx=18)

        def status_check():
            if win.winfo_exists():
                status = []
                for provider in ("codex", "antigravity"):
                    source = self.plan.errors.get(provider) or (
                        self.t("Live quota ready", "真实额度可用") if self.plan.data[provider] else
                        self.t("Waiting for check", "等待检查"))
                    status.append(f"{provider}: {source}")
                wizard_state.set("\n".join(status))
                win.after(650, status_check)

        def finish(send):
            if not self.apply_settings():
                return
            self.config["configured"] = True
            self.save()
            win.destroy()
            self.tabs.select(self.page_tab)
            if send:
                self.connect()

        def preview():
            win.withdraw()
            self.tabs.select(self.page_tab)
            self.plan.select("quota")

        actions = ttk.Frame(win, padding=12)
        actions.pack(fill="x")
        for title, handler in (
            (self.t("Choose sources", "选择数据源"), lambda: (win.withdraw(), self.tabs.select(self.quota_tab))),
            (self.t("Preview", "预览"), preview),
            (self.t("Keep local preview", "仅本地预览"), lambda: finish(False)),
            (self.t("Confirm first send", "确认首次上屏"), lambda: finish(True)),
        ):
            ttk.Button(actions, text=title, command=handler).pack(side="left", padx=4)
        status_check()

    def connect(self, quiet=False):
        if self.demo:
            return
        if not quiet and not self.apply_settings():
            return
        address = selected_address(self.config["address"])
        if not address:
            if not quiet:
                self.status.set(self.t("Connect one MiniToo-Audio in Windows first", "请先在 Windows 连接一台 MiniToo-Audio"))
            return
        self.paused = False
        self.pause_text.set(self.t("Pause", "暂停"))
        self.screen.command("connect", address)

    def disconnect(self):
        if self.screen:
            self.screen.command("disconnect")

    def wake(self):
        if not self.screen or monotonic() - self.wake_at < 10 or self.paused:
            return
        address = selected_address(self.config["address"])
        if address:
            self.wake_at = monotonic()
            self.screen.command("wake", address)

    def toggle_pause(self):
        self.paused = not self.paused
        self.pause_text.set(self.t("Resume", "继续") if self.paused else self.t("Pause", "暂停"))
        if self.screen:
            self.screen.command("pause" if self.paused else "resume")
        if not self.paused:
            self.plan.last = None

    def show(self):
        self.root.deiconify()
        self.root.lift()

    def exit(self):
        self.exiting = True
        if self.screen:
            self.screen.command("exit")
        if self.data:
            self.data.shutdown.set()

    def events_report(self, name, **fields):
        self.events.put((name, fields))

    def tick(self):
        win32gui.PumpWaitingMessages()
        if self.activate and win32event.WaitForSingleObject(self.activate, 0) == 0:
            self.show()
        for _ in range(60):
            try:
                name, fields = self.events.get_nowait()
            except Empty:
                break
            if name in self.plan.data:
                old_groups = {row["group_id"] for row in self.plan.data[name]} if name == "antigravity" else set()
                self.plan.update(name, fields["values"])
                if name == "antigravity" and old_groups != {row["group_id"] for row in fields["values"]}:
                    self.refresh_sources()
            elif name == "unavailable":
                self.plan.errors[fields["provider"]] = fields["reason"]
                if fields["provider"] in ("codex", "antigravity"):
                    self.plan.data[fields["provider"]] = []
            elif name == "state":
                self.connected = fields["value"] == "connected"
                if self.connected:
                    self.plan.last = None
                    self.screen_fault = False
                else:
                    self.sequence = None
                    self.preview_status.set(self.t("Local preview", "本地预览"))
                labels = {"connected": self.t("Screen connected", "屏幕已连接"),
                          "paused": self.t("Paused", "已暂停"),
                          "retry": self.t("Reconnecting", "正在安全重连"),
                          "disconnected": (self.t("Restore the Windows connection, then connect the screen",
                                                  "请恢复 Windows 蓝牙连接，再连接屏幕") if self.screen_fault
                                           else self.t("Screen disconnected", "屏幕未连接"))}
                self.status.set(labels[fields["value"]])
            elif name == "transport_error":
                self.screen_fault = True
                self.preview_status.set(fields["reason"])
            elif name == "image_rejected" and fields["sequence"] == self.sequence:
                self.preview_status.set(self.t("Image exceeds the LCD transfer limit", "图片超出屏幕传输限制"))
            elif name == "image_unchanged" and fields["sequence"] == self.sequence:
                self.preview_status.set(self.t("Screen already current", "屏幕已是当前内容"))
            elif name == "image_skipped" and fields["sequence"] == self.sequence:
                self.preview_status.set(self.t("Skipped the unconfirmed image", "已跳过未确认的画面"))
            elif name == "presented" and fields["sequence"] == self.sequence:
                self.preview_status.set(self.t("Device ACK  ", "设备已确认  ") + datetime.now().strftime("%H:%M:%S"))
        if self.exiting:
            if not any(worker and worker.is_alive() for worker in (self.screen, self.data)):
                self.tray.close()
                self.root.destroy()
                return
        elif not self.paused:
            if result := self.plan.tick():
                key, image = result
                self.picture = ImageTk.PhotoImage(image.resize((320, 256), Image.Resampling.NEAREST))
                self.screen_preview.configure(image=self.picture)
                if self.connected:
                    self.sequence = self.screen.submit(key, image, force=self.plan.manual_emission)
                    self.preview_status.set(self.t("Waiting for device ACK", "等待设备确认"))
                else:
                    self.preview_status.set("DEMO" if self.demo else self.t("Local preview", "本地预览"))
            elif not any(page["enabled"] for page in self.config["pages"]) and self.picture:
                if self.screen:
                    self.screen.clear_pending()
                self.screen_preview.configure(image="")
                self.picture = None
        if monotonic() > self.view_at:
            self.view_at = monotonic() + 1
            self.show_quota()
        self.root.after(120, self.tick)

    def set_demo(self):
        self.config["rotate"] = False
        self.rotate.set(False)
        self.status.set("DEMO · sample values, no external queries")
        now = datetime.now().astimezone().isoformat()
        self.plan.data["codex"] = [dict(provider="Codex", group="Codex", group_id="codex",
            window="10080", remaining=73, reset=None, observed=now, source="DEMO")]
        self.plan.data["antigravity"] = [dict(provider="Antigravity", group=name, group_id=key,
            window=window, remaining=value, reset=None, observed=now, source="DEMO")
            for name, key, window, value in (
                ("Gemini Models", "gemini", "weekly", 82), ("Gemini Models", "gemini", "5h", 94),
                ("Claude and GPT models", "claude", "weekly", 67),
                ("Claude and GPT models", "claude", "5h", 91),
            )]
        self.refresh_sources()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tray", action="store_true")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--unregister", action="store_true", help="Remove this app's Startup shortcut and settings")
    args = parser.parse_args()
    directory = state_dir()
    config = directory / "settings.json"
    if args.unregister:
        ui = tk.Tk()
        ui.withdraw()
        instance = win32event.CreateMutex(None, False, r"Local\MiniTooCompanionV1.Application")
        try:
            running = win32api.GetLastError() == 183
            language = load_settings(config)["language"]
            if running:
                messagebox.showwarning(TITLE, tr(language, "Quit the companion first.", "请先退出桌面伴侣。"))
            elif messagebox.askyesno(TITLE, tr(language,
                    "Remove the companion Startup shortcut and saved settings?", "删除本程序的自启快捷方式和设置？")):
                unregister(directory)
        finally:
            win32api.CloseHandle(instance)
        ui.destroy()
        return
    lock = win32event.CreateMutex(None, False, r"Local\MiniTooCompanionV1.Application")
    duplicate = win32api.GetLastError() == 183
    event = win32event.CreateEvent(None, False, False, r"Local\MiniTooCompanionV1.Activate")
    try:
        if duplicate:
            if not args.tray:
                win32event.SetEvent(event)
            return
        ctypes.windll.user32.SetProcessDPIAware()
        root = tk.Tk()
        if args.tray:
            root.withdraw()
        App(root, config, icon_file(directory), event, hidden=args.tray, demo=args.demo)
        root.mainloop()
    finally:
        win32api.CloseHandle(event)
        win32api.CloseHandle(lock)


if __name__ == "__main__":
    main()
