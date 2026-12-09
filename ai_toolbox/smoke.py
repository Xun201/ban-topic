# -*- coding: utf-8 -*-
"""AI 工具箱冒烟入口：动态发现平台、自动装配 adapter、插件库与可用性报表。
运行：python ai_toolbox/smoke.py   （无 GUI、无写入动作；发现器跑一轮即停）"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ai_toolbox.host import Host, INTERFACE_VERSION    # noqa: E402
from ai_toolbox.adapters.clipboard_generic import ClipboardGenericAdapter  # noqa: E402
from ai_toolbox.plugins.base import load_manifest    # noqa: E402

PLUGINS_ROOT = os.path.join(ROOT, "plugins")


def load_plugins(host, log):
    """扫 plugins/（部署目录：各插件仓的落地实例）。
    读 manifest → 接口版本闸 → 启用/禁用配置 → 装配。"""
    for name in sorted(os.listdir(PLUGINS_ROOT)):
        pdir = os.path.join(PLUGINS_ROOT, name)
        if not os.path.isdir(pdir):
            continue
        m = load_manifest(pdir)
        if m is None:
            log("跳过 %s（无 manifest 或字段缺失）" % name)
            continue
        # 接口版本闸：requires_interface ≠ 宿主 INTERFACE_VERSION → 拒绝加载
        req = str(m.get("requires_interface", "?"))
        if req != INTERFACE_VERSION:
            log("拒绝加载插件 %s：该插件需要接口 v%s，当前宿主是 v%s，"
                "请升级工具箱或换用匹配版本的插件" % (
                    m.get("name", name), req, INTERFACE_VERSION))
            continue
        plugin_obj = None
        py = os.path.join(pdir, "plugin.py")
        if os.path.exists(py):
            try:
                import importlib.util
                import hashlib
                mod_name = "xj3_plugin_" + hashlib.md5(
                    pdir.encode("utf-8")).hexdigest()[:8]
                spec = importlib.util.spec_from_file_location(mod_name, py)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                from ai_toolbox.plugins.base import PluginBase
                for attr in dir(mod):
                    v = getattr(mod, attr)
                    if isinstance(v, type) and issubclass(v, PluginBase) \
                            and v is not PluginBase:
                        plugin_obj = v()
                        break
            except Exception as e:
                log("加载 %s/plugin.py 失败：%s" % (name, e))
        if plugin_obj is not None:
            host.register_plugin(plugin_obj, m, pdir)
        else:
            log("插件 %s 无可加载类" % name)


def main():
    log_lines = []
    host = Host(log=log_lines.append, base_dir=ROOT)
    host.register_adapter(ClipboardGenericAdapter())   # 通用兜底永远在
    load_plugins(host, log_lines.append)

    # 平台名自检（插件违反平台盲性＝不接受）
    vcount, violations = host.self_check_plugins(PLUGINS_ROOT)
    log_lines.append("平台名自检：%d 处违规" % vcount)
    for v in violations:
        log_lines.append("  违规：%s" % v)

    # 动态发现：立即扫一轮 + 自动装配（smoke 模式不驻留）
    from ai_toolbox.discovery import live_platforms
    live = live_platforms()
    log_lines.append("== 动态发现 ==")
    if not live:
        log_lines.append("  当前无在跑的 AI 平台 → 落到剪贴板通用兜底")
    for pid, cname in live.items():
        host._on_platform_attach(pid, cname)
        log_lines.append("  发现平台：%s（%s）→ adapter 已挂载" % (cname, pid))

    lines = host.report()
    out = "\n".join(log_lines + [""] + lines)
    print(out)
    return out


if __name__ == "__main__":
    main()
