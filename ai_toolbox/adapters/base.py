# -*- coding: utf-8 -*-
# ════════════════════════════════════════════════════════════════
# 【碰 AI 软件的红线清单——楼房与装修（老板 2026-12-09 口径，硬约束）】
#
# 允许（只读/外围）：
#   - 枚举本机进程名、看窗口标题与类名
#   - 只读方式读 UIA 无障碍树（不触发任何软件内部改动）
#   - 模拟键盘输入（Ctrl+V、快捷键）往当前聚焦输入框写字
#
# 禁止（一条都不许出现在任何 adapter/宿主/插件代码里）：
#   - 改 AI 软件安装目录里的任何文件
#   - 改它的启动参数、快捷方式、调用方式（不要求用户加参数、不开调试端口）
#   - 改它的注册表项或配置文件
#   - 注入 DLL、打补丁、hook 它的进程
#   - 往它里面装扩展/插件
#
# 违反任意一条 = 事故。本文件所在层是唯一可以「碰平台」的地方，
# 插件层连平台名都不许出现（host.self_check_plugins 把关）。
# ════════════════════════════════════════════════════════════════
"""adapter 基类：能力声明 + 接口契约。规范见 汇报资料/插件转接层接口规范_v1_20261209.md。"""


class AdapterBase:
    """平台适配器基类。一个子类只管一个平台（或通用兜底）。
    caps 是自报家门：宿主据此做能力匹配与降级，不做运行时推翻。"""

    id = "base"
    name = "base"
    priority = 500                    # detect 命中优先级，小者优先；通用兜底 = 999
    caps = {"insert": False, "read": False, "observe": False}

    def detect(self):
        """判断当前前台聚焦场景是否属于本平台。命中返回平台 id，否则 None。
        必须快速（<100ms）、不许弹窗。"""
        return None

    def insert(self, text):
        """写入当前聚焦输入框。仅 caps['insert']=True 时保证可用。"""
        raise NotImplementedError("本 adapter 不支持 insert")

    def read_messages(self):
        """读当前对话正文。仅 caps['read']=True 时保证可用。"""
        raise NotImplementedError("本 adapter 不支持 read")

    def observe(self, callback):
        """监听新消息。仅 caps['observe']=True 时保证可用。"""
        raise NotImplementedError("本 adapter 不支持 observe")

    def describe(self):
        caps_on = [k for k, v in self.caps.items() if v]
        return "%s(id=%s, priority=%s, caps=[%s])" % (
            self.name, self.id, self.priority, ",".join(caps_on) or "无")
