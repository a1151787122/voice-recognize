"""设置窗口（Tkinter）。

窗口在独立线程中创建并常驻，托盘菜单只需发出“显示”请求，
避免反复创建/销毁 Tk 主循环。
"""

from __future__ import annotations

import logging
import queue
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

from . import __version__, icons
from .asr import AsrError, verify_api_key
from .audio import list_input_devices
from .config import Config, INJECTION_CHOICES, hotkey_label
from .hotkey import (
    format_hotkey,
    is_valid_hotkey,
    key_from_tk_keysym,
    normalize_hotkey,
)

log = logging.getLogger(__name__)

DEVICE_DEFAULT = "系统默认"
API_KEY_URL = "https://platform.deepseek.com/api_keys"

# 配色
BG = "#F3F5F9"
CARD = "#FFFFFF"
FIELD = "#F9FAFC"
TEXT = "#111827"
MUTED = "#6B7280"
SUBTLE = "#9CA3AF"
BORDER = "#DCE3EE"
ACCENT = "#4D6BFE"
ACCENT_ACTIVE = "#3B57E8"
ACCENT_SOFT = "#EEF2FF"
OK_COLOR = "#15803D"
ERROR_COLOR = "#DC2626"

FONT_FAMILY = "Microsoft YaHei UI"
FONT_BASE = (FONT_FAMILY, 10)
FONT_SMALL = (FONT_FAMILY, 9)
FONT_SECTION = (FONT_FAMILY, 10, "bold")
FONT_TITLE = (FONT_FAMILY, 18, "bold")
FONT_SUBTITLE = (FONT_FAMILY, 9)
FONT_BUTTON = (FONT_FAMILY, 10, "bold")


