#!/usr/bin/env python3
"""Pomodoro Timer — 桌面番茄钟
纯 Python + tkinter，零额外依赖。双击 .pyw 即可运行。
"""

import tkinter as tk
import ctypes
import ctypes.wintypes
import datetime
import os
import sys
import time
import winsound

# ── 常量 ──────────────────────────────────────────────────────────────
APP_TITLE = "Pomodoro 番茄钟"
WIN_W = 380
WIN_H = 520

# 模式定义（数据驱动：stat/notification/transition 都声明在此）
MODES = {
    "work": {
        "label": "🍅 专注", "minutes": 25,
        "color": "#ff6b6b", "bg": "#3d1a1a",
        "tracks_stats": True,
        "notify_title": "🍅 番茄钟",
        "notify_fmt": "专注 {minutes} 分钟完成！休息一下吧～",
        "toast_fmt": "🍅 专注完成！已完成 {sessions} 个番茄",
        "next_mode": "break", "long_every_n": 4, "long_next": "long",
    },
    "break": {
        "label": "☕ 短休息", "minutes": 5,
        "color": "#51cf66", "bg": "#1a3d1f",
        "tracks_stats": False,
        "notify_title": "⏰ 休息结束",
        "notify_fmt": "继续下一个番茄吧！",
        "toast_fmt": "休息结束，开始新的番茄吧！",
        "next_mode": "work",
    },
    "long": {
        "label": "🌿 长休息", "minutes": 15,
        "color": "#4dabf7", "bg": "#1a2a3d",
        "tracks_stats": False,
        "notify_title": "⏰ 休息结束",
        "notify_fmt": "继续下一个番茄吧！",
        "toast_fmt": "长休息结束，开始新的循环吧！",
        "next_mode": "work",
    },
}

# 暗色主题
C_BG        = "#1a1a2e"
C_SURFACE   = "#222240"
C_SURFACE2  = "#2a2a4a"
C_TEXT      = "#e8e8f0"
C_TEXT_MUTED = "#8888aa"
C_RING_BG   = "#2e2e50"

# 圆环参数
RING_R       = 130
RING_W       = 10
RING_SIZE    = (RING_R + RING_W) * 2
ARC_EXTENT   = 359.9  # < 360，避免 arc 首尾接缝


# ── 工具函数 ──────────────────────────────────────────────────────────
def format_time(seconds: int) -> str:
    m, s = divmod(seconds, 60)
    return f"{m:02d}:{s:02d}"


# ── ctypes 结构（模块级，只定义一次）─────────────────────────────────
class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize",           ctypes.wintypes.DWORD),
        ("hWnd",             ctypes.wintypes.HWND),
        ("uID",              ctypes.wintypes.UINT),
        ("uFlags",           ctypes.wintypes.UINT),
        ("uCallbackMessage", ctypes.wintypes.UINT),
        ("hIcon",            ctypes.wintypes.HICON),
        ("szTip",            ctypes.c_wchar * 128),
        ("dwState",         ctypes.wintypes.DWORD),
        ("dwStateMask",     ctypes.wintypes.DWORD),
        ("szInfo",          ctypes.c_wchar * 256),
        ("uVersion",        ctypes.wintypes.UINT),
        ("szInfoTitle",     ctypes.c_wchar * 64),
        ("dwInfoFlags",     ctypes.wintypes.DWORD),
        ("guidItem",        ctypes.c_char * 16),
        ("hBalloonIcon",    ctypes.wintypes.HICON),
    ]


