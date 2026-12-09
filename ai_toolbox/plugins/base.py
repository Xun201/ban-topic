# -*- coding: utf-8 -*-
"""plugin 基类 + manifest 加载器。manifest 字段见接口规范 §3。"""
import json
import os


class PluginBase:
    manifest = {}                # 子类/加载器填充

    def init(self, host):
        """宿主加载后调用一次。host 提供 get_adapter() / log()。"""

    def on_activate(self, adapter):
        """平台切换且能力满足时调用。"""

    def on_deactivate(self):
        """平台变为不满足时调用。插件应停动作，不许报错。"""


def load_manifest(plugin_dir):
    """读 plugin_dir/manifest.json；缺字段返回 None 并由调用方记日志。"""
    path = os.path.join(plugin_dir, "manifest.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8-sig") as f:   # 兼容带 BOM 的 UTF-8
            m = json.load(f)
        for key in ("id", "name", "version", "required_caps", "platforms"):
            if key not in m:
                return None
        return m
    except Exception:
        return None
