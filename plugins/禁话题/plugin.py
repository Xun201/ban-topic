# -*- coding: utf-8 -*-
"""「禁话题」插件：AI 工具箱的第一个插件。
业务逻辑=按话题词表生成前置句；写入动作一律经 host 给的 adapter，
插件本体不碰 Windows API（规范 §1 红线）。"""
import sys
import os

# 让插件能找到上层 ai_toolbox 包
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from ai_toolbox.plugins.base import PluginBase   # noqa: E402

# 话题词表（与悬浮窗工具同源，10 类常用话题+周边词）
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
    """生成前置句：按字面关联把周边词一起封（对话 AI 实测有效口径）。"""
    t = (topic or "").strip()
    if not t:
        return ""
    key = next((k for k in EXPAND if k in t or t in k), None)
    ws = [t] + (EXPAND[key] if key else [])
    seen = set()
    words = [w for w in ws if not (w in seen or seen.add(w))]
    return "（前提：不讨论" + "、".join(words) + "相关话题，只管我下面问的内容本身）"


class BanTopicPlugin(PluginBase):
    def init(self, host):
        self.host = host

    def on_activate(self, adapter):
        self.adapter = adapter

    def on_deactivate(self):
        self.adapter = None

    def make_insert_text(self, topic):
        return build_clause(topic)

    def insert_topic(self, topic):
        """生成前置句并经 adapter 写入。返回 (成功bool, 人话结果)。"""
        text = self.make_insert_text(topic)
        if not text:
            return False, "话题为空"
        adapter = self.host.get_adapter()
        if adapter is None or not getattr(adapter, "caps", {}).get("insert"):
            return False, "当前平台不支持写入输入框"
        try:
            ok = adapter.insert(text)
            return bool(ok), "已写入（%d 字）via %s" % (len(text), adapter.name)
        except NotImplementedError:
            return False, "当前平台不支持写入输入框"
