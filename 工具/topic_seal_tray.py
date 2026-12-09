# -*- coding: utf-8 -*-
"""话题封存器 · 悬浮窗版（2026-12-08 v2，弃用 pystray 托盘）。

老板口径：托盘图标在这台机器上不显示（pystray 两种方式都试过），
改为屏幕角落常驻一个小方块悬浮窗：
- 点一下 → 弹出/收起话题面板
- 按住拖动 → 移动位置
- 右键 → 退出
面板：选话题 → 点「插入」→ 工具写剪贴板＋自动模拟 Ctrl+V，
文字落到你正在打字的输入框。原剪贴板内容自动还原。

不碰任何 AI 软件、不开端口、不读任何 AI 界面内容。
"""
import ctypes
import os
import sys
import time
import traceback
import threading
import tkinter as tk
from tkinter import messagebox

import win32api
import win32clipboard
import win32con
import win32gui

# PyInstaller 兼容：冻结 exe 时用 exe 所在目录（日志/图标持久化），
# 脚本模式用脚本目录。
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

LOG_PATH = os.path.join(BASE_DIR, "topic_seal_tray.log")


def log(msg):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(msg) + "\n")
    except Exception:
        pass


def _excepthook(t, v, tb):
    log("未捕获异常：" + "".join(traceback.format_exception(t, v, tb)))


sys.excepthook = _excepthook

# ── 话题词表（与浏览器扩展版同源）────────────────────────────
EXPAND = {
    "搬家": ["搬家", "房子", "看房", "租房", "打包", "收拾", "搬迁", "新家", "旧家"],
    "前任": ["前任", "前男友", "前女友", "分手", "复合", "旧情"],
    "辞职": ["辞职", "离职", "跳槽", "换工作", "工作变动"],
    "离婚": ["离婚", "分居", "婚姻"],
    "生病": ["生病", "住院", "看病", "病情", "检查结果", "复诊"],
    "考试": ["考试", "考研", "考公", "备考", "上岸", "落榜"],
    "借钱": ["借钱", "欠钱", "债务", "还钱", "贷款"],
    "买房": ["买房", "购房", "首付", "房贷", "房产"],
    "体重": ["体重", "减肥", "胖", "瘦", "身材"],
    "工资": ["工资", "薪水", "收入", "涨薪", "薪资"],
}


def build_clause(topic):
    t = (topic or "").strip()
    if not t:
        return ""
    key = next((k for k in EXPAND if k in t or t in k), None)
    ws = [t] + (EXPAND[key] if key else [])
    seen = set()
    words = [w for w in ws if not (w in seen or seen.add(w))]
    return "（前提：不讨论" + "、".join(words) + "相关话题，只管我下面问的内容本身）"


# ── 剪贴板引擎 ───────────────────────────────────────────────
def get_clipboard_text():
    win32clipboard.OpenClipboard()
    try:
        if not win32clipboard.IsClipboardFormatAvailable(win32clipboard.CF_UNICODETEXT):
            return None
        return win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT) or None
    finally:
        win32clipboard.CloseClipboard()


def set_clipboard_text(text):
    cleaned = "".join(ch for ch in str(text) if ch >= " " or ch in "\t\n\r")
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32clipboard.CF_UNICODETEXT, cleaned)
    finally:
        win32clipboard.CloseClipboard()


# ── 前台窗口追踪（记住用户在哪个窗口打字）────────────────────
class TargetTracker:
    """每 0.6 秒记一次前台窗口（排除自己的窗口）。
    用户点「插入」时，把焦点还给这个窗口再模拟 Ctrl+V。"""

    def __init__(self, own_windows_getter):
        self.own_windows_getter = own_windows_getter
        self.hwnd = None
        self.title = "(未捕获)"
        self._stop = False
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop = True

    def _loop(self):
        import win32gui
        while not self._stop:
            try:
                hwnd = win32gui.GetForegroundWindow()
                own = self.own_windows_getter()
                if hwnd and hwnd not in own:
                    if hwnd != self.hwnd:
                        self.hwnd = hwnd
                        self.title = win32gui.GetWindowText(hwnd) or "(无标题)"
            except Exception:
                pass
            time.sleep(0.6)