class SettingsWindow:
    def __init__(self, app) -> None:
        self._app = app
        self._queue: queue.Queue = queue.Queue()
        self._ready = threading.Event()
        self._request = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._root: tk.Tk | None = None
        self._icon_photo = None
        self._header_icon = None
        self._verify_in_progress = False

        self._devices: list[str] = []
        self._injection_labels: dict[str, str] = dict(INJECTION_CHOICES)
        self._injection_codes: dict[str, str] = {}
        self._hotkey = "right ctrl"
        self._capturing_hotkey = False
        self._capture_keys: list[str] = []
        self._capture_pressed: set[str] = set()
        self._capture_finish_job = None
        self._api_visible = False

        # 以下控件/变量在 UI 线程中创建，退出时需在同一线程中清理
        self._api_entry = None
        self._show_btn = None
        self._verify_btn = None
        self._status_label = None
        self._hotkey_box = None
        self._device_combo = None
        self._injection_combo = None
        self._var_api_key = None
        self._var_hotkey_display = None
        self._var_device = None
        self._var_injection = None
        self._var_cleanup = None
        self._var_append_space = None
        self._var_auto_enter = None
        self._var_status = None

    # ---- 对外接口（任意线程） --------------------------------------
    def open(self) -> None:
        if self._stop.is_set():
            return
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._ui_main, name="settings-ui", daemon=True
                )
                self._thread.start()
                self._ready.wait(timeout=5.0)
            self._request.set()

    def shutdown(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.5)

    # ---- UI 线程 ---------------------------------------------------
    def _ui_main(self) -> None:
        try:
            root = tk.Tk()
        except Exception:
            log.exception("创建 Tk 设置窗口失败")
            self._ready.set()
            return

        self._root = root
        root.withdraw()
        root.title("SnapCapture 设置")
        root.resizable(False, False)
        root.configure(bg=BG)
        try:
            from PIL import ImageTk

            self._icon_photo = ImageTk.PhotoImage(icons.image_for("idle"))
            root.iconphoto(True, self._icon_photo)
        except Exception:
            log.debug("设置窗口图标加载失败", exc_info=True)

        try:
            self._setup_styles(root)
            self._build(root)
        except Exception:
            log.exception("构建设置窗口失败")
            self._ready.set()
            try:
                root.destroy()
            except Exception:
                pass
            return

        root.protocol("WM_DELETE_WINDOW", self._hide)
        self._ready.set()
        root.after(100, self._poll)
        try:
            root.mainloop()
        finally:
            # 必须在 UI 线程中释放 Tk 变量，否则解释器退出时
            # tkinter.Variable.__del__ 可能在主线程触发 Tcl 错误
            # （Tcl_AsyncDelete: async handler deleted by the wrong thread）。
            self._clear_tk_references()
            self._root = None
            try:
                root.destroy()
            except Exception:
                pass

    def _clear_tk_references(self) -> None:
        for name in (
            "_root",
            "_api_entry",
            "_show_btn",
            "_verify_btn",
            "_status_label",
            "_hotkey_box",
            "_device_combo",
            "_injection_combo",
            "_var_api_key",
            "_var_hotkey_display",
            "_var_device",
            "_var_injection",
            "_var_cleanup",
            "_var_append_space",
            "_var_auto_enter",
            "_var_status",
            "_icon_photo",
            "_header_icon",
        ):
            setattr(self, name, None)
        self._capturing_hotkey = False
        self._capture_keys = []
        self._capture_pressed = set()
        self._capture_finish_job = None

    # ---- 样式 ------------------------------------------------------
    @staticmethod
    def _setup_styles(root: tk.Tk) -> None:
        style = ttk.Style(root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure(".", font=FONT_BASE)
        style.configure("TFrame", background=CARD)
        style.configure("Page.TFrame", background=BG)
        style.configure("Card.TFrame", background=CARD)
        style.configure(
            "Card.TLabel", background=CARD, foreground=TEXT, font=FONT_BASE
        )
        style.configure(
            "FieldLabel.TLabel", background=CARD, foreground=TEXT, font=FONT_BASE
        )
        style.configure(
            "Section.TLabel", background=CARD, foreground=TEXT, font=FONT_SECTION
        )
        style.configure(
            "Hint.TLabel", background=CARD, foreground=MUTED, font=FONT_SMALL
        )

        style.configure(
            "Card.TEntry",
            fieldbackground=FIELD,
            foreground=TEXT,
            insertcolor=TEXT,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=(10, 8),
            relief="flat",
        )
        style.map(
            "Card.TEntry",
            bordercolor=[("focus", ACCENT)],
            lightcolor=[("focus", ACCENT)],
            darkcolor=[("focus", ACCENT)],
        )

        style.configure(
            "Card.TCombobox",
            fieldbackground=FIELD,
            background=CARD,
            foreground=TEXT,
            arrowcolor=MUTED,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=(8, 6),
            relief="flat",
        )
        style.map(
            "Card.TCombobox",
            fieldbackground=[("readonly", FIELD)],
            foreground=[("readonly", TEXT)],
            selectbackground=[("readonly", FIELD)],
            selectforeground=[("readonly", TEXT)],
            bordercolor=[("focus", ACCENT)],
            lightcolor=[("focus", ACCENT)],
            darkcolor=[("focus", ACCENT)],
        )

        # Combobox 下拉列表
        root.option_add("*TCombobox*Listbox.font", FONT_BASE)
        root.option_add("*TCombobox*Listbox.background", CARD)
        root.option_add("*TCombobox*Listbox.foreground", TEXT)
        root.option_add("*TCombobox*Listbox.selectBackground", ACCENT_SOFT)
        root.option_add("*TCombobox*Listbox.selectForeground", TEXT)

        style.configure(
            "Accent.TButton",
            background=ACCENT,
            foreground="#FFFFFF",
            bordercolor=ACCENT,
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            focuscolor=ACCENT,
            padding=(22, 9),
            relief="flat",
            borderwidth=0,
            font=FONT_BUTTON,
        )
        style.map(
            "Accent.TButton",
            background=[
                ("disabled", "#B8C4FA"),
                ("pressed", ACCENT_ACTIVE),
                ("active", ACCENT_ACTIVE),
            ],
            foreground=[("disabled", "#FFFFFF")],
            bordercolor=[("active", ACCENT_ACTIVE), ("pressed", ACCENT_ACTIVE)],
            lightcolor=[("active", ACCENT_ACTIVE), ("pressed", ACCENT_ACTIVE)],
            darkcolor=[("active", ACCENT_ACTIVE), ("pressed", ACCENT_ACTIVE)],
        )

        style.configure(
            "Ghost.TButton",
            background="#EEF1F8",
            foreground=TEXT,
            bordercolor=BORDER,
            lightcolor="#EEF1F8",
            darkcolor="#EEF1F8",
            focuscolor="#EEF1F8",
            padding=(10, 7),
            relief="flat",
            font=FONT_SMALL,
        )
        style.map(
            "Ghost.TButton",
            background=[("active", "#E3E8F3"), ("pressed", "#D8DFEE")],
            bordercolor=[("active", "#C7D0DF")],
            lightcolor=[("active", "#E3E8F3")],
            darkcolor=[("active", "#D8DFEE")],
        )

        style.configure(
            "TCheckbutton",
            background=CARD,
            foreground=TEXT,
            focuscolor=CARD,
            font=FONT_BASE,
        )
        style.map(
            "TCheckbutton",
            background=[("active", CARD)],
            foreground=[("active", TEXT)],
            indicatorcolor=[("selected", ACCENT), ("!selected", CARD)],
        )

    # ---- 构建界面 --------------------------------------------------
    def _build(self, root: tk.Tk) -> None:
        outer = tk.Frame(root, bg=BG)
        outer.pack(fill="both", expand=True, padx=20, pady=16)

        header = tk.Frame(outer, bg=BG)
        header.pack(fill="x", pady=(0, 12))
        try:
            from PIL import Image, ImageTk

            icon_image = icons.image_for("idle").resize((40, 40), Image.LANCZOS)
            self._header_icon = ImageTk.PhotoImage(icon_image)
            tk.Label(header, image=self._header_icon, bg=BG).pack(
                side="left", padx=(0, 12)
            )
        except Exception:
            log.debug("设置窗口标题图标加载失败", exc_info=True)

        titles = tk.Frame(header, bg=BG)
        titles.pack(side="left", fill="x")
        tk.Label(
            titles, text="SnapCapture", bg=BG, fg=TEXT, font=FONT_TITLE
        ).pack(anchor="w")
        tk.Label(
            titles,
            text="按住按键说话，松开即可转写并输入到当前窗口",
            bg=BG,
            fg=MUTED,
            font=FONT_SUBTITLE,
        ).pack(anchor="w", pady=(2, 0))
        tk.Label(
            header, text=f"v{__version__}", bg=BG, fg=SUBTLE, font=FONT_SMALL
        ).pack(side="right", anchor="n")

        # ---- 卡片一：DeepSeek 语音识别 ----
        card1 = tk.Frame(
            outer,
            bg=CARD,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=BORDER,
        )
        card1.pack(fill="x", pady=(0, 10))
        form1 = ttk.Frame(card1, style="Card.TFrame", padding=(18, 14, 18, 14))
        form1.pack(fill="x")

        ttk.Label(
            form1, text="DeepSeek 语音识别", style="Section.TLabel"
        ).pack(anchor="w")
        ttk.Label(form1, text="API Key", style="FieldLabel.TLabel").pack(
            anchor="w", pady=(10, 5)
        )

        key_row = ttk.Frame(form1, style="Card.TFrame")
        key_row.pack(fill="x")
        self._var_api_key = tk.StringVar()
        self._api_entry = ttk.Entry(
            key_row,
            textvariable=self._var_api_key,
            show="•",
            style="Card.TEntry",
        )
        self._api_entry.pack(side="left", fill="x", expand=True)
        self._show_btn = ttk.Button(
            key_row,
            text="显示",
            width=4,
            style="Ghost.TButton",
            command=self._toggle_api_visibility,
        )
        self._show_btn.pack(side="left", padx=(8, 0))
        self._verify_btn = ttk.Button(
            key_row,
            text="验证",
            width=4,
            style="Ghost.TButton",
            command=self._verify,
        )
        self._verify_btn.pack(side="left", padx=(6, 0))

        key_meta = ttk.Frame(form1, style="Card.TFrame")
        key_meta.pack(fill="x", pady=(6, 0))
        link = tk.Label(
            key_meta,
            text="获取 DeepSeek API Key ↗",
            bg=CARD,
            fg=ACCENT,
            cursor="hand2",
            font=FONT_SMALL,
        )
        link.pack(side="left")
        link.bind("<Button-1>", lambda _event: webbrowser.open(API_KEY_URL))
        ttk.Label(key_meta, text="单次最长 120 秒", style="Hint.TLabel").pack(
            side="right"
        )

        self._var_status = tk.StringVar()
        self._status_label = tk.Label(
            form1,
            textvariable=self._var_status,
            bg=CARD,
            fg=MUTED,
            font=FONT_SMALL,
            anchor="w",
            justify="left",
            wraplength=500,
        )
        self._status_label.pack(fill="x", pady=(6, 0))

        # ---- 卡片二：按键与输入 ----
        card2 = tk.Frame(
            outer,
            bg=CARD,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=BORDER,
        )
        card2.pack(fill="x")
        form2 = ttk.Frame(card2, style="Card.TFrame", padding=(18, 14, 18, 14))
        form2.pack(fill="x")

        ttk.Label(form2, text="按键与输入", style="Section.TLabel").pack(
            anchor="w"
        )
        ttk.Label(
            form2, text="按住说话按键（支持组合键）", style="FieldLabel.TLabel"
        ).pack(anchor="w", pady=(10, 5))

        self._var_hotkey_display = tk.StringVar()
        self._hotkey_box = tk.Button(
            form2,
            textvariable=self._var_hotkey_display,
            command=lambda: None,
            bg=FIELD,
            fg=TEXT,
            activebackground=ACCENT_SOFT,
            activeforeground=TEXT,
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            padx=12,
            pady=8,
            anchor="w",
            font=FONT_BASE,
            cursor="hand2",
            takefocus=1,
        )
        self._hotkey_box.pack(fill="x")
        self._hotkey_box.bind("<Button-1>", self._begin_hotkey_capture)
        self._hotkey_box.bind("<KeyPress>", self._on_hotkey_key)
        self._hotkey_box.bind("<KeyRelease>", self._on_hotkey_key_release)
        self._hotkey_box.bind("<FocusOut>", self._on_hotkey_focus_out)

        fields = ttk.Frame(form2, style="Card.TFrame")
        fields.pack(fill="x", pady=(10, 0))
        fields.columnconfigure(0, weight=1, uniform="col")
        fields.columnconfigure(1, weight=1, uniform="col")

        ttk.Label(fields, text="麦克风", style="FieldLabel.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(fields, text="输入方式", style="FieldLabel.TLabel").grid(
            row=0, column=1, sticky="w", padx=(12, 0)
        )
        self._var_device = tk.StringVar()
        self._device_combo = ttk.Combobox(
            fields,
            textvariable=self._var_device,
            state="readonly",
            style="Card.TCombobox",
        )
        self._device_combo.grid(row=1, column=0, sticky="ew", pady=(5, 0))
        self._var_injection = tk.StringVar()
        self._injection_combo = ttk.Combobox(
            fields,
            textvariable=self._var_injection,
            state="readonly",
            style="Card.TCombobox",
        )
        self._injection_combo.grid(
            row=1, column=1, sticky="ew", padx=(12, 0), pady=(5, 0)
        )

        options = ttk.Frame(form2, style="Card.TFrame")
        options.pack(fill="x", pady=(12, 0))
        self._var_cleanup = tk.BooleanVar(value=True)
        self._var_append_space = tk.BooleanVar(value=False)
        self._var_auto_enter = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            options,
            text="清理语气词",
            variable=self._var_cleanup,
            style="TCheckbutton",
        ).pack(side="left")
        ttk.Checkbutton(
            options,
            text="末尾加空格",
            variable=self._var_append_space,
            style="TCheckbutton",
        ).pack(side="left", padx=(18, 0))
        ttk.Checkbutton(
            options,
            text="自动回车",
            variable=self._var_auto_enter,
            style="TCheckbutton",
        ).pack(side="left", padx=(18, 0))

        ttk.Label(
            form2,
            text="提示：若目标程序以管理员身份运行，本工具也需要以管理员身份运行。",
            style="Hint.TLabel",
        ).pack(anchor="w", pady=(8, 0))

        # ---- 底部按钮 ----
        footer = tk.Frame(outer, bg=BG)
        footer.pack(fill="x", pady=(12, 0))
        ttk.Button(
            footer, text="保存", style="Accent.TButton", command=self._save
        ).pack(side="right")
        ttk.Button(
            footer, text="取消", style="Ghost.TButton", command=self._hide
        ).pack(side="right", padx=(0, 10))

    # ---- 显示/隐藏 -------------------------------------------------
    def _show(self) -> None:
        root = self._root
        if root is None:
            return
        cfg = self._app.config

        self._var_api_key.set(cfg.deepseek_api_key)
        self._api_visible = False
        self._api_entry.configure(show="•")
        self._show_btn.configure(text="显示")

        self._hotkey = normalize_hotkey(cfg.hotkey) or "right ctrl"
        self._cancel_hotkey_capture()
        self._reset_hotkey_style()
        self._update_hotkey_display()

        self._injection_labels = dict(INJECTION_CHOICES)
        if cfg.injection_method not in self._injection_labels:
            self._injection_labels[cfg.injection_method] = cfg.injection_method
        self._injection_codes = {
            label: code for code, label in self._injection_labels.items()
        }
        self._injection_combo["values"] = list(self._injection_labels.values())
        self._var_injection.set(
            self._injection_labels.get(
                cfg.injection_method, self._injection_labels["paste"]
            )
        )

        try:
            self._devices = list_input_devices()
        except Exception:
            log.exception("读取麦克风列表失败")
            self._devices = []
        device_values = [DEVICE_DEFAULT] + self._devices
        if cfg.input_device and cfg.input_device not in device_values:
            device_values.append(cfg.input_device)
        self._device_combo["values"] = device_values
        self._var_device.set(cfg.input_device or DEVICE_DEFAULT)

        self._var_cleanup.set(cfg.cleanup)
        self._var_append_space.set(cfg.append_space)
        self._var_auto_enter.set(cfg.auto_enter)
        self._set_status("")
        if self._verify_btn is not None:
            self._verify_btn.configure(state="normal")
        self._verify_in_progress = False

        # 注意：必须在 deiconify 之前设置位置。若先 deiconify 再
        # update_idletasks 后设置 geometry，Windows 会用默认层叠位置覆盖。
        root.update_idletasks()
        width = max(root.winfo_reqwidth(), 560)
        height = root.winfo_reqheight() + 4
        x = max(0, (root.winfo_screenwidth() - width) // 2)
        y = max(0, (root.winfo_screenheight() - height) // 2)
        root.geometry(f"{width}x{height}+{x}+{y}")
        root.deiconify()
        root.lift()
        root.focus_force()
        root.attributes("-topmost", True)
        root.after(400, self._drop_topmost)

    def _drop_topmost(self) -> None:
        root = self._root
        if root is not None:
            try:
                root.attributes("-topmost", False)
            except Exception:
                pass

    def _hide(self) -> None:
        if self._capturing_hotkey:
            self._cancel_hotkey_capture()
        root = self._root
        if root is not None:
            root.withdraw()

    # ---- API Key 显示/验证 -----------------------------------------
    def _toggle_api_visibility(self) -> None:
        self._api_visible = not self._api_visible
        if self._api_entry is not None:
            self._api_entry.configure(show="" if self._api_visible else "•")
        if self._show_btn is not None:
            self._show_btn.configure(
                text="隐藏" if self._api_visible else "显示"
            )

    def _verify(self) -> None:
        if self._verify_in_progress:
            return
        api_key = self._var_api_key.get().strip()
        if not api_key:
            self._set_status("请先填写 DeepSeek API Key。", error=True)
            return

        self._verify_in_progress = True
        if self._verify_btn is not None:
            self._verify_btn.configure(state="disabled")
        self._set_status("正在验证 API Key…")

        def worker() -> None:
            try:
                message = verify_api_key(api_key)
                self._queue.put(lambda msg=message: self._verify_done(True, msg))
            except AsrError as exc:
                self._queue.put(
                    lambda msg=str(exc): self._verify_done(False, msg)
                )
            except Exception as exc:  # pragma: no cover - 防御性
                self._queue.put(
                    lambda msg=str(exc): self._verify_done(False, f"验证失败：{msg}")
                )

        threading.Thread(
            target=worker, name="verify-api-key", daemon=True
        ).start()

    def _verify_done(self, ok: bool, message: str) -> None:
        self._verify_in_progress = False
        if self._verify_btn is not None:
            try:
                self._verify_btn.configure(state="normal")
            except Exception:
                pass
        self._set_status(message, error=not ok, ok=ok)

    # ---- 热键录入（支持单键与组合键） ------------------------------
    def _update_hotkey_display(self) -> None:
        var = self._var_hotkey_display
        if var is None:
            return
        if self._capturing_hotkey:
            if self._capture_keys:
                preview = " + ".join(
                    hotkey_label(key) for key in self._capture_keys
                )
                var.set(f"{preview}   ·   松开完成，Esc 取消")
            else:
                var.set("请按下快捷键…（支持组合键，Esc 取消）")
        else:
            var.set(
                f"{hotkey_label(self._hotkey)}   ·   点击后按下新快捷键"
            )

    def _reset_hotkey_style(self) -> None:
        box = self._hotkey_box
        if box is None:
            return
        box.configure(
            bg=FIELD,
            fg=TEXT,
            activebackground=ACCENT_SOFT,
            highlightbackground=BORDER,
        )

    def _begin_hotkey_capture(self, event=None) -> str:
        self._cancel_capture_finish()
        self._capturing_hotkey = True
        self._capture_keys = []
        self._capture_pressed = set()
        box = self._hotkey_box
        if box is not None:
            box.configure(
                bg=ACCENT_SOFT,
                fg=ACCENT,
                activebackground=ACCENT_SOFT,
                highlightbackground=ACCENT,
            )
            box.focus_set()
        self._update_hotkey_display()
        self._set_status("")
        return "break"

    def _on_hotkey_key(self, event) -> str | None:
        if not self._capturing_hotkey:
            return None
        self._cancel_capture_finish()
        if event.keysym == "Escape":
            self._cancel_hotkey_capture()
            if self._root is not None:
                self._root.focus_set()
            return "break"
        key = key_from_tk_keysym(event.keysym)
        if not key or not is_valid_hotkey(key):
            self._set_status(
                f"无法识别该按键（{event.keysym}），请换一个键试试。",
                error=True,
            )
            return "break"
        if key not in self._capture_keys:
            self._capture_keys.append(key)
        self._capture_pressed.add(key)
        self._update_hotkey_display()
        self._set_status("")
        return "break"

    def _on_hotkey_key_release(self, event) -> str | None:
        if not self._capturing_hotkey:
            return None
        key = key_from_tk_keysym(event.keysym)
        if key:
            self._capture_pressed.discard(key)
        if not self._capture_pressed and self._capture_keys:
            # 稍作延迟再结束录入，避免按住按键时的自动重复被误判为松开
            self._schedule_capture_finish()
        return "break"

    def _schedule_capture_finish(self) -> None:
        root = self._root
        if root is None:
            return
        self._cancel_capture_finish()
        self._capture_finish_job = root.after(80, self._finish_hotkey_capture)

    def _cancel_capture_finish(self) -> None:
        root = self._root
        job = self._capture_finish_job
        self._capture_finish_job = None
        if root is not None and job is not None:
            try:
                root.after_cancel(job)
            except Exception:
                pass

    def _finish_hotkey_capture(self) -> None:
        self._capture_finish_job = None
        if not self._capturing_hotkey:
            return
        if self._capture_pressed:
            return
        combo = format_hotkey(self._capture_keys)
        if combo and is_valid_hotkey(combo):
            self._hotkey = combo
            self._cancel_hotkey_capture()
            self._set_status("")
            if self._root is not None:
                self._root.focus_set()
        else:
            self._set_status("无法识别该组合键，请重新按下。", error=True)
            self._capture_keys = []
            self._capture_pressed = set()
            self._update_hotkey_display()

    def _on_hotkey_focus_out(self, event=None) -> None:
        if self._capturing_hotkey:
            self._cancel_hotkey_capture()

    def _cancel_hotkey_capture(self) -> None:
        self._cancel_capture_finish()
        self._capturing_hotkey = False
        self._capture_keys = []
        self._capture_pressed = set()
        self._reset_hotkey_style()
        self._update_hotkey_display()

    # ---- 保存 ------------------------------------------------------
    def _collect(self) -> Config | None:
        api_key = self._var_api_key.get().strip()
        if not api_key:
            messagebox.showwarning(
                "缺少 API Key",
                "请填写 DeepSeek API Key。",
                parent=self._root,
            )
            return None

        hotkey = normalize_hotkey(self._hotkey)
        if not hotkey or not is_valid_hotkey(hotkey):
            messagebox.showwarning(
                "热键无效",
                "当前快捷键无法识别，请点击热键区域重新按下按键。",
                parent=self._root,
            )
            return None

        injection = self._injection_codes.get(
            self._var_injection.get().strip(), "paste"
        )

        device = self._var_device.get().strip()
        if device == DEVICE_DEFAULT:
            device = ""

        return Config(
            deepseek_api_key=api_key,
            hotkey=hotkey,
            injection_method=injection,
            input_device=device,
            cleanup=self._var_cleanup.get(),
            append_space=self._var_append_space.get(),
            auto_enter=self._var_auto_enter.get(),
        )

    def _save(self) -> None:
        if self._capturing_hotkey:
            self._cancel_hotkey_capture()
        config = self._collect()
        if config is None:
            return
        try:
            path = config.save()
        except Exception as exc:
            log.exception("保存配置失败")
            messagebox.showerror(
                "保存失败",
                f"无法写入配置文件：\n{exc}",
                parent=self._root,
            )
            return

        self._app.apply_config(config)
        log.info("配置已保存：%s", path)
        self._hide()
        try:
            self._app.notify(
                f"设置已保存。按住 {hotkey_label(config.hotkey)} 开始说话。"
            )
        except Exception:
            pass

    def _set_status(self, message: str, error: bool = False, ok: bool = False) -> None:
        var = self._var_status
        if var is not None:
            try:
                var.set(message)
            except Exception:
                pass
        label = self._status_label
        if label is not None:
            color = ERROR_COLOR if error else (OK_COLOR if ok else MUTED)
            try:
                label.configure(fg=color)
            except Exception:
                pass

    # ---- 事件循环 --------------------------------------------------
    def _poll(self) -> None:
        root = self._root
        if root is None:
            return

        try:
            while True:
                callback = self._queue.get_nowait()
                try:
                    callback()
                except Exception:
                    log.exception("设置窗口回调执行失败")
        except queue.Empty:
            pass

        if self._stop.is_set():
            try:
                root.quit()
            except Exception:
                pass
            return

        if self._request.is_set():
            self._request.clear()
            try:
                self._show()
            except Exception:
                log.exception("显示设置窗口失败")

        root.after(100, self._poll)
