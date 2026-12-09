# -*- coding: utf-8 -*-
"""平台动态发现器：周期扫描在跑的 AI 进程 → 现场有哪些平台。
唯一允许出现平台名的地方（宿主侧）；插件层禁平台名由 host.self_check 把关。
数据不出域：只读本机进程名，无任何网络/云端行为。"""
import ctypes
import time

# 平台注册表：进程名小写子串 → (平台id, 人话名)
# 注意：不含裸 "deepseek"——DeepSeek Harness（Bot 平台）进程名含它，会误匹配
PLATFORM_REGISTRY = [
    ("doubao", "doubao", "豆包桌面版"),
    ("tabbit browser", "deepseek-desktop", "DeepSeek 桌面版"),
    ("kimi", "kimi", "Kimi 桌面版"),
    ("wechat", "wechat", "微信"),
    ("weixin", "wechat", "微信"),
]


def _all_proc_names():
    """全部进程名（小写）。权限 0x0410，GetModuleBaseNameW 才肯给名。"""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    ACCESS = 0x0400 | 0x0010
    arr = (ctypes.c_ulong * 4096)()
    cb = ctypes.c_ulong()
    if not psapi.EnumProcesses(ctypes.byref(arr), ctypes.sizeof(arr),
                               ctypes.byref(cb)):
        return set()
    count = cb.value // ctypes.sizeof(ctypes.c_ulong)
    names = set()
    for i in range(count):
        pid = arr[i]
        if not pid:
            continue
        h = kernel32.OpenProcess(ACCESS, False, pid)
        if not h:
            continue
        try:
            buf = ctypes.create_unicode_buffer(260)
            if psapi.GetModuleBaseNameW(h, None, buf, 260):
                names.add(buf.value.lower())
        finally:
            kernel32.CloseHandle(h)
    return names


def live_platforms():
    """当前在跑的 AI 平台 → {平台id: 人话名}。"""
    names = _all_proc_names()
    live = {}
    for pattern, pid, cname in PLATFORM_REGISTRY:
        if pid in live:
            continue
        for n in names:
            if pattern in n:
                live[pid] = cname
                break
    return live


class Discovery:
    """「装修式」动态发现：只看快照有没有变——变了才动一次（attach/detach），
    没变就什么都不做；空闲退避（连续 N 次相同后检测间隔 2s→10s→30s，
    一有变化立刻回 2s）。老板口径：装修完了要住，不许天天重装。"""

    IDLE_STEPS = [2.0, 2.0, 2.0, 5.0, 10.0, 20.0, 30.0]   # 无变化时的间隔阶梯

    def __init__(self, on_attach, on_detach, log=None):
        self.on_attach = on_attach          # fn(platform_id, cname)
        self.on_detach = on_detach          # fn(platform_id)
        self._log = log or (lambda m: None)
        self._known = {}                    # platform_id -> cname（快照）
        self._stop = False
        self._thread = None
        self.detect_count = 0               # 检测次数（含无变化轮）
        self.action_count = 0               # 实际装配动作次数（attach+detach）

    def start(self):
        import threading
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop = True

    def _loop(self):
        step_idx = 0
        while not self._stop:
            self.detect_count += 1
            try:
                live = live_platforms()
                changed = (live != self._known)
                if not changed:
                    # 快照没变：什么都不做，退避加长
                    step_idx = min(step_idx + 1, len(self.IDLE_STEPS) - 1)
                else:
                    step_idx = 0            # 有变化，回最快档
                    # 新平台 → attach
                    for pid, cname in live.items():
                        if pid not in self._known:
                            self._known[pid] = cname
                            self.action_count += 1
                            self._log("发现平台：%s（%s）→ 挂载" % (cname, pid))
                            self.on_attach(pid, cname)
                    # 消失平台 → detach
                    for pid in list(self._known.keys()):
                        if pid not in live:
                            cname = self._known.pop(pid)
                            self.action_count += 1
                            self._log("平台消失：%s（%s）→ 注销 adapter" % (cname, pid))
                            self.on_detach(pid)
            except Exception as e:
                self._log("发现器异常：%s" % e)
            time.sleep(self.IDLE_STEPS[step_idx])
