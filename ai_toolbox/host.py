# -*- coding: utf-8 -*-
"""宿主：adapter 注册、当前平台探测、插件能力匹配与降级、可用性报表、
动态发现装配、插件库启用/禁用、平台名自检。
规范见 汇报资料/插件转接层接口规范_v1_20261209.md（含动态发现三节）。"""
import json
import os
import re

from ai_toolbox.adapters.clipboard_generic import ClipboardGenericAdapter
from ai_toolbox.adapters.base import AdapterBase


class DiscoveredPlatformAdapter(AdapterBase):
    """动态发现出的平台的 adapter（v1 全部走剪贴板路线：能写、不能读）。
    未来某平台的真 adapter（如 UIA read）实现后，在 FACTORY 里替换本类。"""

    def __init__(self, platform_id, cname):
        self.id = platform_id
        self.name = cname
        self.priority = 100            # 具体平台优先于通用兜底(999)
        self.caps = {"insert": True, "read": False, "observe": False}

    def detect(self):
        from ai_toolbox.discovery import live_platforms
        return self.id if self.id in live_platforms() else None

    def insert(self, text):
        return ClipboardGenericAdapter().insert(text)


CONFIG_FILE = "ai_toolbox_config.json"     # 跟程序同目录，不写 C 盘
FORBIDDEN_PLATFORM_WORDS = re.compile(
    r"豆包|doubao|deepseek|tabbit|kimi|微信|wechat|weixin", re.IGNORECASE)

# 接口规范版本（分仓机制的关键）：插件 manifest.requires_interface 必须
# 与此常量一致才允许加载；不匹配 → 拒绝加载并给人话原因。
INTERFACE_VERSION = "1"


