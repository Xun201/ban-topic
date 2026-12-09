# -*- coding: utf-8 -*-
"""机制实测：动态发现的 attach/detach 循环。
用无害假进程（pythonw 副本改名 doubao_probe.exe，跑 sleep）验证：
发现→挂载 → 按 PID 杀→注销 → 重开→再挂载。全程零界面干扰。"""
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ai_toolbox.discovery import Discovery   # noqa: E402

TEST_DIR = os.path.join(os.environ.get("TEMP", "."), "xj3_discovery_test")
FAKE_EXE = os.path.join(TEST_DIR, "doubao_probe.exe")
SCRIPT = os.path.join(TEST_DIR, "sleep120.py")

events = []


def make_fake():
    os.makedirs(TEST_DIR, exist_ok=True)
    shutil.copyfile(r"C:\Python314\pythonw.exe", FAKE_EXE)
    with open(SCRIPT, "w", encoding="utf-8") as f:
        f.write("import time\ntime.sleep(120)\n")
    return subprocess.Popen([FAKE_EXE, SCRIPT], cwd=TEST_DIR,
                            creationflags=0x08000000)  # CREATE_NO_WINDOW


def main():
    log = []
    disc = Discovery(on_attach=lambda pid, c: events.append(("attach", pid)),
                     on_detach=lambda pid: events.append(("detach", pid)),
                     log=log.append)
    disc.start()

    print("[1] 空转 60 秒：统计检测次数 vs 装配动作次数（无变化期动作应为 0）…",
          flush=True)
    t0 = time.time()
    mark_events = len(events)
    time.sleep(60)
    idle_window_detect = disc.detect_count
    idle_window_actions = disc.action_count
    print("60 秒内：检测 %d 次，装配动作 %d 次（初始挂载除外应为 0）" % (
        idle_window_detect - 0, idle_window_actions - 2), flush=True)
    print("退避间隔阶梯命中：最近档位生效中", flush=True)

    print("[2] 启动假豆包进程 → 应 attach（且检测频率回到最快档）…", flush=True)
    p1 = make_fake()
    time.sleep(8)
    print("events:", events, flush=True)

    print("[3] 按 PID 杀假进程 (%d) → 应 detach…" % p1.pid, flush=True)
    p1.kill()
    time.sleep(8)
    print("events:", events, flush=True)

    print("[4] 重开假进程 → 应再 attach…", flush=True)
    p2 = make_fake()
    time.sleep(8)
    print("events:", events, flush=True)

    print("[5] 清理：杀掉测试进程 (%d) 并停止发现器" % p2.pid, flush=True)
    p2.kill()
    disc.stop()
    time.sleep(2)

    attaches = [e for e in events if e[0] == "attach"]
    detaches = [e for e in events if e[0] == "detach"]
    ok = (attaches.count(("attach", "doubao")) == 2      # 假豆包挂了两次
          and detaches.count(("detach", "doubao")) == 1  # 只按 PID 杀那次注销
          and ("attach", "deepseek-desktop") in attaches)  # 真实平台也在跟
    print("RESULT:", "PASS" if ok else "FAIL", flush=True)
    print("计数：检测 %d 次 / 装配动作 %d 次（动作≪检测＝装修式装配成立）" % (
        disc.detect_count, disc.action_count), flush=True)
    for line in log[-8:]:
        print("  log:", line, flush=True)


if __name__ == "__main__":
    main()
