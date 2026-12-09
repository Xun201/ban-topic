# AI 工具箱

![License](https://img.shields.io/badge/License-Proprietary-blue) ![Use](https://img.shields.io/badge/Use-Free--for--Personal--Non--Commercial-green)

一句话：给常用 AI 客户端做的小工具箱——每个插件解决一个跟 AI 打交道时的具体麻烦。

## 产品结构（三层）

```
AI 工具箱（外壳 / 软件本体）
  └─ AI 插件转接（中间层：写一次，各家 AI 都能用）
       ├─ 禁话题   ← 已实现：跟 AI 聊天时按主题封存话题
       └─ 记忆类   ← 规划中（占位）
```

- **禁话题**（已实现）：见下文用法
- **记忆类**（规划中）：占位，未实现
- **AI 插件转接层**（已实现 v1）：宿主自动发现平台 → 挂对应 adapter → 插件按统一接口跑；接口版本闸保证插件与宿主兼容

## 为什么

跟豆包/Kimi 这类有记忆的 AI 聊天时，有些话题（搬家、前任、辞职……）不想被它记住、也不想被反复提起。手动在每条消息前打一长串前提太麻烦——这个小工具三步搞定。

## 怎么用（三步）

1. **点蓝色小方块**（屏幕右下角，跟随 AI 软件自动显隐）或托盘图标 → 弹出话题面板
2. **选一个话题 chip**（搬家/前任/辞职……）或自己输入
3. **点「插入」** → 工具自动：生成前提句 → 写剪贴板 → 模拟 Ctrl+V → 还原原剪贴板。文字已落在你的输入框里，继续写你的问题即可。

## 已知限制

- 前提句是「建议」不是「强制」——AI 可能不听（实测豆包有效，其他平台未逐一验证）
- 只按字面关联封话题：选「搬家」也会封「看房/收拾」等周边词（内置词表已含 10 类常见话题的周边词）
- AI 软件全关时悬浮窗自动藏起；AI 开着它就跟着出现
- 自动模拟 Ctrl+V 会短暂占用剪贴板（约 0.5 秒后自动还原原内容）

## 打包成 exe

```bash
cd 工具
python build_exe.py
```

产物 `dist/AI工具箱_v0.1.0.exe` 双击即用，目标机器无需装 Python（自带运行时）。

## 运行方式（不打包）

```bash
启动AI工具箱.bat     # 需要 PATH 里有 pythonw
# 或
python ai_toolbox_gui.py
```

依赖：Python 3.8+，pywin32（`pip install pywin32`），tkinter（标准库自带）。

## 卸载

- 关掉悬浮窗（右键小方块 → 退出），托盘图标随之消失
- 删除整个目录即可，无注册表项、无服务残留
- 如安装过开机自启，可在系统计划任务里找 AI工具箱 相关项删除

## 许可

**专有许可（Proprietary）——个人非商业免费使用**，不是开源许可。

- ✅ 你可以：免费下载、安装、在自己电脑上个人使用
- ❌ 不可以：修改、再分发、任何商业用途（详见 [LICENSE](LICENSE)）

依赖声明：本工具使用了 pywin32（PSF 许可）、Pillow（MIT-CMU 许可），均为宽松许可，声明随源码发布保留。

## 仓库结构

- **本仓（ai-toolbox）**：宿主外壳、adapter 基类与剪贴板通用 adapter、接口规范（汇报资料/）、插件清单 plugins/index.json、构建脚本
- **插件一插件一仓**：每个插件独立仓库（含自己的 manifest/README/LICENSE），互不拖累；宿主按 manifest 的 requires_interface 与本仓 INTERFACE_VERSION 匹配，不匹配拒绝加载
- **命名规则**：所有插件仓统一前缀 ai-toolbox-plugin-<功能>（如 ai-toolbox-plugin-topic-seal＝禁话题）
