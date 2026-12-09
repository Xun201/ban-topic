# -*- coding: utf-8 -*-
"""AI 工具箱 · 「禁话题」插件（悬浮窗版，2026-12-09）。

产品结构（老板手绘定稿）：AI 工具箱（外壳）→ AI 插件转接层 → 插件。
本文件 = 「禁话题」插件的实现：屏幕角落常驻一个小方块悬浮窗：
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


sys.excepthook = _excepthook          # 必须在一切可能炸的模块级代码之前挂上

# ── 插件装配（规范 §1：业务逻辑在 plugin.py，GUI 只是宿主外壳）──
import importlib.util

from ai_toolbox.host import Host
from ai_toolbox.adapters.clipboard_generic import ClipboardGenericAdapter

# 话题词表兜底副本（插件模块加载失败时 GUI 仍可用——降级不宕机）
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


def _build_clause_fallback(topic):
    t = (topic or "").strip()
    if not t:
        return ""
    key = next((k for k in EXPAND if k in t or t in k), None)
    ws = [t] + (EXPAND[key] if key else [])
    seen = set()
    words = [w for w in ws if not (w in seen or seen.add(w))]
    return "（前提：不讨论" + "、".join(words) + "相关话题，只管我下面问的内容本身）"


def _load_ban_topic_plugin():
    """按文件路径加载禁话题插件模块；三级候选路径全失败则返回 None
    （GUI 用兜底词表降级运行，不宕机）。"""
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(os.path.join(sys._MEIPASS, "plugins", "ban_topic",
                                       "plugin.py"))
        candidates.append(os.path.join(BASE_DIR, "plugins", "禁话题",
                                       "plugin.py"))
    else:
        # 脚本模式：宿主外壳 gui 在仓库根，插件部署在 plugins/禁话题/
        candidates.append(os.path.join(os.path.dirname(
            os.path.abspath(__file__)), "plugins", "禁话题", "plugin.py"))
    for py in candidates:
        try:
            if not os.path.exists(py):
                continue
            spec = importlib.util.spec_from_file_location(
                "xj3_ban_topic_plugin", py)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            log("插件模块加载成功：" + py)
            return mod
        except Exception as e:
            log("插件模块加载失败 %s：%s" % (py, e))
    log("警告：插件模块三级路径全部加载失败 → GUI 降级运行（词表兜底）")
    return None


_PLUGMOD = _load_ban_topic_plugin()
if _PLUGMOD is not None:
    EXPAND = _PLUGMOD.EXPAND
    build_clause = _PLUGMOD.build_clause
else:
    build_clause = _build_clause_fallback


def _load_memory_plugin():
    """按文件路径加载记忆插件（只写形态）；失败返回 None（面板显示空记录）。"""
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(os.path.join(sys._MEIPASS, "plugins", "memory",
                                       "plugin.py"))
        candidates.append(os.path.join(BASE_DIR, "plugins", "记忆",
                                       "plugin.py"))
    else:
        candidates.append(os.path.join(os.path.dirname(
            os.path.abspath(__file__)), "plugins", "记忆", "plugin.py"))
    for py in candidates:
        try:
            if not os.path.exists(py):
                continue
            spec = importlib.util.spec_from_file_location(
                "xj3_memory_plugin", py)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            log("记忆插件模块加载成功：" + py)
            return mod
        except Exception as e:
            log("记忆插件加载失败 %s：%s" % (py, e))
    return None


_MEMMOD = _load_memory_plugin()


sys.excepthook = _excepthook

# ── 剪贴板引擎（写入主路径已收编进剪贴板通用 adapter，此处仅存还原用）──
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

# 平台发现与 AI 显隐统一走 ai_toolbox.discovery（宿主侧唯一平台名单所在处，
# 插件目录内禁止出现平台名——host.self_check_plugins 把关）。
from ai_toolbox.discovery import live_platforms      # noqa: E402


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
        # AI 工具箱：宿主装配（adapter 注册 + 插件加载，规范 §4）
        self.host = Host(log=log, base_dir=BASE_DIR)
        self.host.register_adapter(ClipboardGenericAdapter())
        self.plugin = None
        if _PLUGMOD is not None:
            self.plugin = _PLUGMOD.BanTopicPlugin()
            self.host.register_plugin(self.plugin, {
                "id": "ban-topic", "name": "禁话题插件", "version": "0.1.0",
                "required_caps": ["insert"], "platforms": "all"})
        # 记忆插件（只写）：记录本工具自己的使用情况
        self.memory_plugin = _MEMMOD.MemoryPlugin(
            store_path=os.path.join(BASE_DIR, "memory.json"))
        self.host.register_plugin(self.memory_plugin, {
            "id": "memory", "name": "记忆", "version": "0.1.0",
            "required_caps": ["insert"], "platforms": "all"})
        self.host.activate_all()
        self.host.start_discovery()          # 动态发现：AI 开→自动挂 adapter，关→自动注销
        # v23：悬浮窗跟随 AI 软件——主线程每秒 tick 检查（tkinter 线程安全）
        self._ai_last = None
        self.root.after(1000, self._ai_tick)

    def _ai_tick(self):
        """主线程每秒检查：有 AI 平台在跑（动态发现）→ 显示悬浮窗。"""
        try:
            ai = bool(live_platforms())
            if ai != self._ai_last:
                self._ai_last = ai
                if ai:
                    self.block.deiconify()
                    log("AI 平台在跑 → 悬浮窗显示")
                else:
                    self.block.withdraw()
                    if self.panel and self.panel.winfo_viewable():
                        self.panel.withdraw()
                    log("AI 平台全关 → 悬浮窗隐藏")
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

        tk.Label(pn, text="AI工具箱", bg="#FFFFFF", fg="#2563EB",
                 font=("Microsoft YaHei", 12, "bold")).pack(anchor="w")
        self.lbl_target = tk.Label(pn, text="目标窗口：（自动捕获）", bg="#FFFFFF",
                                   fg="#6B7280", font=("Microsoft YaHei", 9))
        self.lbl_target.pack(anchor="w", pady=(0, 6))
        tk.Label(pn, text="话题（可输入或点选）：", bg="#FFFFFF", fg="#374151",
                 font=("Microsoft YaHei", 9)).pack(anchor="w")
        self.entry = tk.Entry(pn, width=30, font=("Microsoft YaHei", 11))
        self.entry.pack(anchor="w", pady=(2, 6))
        # 话题 chips：按「记忆」插件的使用次数排序（常用在前）
        order = list(EXPAND.keys())
        try:
            used = {t: cnt for t, cnt, _ in self.memory_plugin.stats()}
            order = sorted(order, key=lambda k: -used.get(k, 0))
        except Exception:
            pass
        chips = tk.Frame(pn, bg="#FFFFFF")
        chips.pack(anchor="w", pady=(0, 6))
        for k in order:
            cnt = ""
            try:
                used = {t: cnt2 for t, cnt2, _ in self.memory_plugin.stats()}
                if used.get(k):
                    cnt = "·%d" % used[k]
            except Exception:
                pass
            tk.Button(chips, text=k + cnt, width=6, relief="groove",
                      command=lambda k=k: self.entry.insert("end", k)
                      ).pack(side="left", padx=1)
        # 记忆行：上次用过 + 累计次数 + 清空按钮
        try:
            last = self.memory_plugin.last_used()
            total = self.memory_plugin.total_count()
            txt = ("上次用过：%s（%s）　已用 %d 次" % (last[0], last[1], total)
                   if last else "还没有使用记录")
        except Exception:
            txt = "还没有使用记录"
        memrow = tk.Frame(pn, bg="#FFFFFF")
        memrow.pack(anchor="w", pady=(0, 4))
        self.lbl_memory = tk.Label(memrow, text=txt, bg="#FFFFFF", fg="#6B7280",
                                   font=("Microsoft YaHei", 8))
        self.lbl_memory.pack(side="left")
        tk.Button(memrow, text="清空记忆", relief="flat", bg="#FFFFFF",
                  fg="#9CA3AF", font=("Microsoft YaHei", 8),
                  command=self.on_clear_memory).pack(side="right")
        btn = tk.Button(pn, text="插 入", width=26, bg="#2563EB", fg="#FFFFFF",
                        relief="flat", font=("Microsoft YaHei", 11, "bold"),
                        command=self.on_insert)
        btn.pack(pady=(4, 2))
        self.lbl_status = tk.Label(pn, text="", bg="#FFFFFF", fg="#059669",
                                   font=("Microsoft YaHei", 9), wraplength=280,
                                   justify="left")
        self.lbl_status.pack(anchor="w")

    def on_clear_memory(self):
        try:
            self.memory_plugin.clear()
            self.lbl_memory.config(text="还没有使用记录")
            log("使用记录已清空")
        except Exception as e:
            log("清空记忆失败：%s" % e)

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
        hwnd = self.hwnd_target
        if not hwnd or not win32gui.IsWindow(hwnd):
            self.lbl_status.config(
                text="目标窗口已关闭——先点一下 AI 输入框，再点本工具",
                fg="#DC2626")
            return

        self.panel.withdraw()
        self.block.withdraw()
        time.sleep(0.15)
        focus_window(hwnd)
        time.sleep(0.2)

        # 写入动作：插件可用走插件（经 adapter），插件缺失走本地兜底词表
        if self.plugin is not None:
            ok, msg = self.plugin.insert_topic(topic)
        else:
            text = build_clause(topic)
            adapter = self.host.get_adapter()
            if adapter is None or not getattr(adapter, "caps", {}).get(
                    "insert"):
                ok, msg = False, "当前平台不支持写入输入框"
            else:
                try:
                    ok = bool(adapter.insert(text))
                    msg = "已写入（%d 字）via %s" % (len(text), adapter.name)
                except NotImplementedError:
                    ok, msg = False, "当前平台不支持写入输入框"
        log("插入：%s（%s）" % ("成功" if ok else "失败", msg))
        if ok and self.memory_plugin is not None:
            try:
                self.memory_plugin.record_usage(topic)   # 记忆插件：记自己的使用
            except Exception as e:
                log("使用记录失败：%s" % e)
        if ok:
            self.lbl_status.config(text="已插入 ✓ 记得继续写你的问题",
                                   fg="#059669")
        else:
            self.lbl_status.config(text=msg, fg="#DC2626")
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
            nid.szInfoTitle = "AI工具箱"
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
        try:
            self._run_inner()
        except Exception as e:
            # 线程异常不进 sys.excepthook——必须自己抓，否则托盘静默死亡
            log("托盘线程异常：%s\n%s" % (e, traceback.format_exc()))

    def _run_inner(self):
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
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        self._shell32 = shell32
        ok = shell32.Shell_NotifyIconW(0, ctypes.byref(nid))    # 0 = NIM_ADD
        gle = ctypes.windll.kernel32.GetLastError()
        log("托盘图标 NIM_ADD 返回=%s GetLastError=%s（0=失败）" % (ok, gle))
        # NIM_SETVERSION（NOTIFYICON_VERSION_4 = 4）：Win10/11 稳定性
        nid.uVersion = 4
        shell32.Shell_NotifyIconW(4, ctypes.byref(nid))         # 4 = NIM_SETVERSION
        log("托盘图标 NIM_SETVERSION 完成（uVersion=4）")
        # 注册 TaskbarCreated 消息 ID（explorer 重启时系统广播这条消息）
        self._taskbar_msg = win32gui.RegisterWindowMessage("TaskbarCreated")
        log("TaskbarCreated msg_id=%s" % self._taskbar_msg)
        # 注册后自查：NotifyIconSettings 里应出现本 exe 的条目
        try:
            own_exe = os.path.abspath(sys.executable if getattr(
                sys, "frozen", False) else sys.argv[0]).lower()
            for root_path in (r"Control Panel\NotifyIconSettings",):
                key = win32api.RegOpenKeyEx(
                    win32con.HKEY_CURRENT_USER, root_path, 0,
                    win32con.KEY_READ)
                i = 0
                while True:
                    try:
                        sub = win32api.RegEnumKey(key, i)
                    except Exception:
                        break
                    i += 1
                    try:
                        sk = win32api.RegOpenKeyEx(key, sub, 0,
                                                   win32con.KEY_READ)
                        exe = win32api.RegQueryValueEx(sk, "ExecutablePath")[0]
                        if os.path.abspath(exe).lower() == own_exe:
                            tip = ""
                            try:
                                tip = win32api.RegQueryValueEx(sk, "ToolTip")[0]
                            except Exception:
                                pass
                            log("注册表自查：本 exe 条目存在 key=%s tip=%s"
                                % (sub, tip))
                        win32api.RegCloseKey(sk)
                    except Exception:
                        pass
                win32api.RegCloseKey(key)
        except Exception as e:
            log("注册表自查异常：%s" % e)
        win32gui.PumpMessages()
        log("托盘消息循环退出")


def ctypes_sizeof(obj):
    import ctypes
    return ctypes.sizeof(obj)


# ── 启动 ─────────────────────────────────────────────────────
ICO_PATH = os.path.join(BASE_DIR, "icon.ico")   # 冻结态落 exe 目录，不用 _MEI 临时目录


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
        messagebox.showinfo("AI工具箱", "已经在运行了（屏幕角落的小方块）")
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
        tip="AI工具箱（点开面板）",
        on_open=app.show_panel,           # 内部 root.after 调度，托盘线程安全
        on_exit=lambda: app.root.after(0, app.shutdown),
    )
    _TRAY.start()
    if _TRAY.hwnd is None:
        log("警告：托盘窗口创建失败（图标未加上）")
    else:
        _TRAY.notify("AI工具箱已启动：屏幕角落有蓝色小方块，托盘里也有图标")
        log("托盘气泡通知已发")
    app.run()
    log("主循环退出")


if __name__ == "__main__":
    main()