# ── Windows 系统托盘（纯 ctypes，零依赖）─────────────────────────────
class SystemTray:
    """Windows 系统托盘图标。"""

    WM_TRAY = 0x8001
    NIM_ADD = 0
    NIM_MODIFY = 1
    NIM_DELETE = 2
    NIF_MESSAGE = 1
    NIF_ICON = 2
    NIF_TIP = 4
    NIF_INFO = 0x10
    NIIF_INFO = 1
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONUP = 0x0205
    IDI_APPLICATION = 32512
    GWLP_WNDPROC = -4

    def __init__(self, root: tk.Tk, on_restore, on_exit):
        self.root = root
        self.on_restore = on_restore
        self.on_exit = on_exit
        self._added = False
        self._hwnd = 0
        self._new_wndproc = None
        self._old_wndproc = None

    def add(self):
        if self._added:
            return
        self._hwnd = self.root.winfo_id()
        hicon = ctypes.windll.user32.LoadIconW(0, self.IDI_APPLICATION)
        nid = self._make_nid(hicon=hicon, tip=APP_TITLE)
        ctypes.windll.shell32.Shell_NotifyIconW(self.NIM_ADD, ctypes.byref(nid))
        self._added = True
        self._setup_subclass()

    def _make_nid(self, *, hicon=0, tip="", flags=None):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = flags or (self.NIF_MESSAGE | self.NIF_ICON | self.NIF_TIP)
        nid.uCallbackMessage = self.WM_TRAY
        nid.hIcon = hicon
        nid.szTip = tip
        return nid

    def _setup_subclass(self):
        try:
            WndProcType = ctypes.WINFUNCTYPE(
                ctypes.c_longlong,
                ctypes.wintypes.HWND, ctypes.wintypes.UINT,
                ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM,
            )

            def new_wndproc(hwnd, msg, wparam, lparam):
                if msg == self.WM_TRAY:
                    if lparam == self.WM_LBUTTONDBLCLK:
                        self.root.after(0, self.on_restore)
                    elif lparam == self.WM_RBUTTONUP:
                        self.root.after(0, self._show_context_menu)
                    return 0
                return ctypes.windll.user32.CallWindowProcW(
                    self._old_wndproc, hwnd, msg, wparam, lparam)

            self._new_wndproc = WndProcType(new_wndproc)
            self._old_wndproc = ctypes.windll.user32.SetWindowLongPtrW(
                self._hwnd, self.GWLP_WNDPROC, self._new_wndproc)
        except Exception:
            self._new_wndproc = None
            self._old_wndproc = None

    def _show_context_menu(self):
        menu = tk.Menu(self.root, tearoff=0,
                       bg=C_SURFACE, fg=C_TEXT,
                       activebackground=C_SURFACE2, activeforeground=C_TEXT,
                       font=("Microsoft YaHei UI", 10))
        menu.add_command(label="显示窗口", command=self.on_restore)
        menu.add_separator()
        menu.add_command(label="退出", command=self.on_exit)
        try:
            x, y = self.root.winfo_pointerx(), self.root.winfo_pointery()
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def remove(self):
        if not self._added:
            return
        # 恢复原始窗口过程，解除引用循环
        if self._new_wndproc is not None and self._old_wndproc is not None:
            ctypes.windll.user32.SetWindowLongPtrW(
                self._hwnd, self.GWLP_WNDPROC, self._old_wndproc)
        self._new_wndproc = None
        self._old_wndproc = None
        nid = self._make_nid()
        ctypes.windll.shell32.Shell_NotifyIconW(self.NIM_DELETE, ctypes.byref(nid))
        self._added = False

    def show_notification(self, title: str, message: str):
        if not self._added:
            return
        nid = self._make_nid(flags=self.NIF_INFO)
        nid.dwInfoFlags = self.NIIF_INFO
        nid.szInfoTitle = title
        nid.szInfo = message
        ctypes.windll.shell32.Shell_NotifyIconW(self.NIM_MODIFY, ctypes.byref(nid))