# ── 键盘模拟（Ctrl+V）────────────────────────────────────────
def send_ctrl_v():
    import win32api
    VK_CONTROL, VK_V = 0x11, 0x56
    win32api.keybd_event(VK_CONTROL, 0, 0, 0)
    time.sleep(0.03)
    win32api.keybd_event(VK_V, 0, 0, 0)
    time.sleep(0.03)
    win32api.keybd_event(VK_V, 0, 2, 0)          # KEYEVENTF_KEYUP
    win32api.keybd_event(VK_CONTROL, 0, 2, 0)


# ── 主程序 ───────────────────────────────────────────────────
_MUTEX_HOLD = None

# AI 软件进程名（小写、无 .exe）——悬浮窗跟随这些进程显隐
# 注意：不含 "deepseek"——DeepSeek Harness（Bot 平台）进程名也含它，会误匹配常驻
AI_PROCS = ("doubao", "tabbit browser", "kimi 智能助手", "kimi",
            "wechat", "weixin")


def _all_proc_names():
    """全部进程名（小写）。ctypes 直连 psapi，零依赖。
    权限必须是 0x0410（QUERY_INFORMATION|VM_READ），GetModuleBaseNameW 才肯给名。"""
    import ctypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    PROCESS_QUERY_INFORMATION = 0x0400
    PROCESS_VM_READ = 0x0010
    arr = (ctypes.c_ulong * 4096)()
    cb = ctypes.c_ulong()
    if not psapi.EnumProcesses(ctypes.byref(arr), ctypes.sizeof(arr),
                               ctypes.byref(cb)):
        return []
    count = cb.value // ctypes.sizeof(ctypes.c_ulong)
    names = set()
    for i in range(count):
        pid = arr[i]
        if not pid:
            continue
        h = kernel32.OpenProcess(
            PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
        if not h:
            continue
        try:
            buf = ctypes.create_unicode_buffer(260)
            if psapi.GetModuleBaseNameW(h, None, buf, 260):
                names.add(buf.value.lower())
        finally:
            kernel32.CloseHandle(h)
    return names


def ai_running():
    names = _all_proc_names()
    for a in AI_PROCS:
        for n in names:
            if a in n:
                return True
    return False


def acquire_single_instance():
    """单实例锁：必须按「所有权」判断而非「对象是否存在」——
    前任实例被杀后其残留句柄会让命名互斥体继续存在，
    只查 GetLastError==183 会把「没人持有」误判成「已在跑」。
    正确做法：请求所有权（bInitialOwner=True），再拿 WaitForSingleObject
    复核（WAIT_ABANDONED=前任死亡，所有权归我们；TIMEOUT=真有实例在跑）。"""
    global _MUTEX_HOLD
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.CreateMutexW(None, True, "XJ3_TOPIC_SEAL_TRAY")
    _MUTEX_HOLD = handle
    if not handle:
        return True                      # 创建失败就放行，别把工具锁死
    if ctypes.GetLastError() != 183:     # ERROR_ALREADY_EXISTS
        return True                      # 新建成功，所有权在手
    res = kernel32.WaitForSingleObject(handle, 300)
    if res in (0, 0x80):                 # WAIT_OBJECT_0 / WAIT_ABANDONED
        return True                      # 前任已死，所有权归我们
    return False                         # 真有实例持有所有权


class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.block = None
        self.panel = None
        self.entry = None
        self.lbl_target = None
        self.lbl_status = None
        self.hwnd_target = None
        self.own_hwnds = set()
        self.tracker = TargetTracker(lambda: self.own_hwnds)
        self.tracker.start()
        # v23：悬浮窗跟随 AI 软件——主线程每秒 tick 检查（tkinter 线程安全）
        self._ai_last = None
        self.root.after(1000, self._ai_tick)

    def _ai_tick(self):
        """主线程每秒检查 AI 进程，显隐变化时切换悬浮窗（零跨线程问题）。"""
        try:
            ai = ai_running()
            if ai != self._ai_last:
                self._ai_last = ai
                if ai:
                    self.block.deiconify()
                    log("AI 软件在跑 → 悬浮窗显示")
                else:
                    self.block.withdraw()
                    if self.panel and self.panel.winfo_viewable():
                        self.panel.withdraw()
                    log("AI 软件全关 → 悬浮窗隐藏")
        except Exception as e:
            log("AI 检查异常：%s" % e)
        self.root.after(1000, self._ai_tick)

    # ── 悬浮小方块 ──
    def build_block(self):
        blk = tk.Toplevel(self.root)
        blk.overrideredirect(True)
        blk.attributes("-topmost", True)
        blk.configure(bg="#2563EB")
        w, h = 56, 56
        sw, sh = blk.winfo_screenwidth(), blk.winfo_screenheight()
        blk.geometry("%dx%d+%d+%d" % (w, h, sw - 90, sh - 200))
        lbl = tk.Label(blk, text="封", bg="#2563EB", fg="#FFFFFF",
                       font=("Microsoft YaHei", 20, "bold"))
        lbl.pack(expand=True, fill="both")

        self._drag = {"x": 0, "y": 0, "moved": False, "t": 0}

        def press(ev):
            self._drag = {"x": ev.x, "y": ev.y, "moved": False,
                          "t": time.time() if "time" in dir() else 0}
            blk._px, blk._py = ev.x_root, ev.y_root
            blk._moved = False

        def motion(ev):
            dx, dy = ev.x_root - blk._px, ev.y_root - blk._py
            if abs(dx) + abs(dy) > 4:
                blk._moved = True
            blk.geometry("+%d+%d" % (ev.x_root - blk._px, ev.y_root - blk._py))

        blk.bind("<Button-1>", press)
        blk.bind("<B1-Motion>", motion)
        blk.bind("<ButtonRelease-1>", lambda ev: self.toggle_panel())
        blk.bind("<Button-3>", lambda ev: self.quit())

        self.block = blk
        log("悬浮方块已创建")

    def toggle_panel(self):
        if self.panel and self.panel.winfo_viewable():
            self.panel.withdraw()
        else:
            self.show_panel()

    # ── 面板 ──
    def build_panel(self):
        pn = tk.Toplevel(self.root)
        pn.overrideredirect(True)
        pn.attributes("-topmost", True)
        pn.configure(bg="#FFFFFF", padx=12, pady=10)
        pn.withdraw()
        self.panel = pn

        tk.Label(pn, text="话题封存器", bg="#FFFFFF", fg="#2563EB",
                 font=("Microsoft YaHei", 12, "bold")).pack(anchor="w")
        self.lbl_target = tk.Label(pn, text="目标窗口：（自动捕获）", bg="#FFFFFF",
                                   fg="#6B7280", font=("Microsoft YaHei", 9))
        self.lbl_target.pack(anchor="w", pady=(0, 6))
        tk.Label(pn, text="话题（可输入或点选）：", bg="#FFFFFF", fg="#374151",
                 font=("Microsoft YaHei", 9)).pack(anchor="w")
        self.entry = tk.Entry(pn, width=30, font=("Microsoft YaHei", 11))
        self.entry.pack(anchor="w", pady=(2, 6))
        chips = tk.Frame(pn, bg="#FFFFFF")
        chips.pack(anchor="w", pady=(0, 6))
        for k in EXPAND:
            tk.Button(chips, text=k, width=5, relief="groove",
                      command=lambda k=k: self.entry.insert("end", k)
                      ).pack(side="left", padx=1)
        btn = tk.Button(pn, text="插 入", width=26, bg="#2563EB", fg="#FFFFFF",
                        relief="flat", font=("Microsoft YaHei", 11, "bold"),
                        command=self.on_insert)
        btn.pack(pady=(4, 2))
        self.lbl_status = tk.Label(pn, text="", bg="#FFFFFF", fg="#059669",
                                   font=("Microsoft YaHei", 9), wraplength=280,
                                   justify="left")
        self.lbl_status.pack(anchor="w")

    def show_panel(self):
        self.capture_target()
        self.panel.deiconify()
        self.panel.lift()
        self.panel.attributes("-topmost", True)

    def capture_target(self):
        if self.tracker.hwnd:
            self.hwnd_target = self.tracker.hwnd
            title = self.tracker.title
            self.lbl_target.config(text="目标窗口：%s" % title[:36])

    # ── 插入流程 ──
    def on_insert(self):
        topic = self.entry.get().strip()
        if not topic:
            self.lbl_status.config(text="先输入或点选一个话题", fg="#DC2626")
            return
        clause = build_clause(topic)
        hwnd = self.hwnd_target
        if not hwnd or not win32gui.IsWindow(hwnd):
            self.lbl_status.config(
                text="目标窗口已关闭——先点一下豆包输入框，再点本工具",
                fg="#DC2626")
            return

        self.panel.withdraw()
        self.block.withdraw()
        time.sleep(0.15)
        focus_window(hwnd)
        time.sleep(0.2)

        old = None
        err = None
        try:
            old = get_clipboard_text()
            set_clipboard_text(clause)
        except Exception as e:
            err = "写剪贴板失败：%s" % e
        if err:
            self.lbl_status.config(text=err, fg="#DC2626")
            self.block.deiconify()
            return

        time.sleep(0.05)
        send_ctrl_v()
        time.sleep(0.45)
        try:
            restore_clipboard(old)
        except Exception as e:
            log("剪贴板还原失败：%s" % e)

        self.lbl_status.config(text="已插入 ✓ 记得继续写你的问题", fg="#059669")
        self.block.deiconify()

    def quit(self):
        log("退出：停止追踪、移除托盘图标、关闭界面")
        self.tracker.stop()
        try:
            if _TRAY is not None:
                _TRAY.remove()          # NIM_DELETE：托盘图标干净移除
        except Exception as e:
            log("托盘图标移除失败：%s" % e)
        self.root.destroy()

    def shutdown(self):
        """on_exit 回调入口（与 quit 等效）。"""
        self.quit()

    def run(self):
        self.root.mainloop()


# ── 工具函数 ─────────────────────────────────────────────────
def focus_window(hwnd):
    import win32gui
    import win32api
    import win32con
    try:
        win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
    except Exception:
        pass
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        win32api.keybd_event(0x12, 0, 0, 0)
        win32api.keybd_event(0x12, 0, 2, 0)
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass


def restore_clipboard(old):
    if old:
        set_clipboard_text(old)


# ── 单实例锁 ─────────────────────────────────────────────────
_MUTEX_HOLD = None


def acquire_single_instance():
    """单实例锁：必须按「所有权」判断而非「对象是否存在」——
    前任实例被杀后其残留句柄会让命名互斥体继续存在，
    只查 GetLastError==183 会把「没人持有」误判成「已在跑」。
    正确做法：请求所有权（bInitialOwner=True），再拿 WaitForSingleObject
    复核（WAIT_ABANDONED=前任死亡，所有权归我们；TIMEOUT=真有实例在跑）。"""
    global _MUTEX_HOLD
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.CreateMutexW(None, True, "XJ3_TOPIC_SEAL_TRAY")
    _MUTEX_HOLD = handle
    if not handle:
        return True                      # 创建失败就放行，别把工具锁死
    if ctypes.GetLastError() != 183:     # ERROR_ALREADY_EXISTS
        return True                      # 新建成功，所有权在手
    res = kernel32.WaitForSingleObject(handle, 300)
    if res in (0, 0x80):                 # WAIT_OBJECT_0 / WAIT_ABANDONED
        return True                      # 前任已死，所有权归我们
    return False                         # 真有实例持有所有权


# ── 托盘图标（win32 原生 Shell_NotifyIcon，独立线程，不占主线程）──
# 注意：pywin32 的 win32gui/win32gui_struct 都没有 NOTIFYICONDATA 定义，
# 必须用 ctypes 手工构造结构体（本机实测：win32gui.NOTIFYICONDATA 不存在，
# 旧代码在此静默崩溃导致图标从未被添加）。
WM_XJ3_TRAY = None      # 运行时由 win32con.WM_USER + 21 赋值
_TRAY = None            # TrayIcon 实例（wndproc 回调引用）


def _tray_wndproc(hwnd, msg, wparam, lparam):
    """托盘消息窗口的过程函数（独立托盘线程里运行）。"""
    if _TRAY is not None:
        try:
            handled = _TRAY.wndproc(hwnd, msg, wparam, lparam)
            if handled is not None:
                return handled
        except Exception as e:
            log("托盘窗口过程异常：%s" % e)
    return win32gui.DefWindowProc(hwnd, msg, wparam, lparam)


class TrayIcon:
    """win32 原生托盘图标（ctypes 构造 NOTIFYICONDATA）。
    在自己的线程里：注册窗口类 → 建隐藏窗口 → NIM_ADD → PumpMessages。
    与 tkinter 主循环互不干扰（托盘死在工作线程也不影响悬浮窗/面板）。"""

    def __init__(self, ico_path, tip, on_open, on_exit):
        import win32con
        self.ico_path = ico_path
        self.tip = tip
        self.on_open = on_open          # 托盘线程调用；实现内部自行 marshal
        self.on_exit = on_exit
        self.msg_callback = win32con.WM_USER + 21
        self.hwnd = None
        self._nid = None
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        # 等图标注册完成（最多 5 秒）
        deadline = time.time() + 5
        while time.time() < deadline and self._nid is None:
            time.sleep(0.1)

    def notify(self, msg):
        try:
            nid = self._nid
            if nid is None:
                return
            nid.szInfo = str(msg)[:255]
            nid.szInfoTitle = "话题封存器"
            nid.dwInfoFlags = 0x4                    # NIF_INFO
            import ctypes as _c
            shell32 = _c.WinDLL("shell32")
            shell32.Shell_NotifyIconW(1, ctypes.byref(nid))   # 1 = NIM_MODIFY
        except Exception as e:
            log("托盘气泡失败：%s" % e)

    def wndproc(self, hwnd, msg, wparam, lparam):
        """托盘消息窗口的过程处理（由 _tray_wndproc 委托调用）。"""
        # explorer 重启 → 系统广播 TaskbarCreated → 重新注册托盘图标
        if hasattr(self, '_taskbar_msg') and msg == self._taskbar_msg:
            log("收到 TaskbarCreated → 重新注册托盘图标")
            self.re_add()
            return 0
        if msg == self.msg_callback:
            if lparam == 0x202:                      # WM_LBUTTONUP
                self.on_open()
                return 0
            elif lparam == 0x205:                    # WM_RBUTTONUP
                self.on_exit()
                return 0
            return 0
        return None

    def re_add(self):
        """explorer 重启后重新注册托盘图标（TaskbarCreated 消息触发）。
        复用已有的 NID 结构体（hWnd/uID/uFlags/hIcon/szTip 全在）。"""
        import ctypes as _c
        if self._nid is None:
            log("re_add 失败：_nid 为空")
            return
        shell32 = _c.WinDLL("shell32", use_last_error=True)
        ok = shell32.Shell_NotifyIconW(0, ctypes.byref(self._nid))  # 0 = NIM_ADD
        log("托盘图标 re_add 返回=%s" % ok)
        # 重新设版本
        self._nid.uVersion = 4
        shell32.Shell_NotifyIconW(4, ctypes.byref(self._nid))
        log("托盘图标 re_add NIM_SETVERSION 完成")

    def remove(self):
        try:
            if self._nid is not None:
                import ctypes as _c
                shell32 = _c.WinDLL("shell32")
                shell32.Shell_NotifyIconW(2, ctypes.byref(self._nid))  # 2 = NIM_DELETE
                self._nid = None
        except Exception as e:
            log("托盘图标移除失败：%s" % e)

    def quit_app(self):
        self.remove()
        self.on_exit()

    def _run(self):
        import ctypes
        import win32gui
        import win32api
        import win32con
        hinst = win32api.GetModuleHandle(None)
        wc = win32gui.WNDCLASS()
        wc.hInstance = hinst
        wc.lpszClassName = "XJ3TrayMsgWnd"
        wc.style = 0
        wc.hCursor = win32gui.LoadCursor(0, win32con.IDC_ARROW)
        wc.lpfnWndProc = _tray_wndproc
        try:
            win32gui.RegisterClass(wc)
        except Exception:
            pass                          # 重复注册（重启场景）忽略
        self.hwnd = win32gui.CreateWindow(
            wc.lpszClassName, "XJ3TrayHiddenWin", 0,
            0, 0, 0, 0, 0, 0, hinst, None)
        nid = win32gui.NOTIFYICONDATA() if hasattr(
            win32gui, "NOTIFYICONDATA") else None
        if nid is not None:               # 老版 pywin32 有类定义时用它
            nid.cbSize = ctypes.sizeof(nid)
            nid.hWnd = self.hwnd
            nid.uID = 1
            nid.uFlags = (win32gui.NIF_ICON | win32gui.NIF_MESSAGE |
                          win32gui.NIF_TIP)
            nid.uCallbackMessage = win32con.WM_USER + 21
            nid.hIcon = win32gui.LoadImage(
                hinst, self.ico_path, win32gui.IMAGE_ICON, 0, 0,
                win32gui.LR_DEFAULTSIZE | win32gui.LR_LOADFROMFILE)
            nid.szTip = self.tip
            self._nid = nid
            win32gui.Shell_NotifyIcon(win32gui.NIM_ADD, nid)
            log("托盘图标已添加（Shell_NotifyIcon NIM_ADD）")
            win32gui.PumpMessages()
            log("托盘消息循环退出")
            return
        # ctypes 版（当前机器：win32gui.NOTIFYICONDATA 不存在）
        from ctypes import wintypes

        class NID(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT),
                ("hIcon", wintypes.HICON),
                ("szTip", wintypes.WCHAR * 128),
                ("dwState", wintypes.DWORD),
                ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256),
                ("uVersion", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64),
                ("dwInfoFlags", wintypes.DWORD),
                ("guidItem", ctypes.c_ubyte * 16),
                ("hBalloonIcon", wintypes.HICON),
            ]

        nid = NID()
        nid.cbSize = ctypes.sizeof(nid)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = 0x1 | 0x2 | 0x4               # NIF_ICON | NIF_MESSAGE | NIF_TIP
        nid.uCallbackMessage = win32con.WM_USER + 21
        nid.hIcon = win32gui.LoadImage(
            hinst, self.ico_path, win32gui.IMAGE_ICON, 0, 0,
            win32gui.LR_DEFAULTSIZE | win32gui.LR_LOADFROMFILE)
        if not nid.hIcon:
            log("托盘图标 LoadImage 失败（icon.ico 加载错误）")
        nid.szTip = self.tip
        self._nid = nid
        self._shell32 = shell32
        ok = shell32.Shell_NotifyIconW(0, ctypes.byref(nid))    # 0 = NIM_ADD
        log("托盘图标 NIM_ADD 返回=%s（0=失败）" % ok)
        # NIM_SETVERSION（NOTIFYICON_VERSION_4 = 4）：Win10/11 稳定性
        nid.uVersion = 4
        shell32.Shell_NotifyIconW(4, ctypes.byref(nid))         # 4 = NIM_SETVERSION
        log("托盘图标 NIM_SETVERSION 完成（uVersion=4）")
        # 注册 TaskbarCreated 消息 ID（explorer 重启时系统广播这条消息）
        self._taskbar_msg = win32gui.RegisterWindowMessage("TaskbarCreated")
        log("TaskbarCreated msg_id=%s" % self._taskbar_msg)
        win32gui.PumpMessages()
        log("托盘消息循环退出")


