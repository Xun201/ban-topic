# -*- coding: utf-8 -*-
"""打包 AI 工具箱为独立 exe（PyInstaller onefile + noconsole）。

用法：在本脚本所在目录执行
    python build_exe.py
产物：dist/AI工具箱_v0.1.0.exe（自带 Python 运行时，目标机器无需装 Python）
依赖：pip install pyinstaller（构建机需要；运行时零第三方依赖，
      tkinter/pywin32 由 PyInstaller 自动收集）
"""
import hashlib
import os
import subprocess
import sys

VER = "0.1.1"
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "ai_toolbox_gui.py")
DIST_DIR = os.path.join(HERE, "dist")
EXE_NAME = "AI工具箱_v%s" % VER


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    if not os.path.exists(SRC):
        raise SystemExit("源码不存在: " + SRC)
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile", "--noconfirm", "--noconsole",
        "--name", EXE_NAME,
        "--add-data", os.path.join(HERE, "plugins", "禁话题",
                                   "plugin.py") + ";plugins/ban_topic",
        "--add-data", os.path.join(HERE, "plugins", "记忆",
                                   "plugin.py") + ";plugins/memory",
        "--hiddenimport", "ai_toolbox.plugins.base",
        "--hiddenimport", "ai_toolbox.plugins",
        "--distpath", DIST_DIR,
        "--workpath", os.path.join(HERE, "build"),
        "--specpath", os.path.join(HERE, "build"),
        SRC,
    ]
    print("CMD:", " ".join(cmd))
    r = subprocess.run(cmd)
    if r.returncode != 0:
        raise SystemExit("PyInstaller 构建失败 rc=%d" % r.returncode)

    exes = [f for f in os.listdir(DIST_DIR) if f.endswith(".exe")]
    if not exes:
        raise SystemExit("dist 目录无 exe")
    exe = os.path.join(DIST_DIR, exes[0])
    print("产物:", exe)
    print("SHA256:", sha256_file(exe))
    print("大小:", os.path.getsize(exe), "字节")


if __name__ == "__main__":
    main()