class Host:
    def __init__(self, log=None, base_dir=None):
        self.adapters = []           # 按 priority 升序保持
        self.plugins = []            # [{"manifest":…, "obj":PluginBase, "dir":…}]
        self.current_adapter = None
        self._log = log or (lambda msg: None)
        self.base_dir = base_dir or os.getcwd()
        self._discovery = None

    # ── 注册/注销 ──
    def register_adapter(self, adapter):
        self.adapters.append(adapter)
        self.adapters.sort(key=lambda a: getattr(a, "priority", 500))

    def unregister_adapter(self, platform_id):
        before = len(self.adapters)
        self.adapters = [a for a in self.adapters
                         if getattr(a, "id", "") != platform_id]
        if len(self.adapters) != before:
            if self.current_adapter and \
                    self.current_adapter.id == platform_id:
                self.current_adapter = None
            self._log("adapter 已注销：%s" % platform_id)

    # ── 注册 ──
    def register_adapter(self, adapter):
        self.adapters.append(adapter)
        self.adapters.sort(key=lambda a: getattr(a, "priority", 500))

    def register_plugin(self, plugin_obj, manifest, plugin_dir=None):
        self.plugins.append({"manifest": manifest, "obj": plugin_obj,
                             "dir": plugin_dir})

    # ── 平台探测 ──
    def detect_current(self):
        """按 priority 逐个 detect，第一个命中者为当前 adapter；
        全不命中落到剪贴板通用兜底。"""
        for a in self.adapters:
            try:
                hit = a.detect()
            except Exception as e:
                self._log("adapter %s detect 异常：%s" % (a.id, e))
                hit = None
            if hit:
                self.current_adapter = a
                return a
        for a in self.adapters:
            if getattr(a, "id", "") == "clipboard":
                self.current_adapter = a
                return a
        return None

    def get_adapter(self):
        if self.current_adapter is None:
            self.detect_current()
        return self.current_adapter

    # ── 能力匹配与降级（规范 §4）──
    def plugin_availability(self, entry):
        """返回 (可用bool, 当前adapter, 人话原因)。"""
        m = entry["manifest"]
        if not self.is_plugin_enabled(m["id"]):
            return False, self.get_adapter(), "已被用户禁用（插件库中关闭）"
        adapter = self.get_adapter()
        pid = getattr(adapter, "id", "?")
        plats = m.get("platforms", "all")
        if plats != "all" and pid not in plats:
            return False, adapter, "插件不适用于当前平台（%s）" % pid
        missing = [c for c in m.get("required_caps", [])
                   if not getattr(adapter, "caps", {}).get(c)]
        if missing:
            cap_name = {"insert": "写入输入框", "read": "读对话",
                        "observe": "监听新消息"}.get(missing[0], missing[0])
            reason = "当前平台（%s）不支持%s——该平台 adapter 未实现此能力" % (
                adapter.name, cap_name)
            return False, adapter, reason
        return True, adapter, "能力满足"

    # ── 生命周期 ──
    def activate_all(self):
        """探测当前平台并逐插件 init/activate 或记录降级原因。"""
        adapter = self.detect_current()
        for entry in self.plugins:
            ok, adapter, reason = self.plugin_availability(entry)
            obj = entry["obj"]
            try:
                obj.init(self)
                if ok:
                    obj.on_activate(adapter)
                    self._log("插件 %s 可用（平台=%s）" % (
                        entry["manifest"]["name"], adapter.name))
                else:
                    self._log("插件 %s 不可用：%s" % (
                        entry["manifest"]["name"], reason))
            except Exception as e:
                self._log("插件 %s 生命周期异常：%s" % (
                    entry["manifest"]["name"], e))
        return adapter

    def report(self):
        """冒烟报表：adapters + plugins + 可用性。返回行列表。"""
        lines = ["== adapters =="]
        for a in self.adapters:
            lines.append("  " + a.describe())
        adapter = self.get_adapter()
        lines.append("== 当前平台 ==")
        lines.append("  %s (id=%s)" % (adapter.name, adapter.id))
        lines.append("== plugins ==")
        for entry in self.plugins:
            m = entry["manifest"]
            ok, adapter, reason = self.plugin_availability(entry)
            status = "可用" if ok else "不可用"
            lines.append("  %s v%s required=%s → %s（%s）" % (
                m["name"], m["version"], m.get("required_caps"),
                status, reason))
        return lines

    # ── 动态发现与自动装配（规范：动态发现节）──
    def start_discovery(self):
        from ai_toolbox.discovery import Discovery
        self._discovery = Discovery(
            on_attach=self._on_platform_attach,
            on_detach=self._on_platform_detach,
            log=self._log)
        self._discovery.start()
        self._log("动态发现已启动（周期扫描在跑的 AI 平台）")

    def _on_platform_attach(self, platform_id, cname):
        """AI 开了 → 自动挂上该平台的 adapter，无需用户操作。"""
        for a in self.adapters:
            if getattr(a, "id", "") == platform_id:
                return                      # 已挂
        self.register_adapter(DiscoveredPlatformAdapter(platform_id, cname))
        self._log("adapter 已自动挂载：%s（%s）" % (cname, platform_id))
        self.current_adapter = None         # 让下次探测重选（具体平台优先）

    def _on_platform_detach(self, platform_id):
        """AI 关了 → 自动注销该平台 adapter，落回通用兜底。"""
        self.unregister_adapter(platform_id)

    # ── 插件库启用/禁用（规范：插件库节）──
    def _config_path(self):
        return os.path.join(self.base_dir, CONFIG_FILE)

    def load_config(self):
        try:
            with open(self._config_path(), encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"disabled_plugins": []}

    def save_config(self, cfg):
        with open(self._config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)

    def is_plugin_enabled(self, plugin_id):
        cfg = self.load_config()
        return plugin_id not in cfg.get("disabled_plugins", [])

    def set_plugin_enabled(self, plugin_id, enabled):
        cfg = self.load_config()
        disabled = cfg.get("disabled_plugins", [])
        if enabled and plugin_id in disabled:
            disabled.remove(plugin_id)
        elif not enabled and plugin_id not in disabled:
            disabled.append(plugin_id)
        cfg["disabled_plugins"] = disabled
        self.save_config(cfg)
        self._log("插件 %s 已%s" % (plugin_id, "启用" if enabled else "禁用"))

    # ── 平台名自检（规范：平台盲性节）──
    def self_check_plugins(self, plugins_root):
        """扫 plugins/ 下全部插件源码，命中平台名=违反「写一次处处用」。
        返回 (违规数, [描述])。插件违反此条＝不接受。"""
        violations = []
        for root, dirs, files in os.walk(plugins_root):
            dirs[:] = [d for d in dirs if d not in ("__pycache__",)]
            for fn in files:
                if not fn.endswith((".py", ".json")):
                    continue
                p = os.path.join(root, fn)
                try:
                    content = open(p, encoding="utf-8").read()
                except Exception:
                    continue
                hits = FORBIDDEN_PLATFORM_WORDS.findall(content)
                if hits:
                    violations.append("%s 命中平台名 %s" % (
                        os.path.relpath(p, plugins_root), sorted(set(hits))))
        if violations:
            self._log("自检警告：插件源码出现平台名（写一次处处用被破坏）")
        return len(violations), violations