# ── Toast 弹出提示 ────────────────────────────────────────────────────
class Toast(tk.Toplevel):
    """应用内弹出通知条。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(bg=C_SURFACE)
        self.label = tk.Label(
            self, text="", font=("Microsoft YaHei UI", 13, "bold"),
            bg=C_SURFACE, fg=C_TEXT, padx=24, pady=12)
        self.label.pack()
        self.withdraw()
        self._after_id = None

    def show(self, text: str, duration_ms: int = 3000):
        self.label.configure(text=text)
        self.update_idletasks()
        w, h = self.label.winfo_reqwidth(), self.label.winfo_reqheight()
        x = (self.winfo_screenwidth() - w) // 2
        self.geometry(f"{w}x{h}+{x}+40")
        self.deiconify()
        self.lift()
        if self._after_id:
            self.after_cancel(self._after_id)
        self._after_id = self.after(duration_ms, self.withdraw)


# ── 主应用 ────────────────────────────────────────────────────────────
class PomodoroApp:

    PLAY_BG      = MODES["work"]["color"]
    PLAY_BG_ALT  = "#ffc034"
    PLAY_ACTIVE  = "#ff8787"

    def __init__(self):
        self.root = tk.Tk()
        self.root.title(APP_TITLE)
        self.root.configure(bg=C_BG)

        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.root.geometry(f"{WIN_W}x{WIN_H}+{(sw - WIN_W)//2}+{(sh - WIN_H)//2}")
        self.root.minsize(340, 460)
        self.root.resizable(True, True)

        # ── 状态 ──
        self.current_mode = "work"
        self.total_seconds = MODES["work"]["minutes"] * 60
        self.remaining_seconds = self.total_seconds
        self.timer_job = None
        self.is_running = False
        self.always_on_top = tk.BooleanVar(value=False)
        self.minimize_to_tray = tk.BooleanVar(value=True)

        # 统计
        self.sessions_today = 0
        self.focus_minutes_today = 0
        self.today_date = datetime.date.today()

        # 系统托盘
        self.tray = SystemTray(self.root, self.restore_window, self.quit_app)

        # 构建 UI
        self._build_ui()

        # Toast
        self.toast = Toast(self.root)

        # 键盘快捷键
        self._bind_keys()

        # 窗口关闭 → 托盘
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        # 置顶绑定
        self.always_on_top.trace_add("write", lambda *_: self._toggle_ontop())

    # ── UI 构建 ────────────────────────────────────────────────────────
    def _build_ui(self):
        main = tk.Frame(self.root, bg=C_BG, padx=24, pady=16)
        main.pack(fill="both", expand=True)

        # 顶部栏
        top_bar = tk.Frame(main, bg=C_BG)
        top_bar.pack(fill="x", pady=(0, 8))
        tk.Label(top_bar, text="🍅", font=("Segoe UI Emoji", 18),
                 bg=C_BG, fg=C_TEXT).pack(side="left")

        cb_top = tk.Checkbutton(top_bar, text="置顶", variable=self.always_on_top,
                                bg=C_BG, fg=C_TEXT_MUTED, selectcolor=C_BG,
                                activebackground=C_BG, activeforeground=C_TEXT,
                                font=("Microsoft YaHei UI", 9))
        cb_top.pack(side="right", padx=(6, 0))

        btn_tray = tk.Button(top_bar, text="━", font=("Segoe UI", 8),
                             bg=C_SURFACE2, fg=C_TEXT_MUTED, bd=0, padx=8, pady=2,
                             activebackground=C_SURFACE2, activeforeground=C_TEXT,
                             cursor="hand2", command=self._hide_to_tray)
        btn_tray.pack(side="right")
        self._tooltip(btn_tray, "最小化到托盘")

        # 模式标签
        tabs_frame = tk.Frame(main, bg=C_SURFACE2, padx=4, pady=4)
        tabs_frame.pack(fill="x", pady=(0, 20))
        self.tab_buttons = {}
        for key, mode in MODES.items():
            btn = tk.Button(tabs_frame, text=mode["label"],
                            font=("Microsoft YaHei UI", 11, "bold"),
                            bg=C_SURFACE2, fg=C_TEXT_MUTED, bd=0,
                            activebackground=C_SURFACE2, activeforeground=C_TEXT,
                            cursor="hand2", padx=6, pady=8,
                            command=lambda k=key: self.switch_mode(k))
            btn.pack(side="left", fill="x", expand=True, padx=2)
            self.tab_buttons[key] = btn

        # 圆形进度环
        ring_frame = tk.Frame(main, bg=C_BG)
        ring_frame.pack(pady=(0, 16))
        self.canvas = tk.Canvas(ring_frame, width=RING_SIZE, height=RING_SIZE,
                                bg=C_BG, highlightthickness=0)
        self.canvas.pack()

        x0, y0 = RING_W, RING_W
        x1, y1 = RING_SIZE - RING_W, RING_SIZE - RING_W
        self.canvas.create_arc(x0, y0, x1, y1,
                               outline=C_RING_BG, width=RING_W, style="arc",
                               start=90, extent=ARC_EXTENT, tags="bg_ring")
        self.progress_arc = self.canvas.create_arc(
            x0, y0, x1, y1,
            outline=MODES["work"]["color"], width=RING_W, style="arc",
            start=90, extent=0, tags="progress")

        cx, cy = RING_SIZE // 2, RING_SIZE // 2
        self.time_text = self.canvas.create_text(
            cx, cy - 12, text="25:00", font=("Consolas", 44, "bold"),
            fill=C_TEXT, anchor="center")
        self.status_text = self.canvas.create_text(
            cx, cy + 28, text="准备开始", font=("Microsoft YaHei UI", 10),
            fill=C_TEXT_MUTED, anchor="center")

        # 控制按钮
        ctrl_frame = tk.Frame(main, bg=C_BG)
        ctrl_frame.pack(pady=(0, 20))

        self.btn_reset = tk.Button(
            ctrl_frame, text="⟲", font=("Segoe UI", 18),
            bg=C_SURFACE2, fg=C_TEXT, bd=0, width=3, height=1,
            cursor="hand2", activebackground=C_SURFACE, activeforeground=C_TEXT,
            command=self.reset, state="disabled")
        self.btn_reset.pack(side="left", padx=8)

        self.btn_play = tk.Button(
            ctrl_frame, text="▶", font=("Segoe UI", 22),
            bg=self.PLAY_BG, fg="white", bd=0, width=4, height=1,
            cursor="hand2", activebackground=self.PLAY_ACTIVE, activeforeground="white",
            command=self.toggle)
        self.btn_play.pack(side="left", padx=8)

        self.btn_skip = tk.Button(
            ctrl_frame, text="⏭", font=("Segoe UI", 18),
            bg=C_SURFACE2, fg=C_TEXT, bd=0, width=3, height=1,
            cursor="hand2", activebackground=C_SURFACE, activeforeground=C_TEXT,
            command=self.skip, state="disabled")
        self.btn_skip.pack(side="left", padx=8)

        # 统计
        stats_frame = tk.Frame(main, bg=C_SURFACE2, padx=20, pady=14)
        stats_frame.pack(fill="x")
        stats_inner = tk.Frame(stats_frame, bg=C_SURFACE2)
        stats_inner.pack()

        self.stat_tomato_label = tk.Label(
            stats_inner, text="0", font=("Consolas", 22, "bold"),
            bg=C_SURFACE2, fg=C_TEXT)
        self.stat_tomato_label.pack(side="left", padx=(0, 6))
        tk.Label(stats_inner, text="个番茄", font=("Microsoft YaHei UI", 10),
                 bg=C_SURFACE2, fg=C_TEXT_MUTED).pack(side="left", padx=(0, 20))

        self.stat_min_label = tk.Label(
            stats_inner, text="0", font=("Consolas", 22, "bold"),
            bg=C_SURFACE2, fg=C_TEXT)
        self.stat_min_label.pack(side="left", padx=(0, 6))
        tk.Label(stats_inner, text="专注分钟", font=("Microsoft YaHei UI", 10),
                 bg=C_SURFACE2, fg=C_TEXT_MUTED).pack(side="left")

        # 快捷键提示
        tk.Label(main, text="Space 开始/暂停  ·  R 重置  ·  S 跳过  ·  1/2/3 切换模式",
                 font=("Microsoft YaHei UI", 8), bg=C_BG, fg="#555570"
                 ).pack(side="bottom", pady=(14, 0))

        self._update_tab_styles()

    # ── 显示更新 ──────────────────────────────────────────────────────
    def _update_display(self):
        self.canvas.itemconfig(self.time_text, text=format_time(self.remaining_seconds))
        extent = (self.remaining_seconds / self.total_seconds) * ARC_EXTENT
        self.canvas.itemconfig(self.progress_arc, extent=extent)

    def _update_arc_color(self):
        """仅在模式切换时调用，避免每秒重复设置。"""
        self.canvas.itemconfig(self.progress_arc, outline=MODES[self.current_mode]["color"])

    def _update_status_text(self, text: str):
        self.canvas.itemconfig(self.status_text, text=text)

    def _update_buttons(self):
        if self.is_running:
            self.btn_play.configure(text="⏸", bg=self.PLAY_BG_ALT,
                                    activebackground="#ffd43b")
            self.btn_reset.configure(state="normal")
            self.btn_skip.configure(state="normal")
        else:
            self.btn_play.configure(text="▶", bg=self.PLAY_BG,
                                    activebackground=self.PLAY_ACTIVE)
            can_reset = self.remaining_seconds < self.total_seconds
            state = "normal" if can_reset else "disabled"
            self.btn_reset.configure(state=state)
            self.btn_skip.configure(state=state)

    def _update_tab_styles(self):
        for key, btn in self.tab_buttons.items():
            mode = MODES[key]
            if key == self.current_mode:
                btn.configure(bg=mode["bg"], fg=mode["color"])
            else:
                btn.configure(bg=C_SURFACE2, fg=C_TEXT_MUTED)

    def _update_stats(self):
        self.stat_tomato_label.configure(text=str(self.sessions_today))
        self.stat_min_label.configure(text=str(self.focus_minutes_today))

    # ── 计时逻辑 ──────────────────────────────────────────────────────
    def _stop_timer(self):
        """取消计时器，统一入口。"""
        self.is_running = False
        if self.timer_job:
            self.root.after_cancel(self.timer_job)
            self.timer_job = None

    def _tick(self):
        if not self.is_running:
            return
        self.remaining_seconds -= 1
        self._update_display()
        if self.remaining_seconds <= 0:
            self._complete()
        else:
            self.timer_job = self.root.after(1000, self._tick)

    def toggle(self):
        if self.is_running:
            self._pause()
        else:
            self._start()

    def _start(self):
        if self.remaining_seconds <= 0:
            self.remaining_seconds = self.total_seconds
            self._update_display()
        self.is_running = True
        self._update_buttons()
        self._update_status_text(f"{MODES[self.current_mode]['label']} 进行中…")
        self.timer_job = self.root.after(1000, self._tick)

    def _pause(self):
        self._stop_timer()
        self._update_buttons()
        self._update_status_text("已暂停")

    def reset(self):
        self._stop_timer()
        self.remaining_seconds = self.total_seconds
        self._update_display()
        self._update_buttons()
        self._update_status_text("准备开始")

    def skip(self):
        self._stop_timer()
        self.remaining_seconds = 0
        self._complete()

    def switch_mode(self, mode: str):
        if mode == self.current_mode and self.is_running:
            return
        self._stop_timer()
        self.current_mode = mode
        self.total_seconds = MODES[mode]["minutes"] * 60
        self.remaining_seconds = self.total_seconds
        self._update_display()
        self._update_arc_color()
        self._update_buttons()
        self._update_tab_styles()
        self._update_status_text("准备开始")

    def _complete(self):
        self._stop_timer()

        # 跨天检测
        today = datetime.date.today()
        if today != self.today_date:
            self.today_date = today
            self.sessions_today = 0
            self.focus_minutes_today = 0

        completed = self.current_mode
        mode_info = MODES[completed]

        # 统计
        if mode_info["tracks_stats"]:
            self.sessions_today += 1
            self.focus_minutes_today += mode_info["minutes"]
            self._update_stats()

        # 声音（后台线程，不阻塞 UI）
        self._play_sound()

        # 通知
        sessions = self.sessions_today
        self.tray.show_notification(
            mode_info["notify_title"],
            mode_info["notify_fmt"].format(minutes=mode_info["minutes"], sessions=sessions))
        self.toast.show(mode_info["toast_fmt"].format(minutes=mode_info["minutes"], sessions=sessions))

        # 自动切换下一个模式
        if "long_every_n" in mode_info and self.sessions_today % mode_info["long_every_n"] == 0:
            next_mode = mode_info["long_next"]
        else:
            next_mode = mode_info["next_mode"]

        self.switch_mode(next_mode)
        self._update_status_text(f"切换到 {MODES[next_mode]['label']}")

    def _play_sound(self):
        """后台线程播放提示音，不阻塞 UI。"""
        def _beep():
            try:
                for freq, dur in [(523, 150), (659, 150), (784, 300)]:
                    winsound.Beep(freq, dur)
            except Exception:
                try:
                    winsound.MessageBeep(0)
                except Exception:
                    pass
        import threading
        threading.Thread(target=_beep, daemon=True).start()

    # ── 窗口管理 ──────────────────────────────────────────────────────
    def _toggle_ontop(self):
        self.root.attributes("-topmost", self.always_on_top.get())

    def _hide_to_tray(self):
        """最小化到系统托盘。"""
        self.root.withdraw()
        try:
            self.tray.add()
        except Exception:
            self.root.deiconify()

    def minimize_to_tray_action(self):
        self._hide_to_tray()

    def restore_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def on_close(self):
        if self.minimize_to_tray.get():
            self._hide_to_tray()
        else:
            self.quit_app()

    def quit_app(self):
        self._stop_timer()
        try:
            self.tray.remove()
        except Exception:
            pass
        self.root.destroy()

    # ── 键盘快捷键 ────────────────────────────────────────────────────
    def _bind_keys(self):
        self.root.bind("<space>", lambda e: self.toggle())
        self.root.bind("r", lambda e: self.reset())
        self.root.bind("R", lambda e: self.reset())
        self.root.bind("s", lambda e: self.skip())
        self.root.bind("S", lambda e: self.skip())
        self.root.bind("1", lambda e: self.switch_mode("work"))
        self.root.bind("2", lambda e: self.switch_mode("break"))
        self.root.bind("3", lambda e: self.switch_mode("long"))

    # ── 辅助 ──────────────────────────────────────────────────────────
    def _tooltip(self, widget, text):
        tip_label = None

        def enter(e):
            nonlocal tip_label
            x = widget.winfo_rootx() + widget.winfo_width() // 2
            y = widget.winfo_rooty() + widget.winfo_height() + 4
            tip_label = tk.Toplevel(widget)
            tip_label.overrideredirect(True)
            tip_label.attributes("-topmost", True)
            tk.Label(tip_label, text=text, font=("Microsoft YaHei UI", 9),
                     bg="#333355", fg=C_TEXT, padx=8, pady=3).pack()
            tip_label.geometry(f"+{x - tip_label.winfo_reqwidth() // 2}+{y}")

        def leave(e):
            nonlocal tip_label
            if tip_label:
                tip_label.destroy()
                tip_label = None

        widget.bind("<Enter>", enter)
        widget.bind("<Leave>", leave)

    # ── 运行 ──────────────────────────────────────────────────────────
    def run(self):
        self._update_display()
        self._update_buttons()
        self.root.mainloop()


# ── 入口 ──────────────────────────────────────────────────────────────
if __name__ == "__main__":
    if sys.platform != "win32":
        print("此应用专为 Windows 设计。")
        sys.exit(1)
    PomodoroApp().run()
