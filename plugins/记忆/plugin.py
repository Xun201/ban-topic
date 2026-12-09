# -*- coding: utf-8 -*-
"""「记忆」插件（只写形态）：记住插件自己的使用记录，不读对话。
只记录用户在本工具里的操作：点了哪个话题、什么时间、累计多少次。
数据存本机明文 JSON，用户可自己打开看、自己改、自己删。
本插件承诺：不读对话、不读剪贴板历史、不读窗口文本、不联网、不上传、
不做统计埋点。平台名一律不出现（插件平台盲性）。"""
import json
import os
import time

from ai_toolbox.plugins.base import PluginBase


class MemoryPlugin(PluginBase):
    """使用记录器：宿主在用户每次成功插入后调用 record_usage(topic)。
    caps 只声明 insert（递话用）；明确不声明 read/observe。"""

    id = "memory"
    name = "记忆"
    priority = 500
    caps = {"insert": True, "read": False, "observe": False}

    def __init__(self, store_path=None):
        self._explicit_path = store_path
        self.store_path = store_path

    # ── 生命周期 ──
    def detect(self):
        return None                      # 记忆插件不探测平台

    def insert(self, text):
        raise NotImplementedError       # 由宿主经 adapter 递话，本插件不直接写

    def init(self, host):
        self.host = host
        if not self.store_path:
            # 通用加载器不带路径：用宿主的 base_dir（exe/仓库根，不进 C 盘）
            self.store_path = os.path.join(getattr(host, "base_dir", "."),
                                           "memory.json")
        self._ensure()

    # ── 存储结构（明文 JSON，用户可读可改）──
    def _ensure(self):
        if not os.path.exists(self.store_path):
            self._write({"topics": {}})
        try:
            with open(self.store_path, encoding="utf-8") as f:
                json.load(f)
        except Exception:
            self._write({"topics": {}})   # 文件损坏就重置，不崩

    def _read(self):
        try:
            with open(self.store_path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"topics": {}}

    def _write(self, data):
        tmp = self.store_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.store_path)

    # ── 记录（只记用户自己的操作）──
    def record_usage(self, topic):
        t = (topic or "").strip()
        if not t:
            return
        data = self._read()
        topics = data.setdefault("topics", {})
        entry = topics.setdefault(t, {"count": 0, "last": ""})
        entry["count"] += 1
        entry["last"] = time.strftime("%Y-%m-%d %H:%M")
        data["updated"] = time.strftime("%Y-%m-%d %H:%M")
        self._write(data)

    def clear(self):
        self._write({"topics": {}})

    # ── 面板需要的统计 ──
    def stats(self):
        """返回 [(话题, 次数, 最后使用时间)]，按次数降序、次数同则按时间新者先。"""
        data = self._read()
        rows = []
        for topic, e in data.get("topics", {}).items():
            rows.append((topic, e.get("count", 0), e.get("last", "")))
        rows.sort(key=lambda r: (-r[1], r[2]), reverse=False)
        rows.sort(key=lambda r: -r[1])
        return rows

    def last_used(self):
        """最近用过的话题：(话题, 时间) 或 None。"""
        rows = self.stats()
        if not rows:
            return None
        rows_time = sorted(rows, key=lambda r: r[2], reverse=True)
        return rows_time[0][0], rows_time[0][2]

    def total_count(self):
        return sum(r[1] for r in self.stats())

    def on_activate(self, adapter):
        pass

    def on_deactivate(self):
        pass