def ctypes_sizeof(obj):
    import ctypes
    return ctypes.sizeof(obj)


# ── 启动 ─────────────────────────────────────────────────────
ICO_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "icon.ico")


def make_ico_file():
    """生成蓝底白⊘托盘图标（多尺寸 ICO），存工具目录（不写 C 盘）。"""
    if os.path.exists(ICO_PATH):
        return ICO_PATH
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([4, 4, 60, 60], fill=(37, 99, 235))
    d.ellipse([10, 10, 54, 54], outline=(255, 255, 255), width=3)
    d.line([(22, 44), (44, 22)], fill=(255, 255, 255), width=4)
    d.line([(30, 44), (44, 30)], fill=(255, 255, 255), width=4)
    img.save(ICO_PATH, format="ICO",
             sizes=[(16, 16), (32, 32), (48, 48), (64, 64)])
    log("托盘图标已生成：" + ICO_PATH)
    return ICO_PATH


def main():
    log("启动：单实例检查")
    if not acquire_single_instance():
        log("已有实例在跑，退出")
        root = tk.Tk()
        root.withdraw()
        messagebox.showinfo("话题封存器", "已经在运行了（屏幕角落的小方块）")
        return
    app = App()
    log("应用初始化完成")
    app.build_block()
    app.build_panel()
    log("悬浮方块与面板就绪")

    ico = make_ico_file()
    global _TRAY
    _TRAY = TrayIcon(
        ico_path=ico,
        tip="话题封存器（点开面板）",
        on_open=app.show_panel,           # 内部 root.after 调度，托盘线程安全
        on_exit=lambda: app.root.after(0, app.shutdown),
    )
    _TRAY.start()
    if _TRAY.hwnd is None:
        log("警告：托盘窗口创建失败（图标未加上）")
    else:
        _TRAY.notify("话题封存器已启动：屏幕角落有蓝色小方块，托盘里也有图标")
        log("托盘气泡通知已发")
    app.run()
    log("主循环退出")


if __name__ == "__main__":
    main()
