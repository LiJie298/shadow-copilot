<div align="center">

# ✦ Shadow Copilot · 影子随行

**点哪读哪的 macOS 原生液态玻璃 AI 副驾 & 休息期自主复盘引擎**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![macOS 14+](https://img.shields.io/badge/macOS-14%2B%20Sonoma%20%2F%20Sequoia-black?logo=apple)](https://www.apple.com/macos/)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/pip%20dependencies-0-brightgreen)](#)
[![Providers](https://img.shields.io/badge/LLM-DeepSeek%20%7C%20OpenAI%20%7C%20Claude%20%7C%20Gemini%20%7C%20Ollama%20%7C%20Antigravity-6366f1)](#-30-秒多模型极速上手)

[English README](README.md) · [技术架构文档](ARCHITECTURE.md) · [参与贡献](CONTRIBUTING.md)

<br />

<img src="assets/demo.gif" alt="Shadow Copilot 影子随行实机演示" width="800" />

</div>

---

> **不是又一个“复制粘贴聊天框”，也不是吵闹的屏幕旁白员。**
>
> **Shadow Copilot（影子随行）** 是一枚 99% 点击穿透、随鼠标轻盈浮动的 macOS 原生液态玻璃副驾：
> 每当你点击屏幕，指针处泛起 84px 液态涟漪，本地 **Apple Vision** 毫秒级并行读取「点击点 28%×16% 精准特写 + 全屏大背景」，在**零图像上云**的前提下瞬间推演你的真实意图；双击 `⌥ Option` 键盘选条、回车复制并自动把焦点交还原窗口；按 `⌘↩` 一键将复杂任务交办给后台最强推理大脑执行。
>
> 更进一步——当你放下键盘进入**休息期**时，它会自动汇总你的轨迹，用旗舰深度推理模型为你沉淀复盘报告、写入 Obsidian 与 macOS 原生 iCloud 日历。

---

## ✨ 核心亮点

### 1. 🧊 macOS 原生液态玻璃 HUD + 点击即感知
- **点击触发，绝不乱弹**：彻底抛弃烦人的悬停轮询，只在你**主动左键点击**时触发，指针落点绽放 `84px` 无裁剪双环液态涟漪。
- **99% 点击穿透，零抢焦点**：平时完全不打断输入与点击；仅当你**双击 `⌥ Option`** 时瞬间接管键盘选条。
- **极速肌肉记忆闭环**：`↑↓` 或 `1-3` 选条 → `↩ Enter` 复制到剪贴板、收起卡片并自动切回原应用（直接 `⌘V` 粘贴）→ `⌘↩` / `A` 一键 **「⚡ 让 AI 干」**。

### 2. 🧠 场景优先的意图推演（告别“屏幕复读机”）
同一个「时间 / 数字 / 术语」，在不同背景下你的真实诉求完全不同。Shadow Copilot 结合 **点击焦点 + 全屏背景 + 近 3 步行为轨迹 + 个人画像**，先判场景再推演意图：

| 你正在做什么 | 你点中了什么 | 传统 AI（复读机） | ✦ Shadow Copilot（真正懂你） |
| :--- | :--- | :--- | :--- |
| **终端 / Trace / 监控** | 某个耗时 `1612ms` | “你点击了 1612ms” | 直接指出最可能的串行瓶颈 + 给出提速方案 & 排查命令 + `⚡ 让 AI 找提速点` |
| **论文 / 技术文档 / GitHub** | 某个陌生术语/概念 | “屏幕上出现了 HLC” | 一句大白话讲透本质定义与“为什么这样设计” + 可复制笔记 + 深度追问 |
| **IDE / Code Review** | 某段锁/异步逻辑 | “这是一个 async 函数” | 直接点破并发竞态/缓存击穿坑点 + 给出 singleflight 重构思路 |
| **微信 / 飞书私聊** | 家人约周六 9:30 晨跑 | “收到，我稍后处理” ❌ | 自动忽略左侧会话列表防串台 + 用真实有温度的生活口语拟 2 条回复 + 一键写 Mac 日历 |

### 3. 🔌 真正开放的双轨多模型引擎（零第三方 pip 依赖）
纯 Python 标准库实现，**不绑定任何单一平台**，支持为「实时悬浮窗（Fast）」与「深度代办 / 夜间复盘（Deep）」分别配置不同厂商与模型，并自带 **429 / 超时自动降级链**：

| 厂商 / 运行时 | 推荐 Fast 模型（~1.5s 悬浮窗） | 推荐 Deep 模型（⚡ 让 AI 干 / 复盘） | 特点 |
| :--- | :--- | :--- | :--- |
| **DeepSeek** | `deepseek-chat` | `deepseek-reasoner` (R1) | 极高性价比，中文语境极佳 |
| **OpenAI** | `gpt-4.1-mini` | `o3` / `gpt-4.1` | 生态通用，自动适配推理模型参数 |
| **Anthropic Claude** | `claude-haiku-4-5` | `claude-opus-4-6` (支持 Extended Thinking) | 代码与架构洞察力顶尖 |
| **Google Gemini** | `gemini-2.5-flash` | `gemini-2.5-pro` | 响应极快，长上下文友好 |
| **Ollama / LM Studio** | `qwen2.5:7b` | `deepseek-r1:14b` | **100% 本地离线免费**，零网络外发 |
| **Antigravity 原生** | `gemini-3.5-flash-lite` (自动归档不占侧边栏) | `claude-opus-5-5-high` → `neon` 自动降级 | 点击「⚡ 让 AI 干」直接拉起完整工具链 Agent |

> 同时也兼容 **OpenRouter、阿里云百炼 DashScope、SiliconFlow、vLLM** 等任意 OpenAI 兼容接口。

### 4. 🛡️ 隐私优先：零图像上云 + P0 源头丢弃
- **100% 本地离线 Apple Vision OCR**：使用原生 Swift + ScreenCaptureKit + Vision Framework 在本机完成多屏并行文字提取，**永远不上传一张屏幕图片到云端**。
- **P0 源头丢弃保护盾**：遇到 `1Password`、`Keychain Access`、macOS 系统密码弹窗 (`SecurityAgent`)、无痕浏览窗口、网银与短信验证码页面，**采集前/入库前直接丢弃**，悬浮窗亮起隐私盾。
- **自动密钥脱敏**：API Key、JWT、Bearer Token、银行卡号、证件号在写入 SQLite 或送入 LLM 前全部正则脱敏。
- **紧急制动 + 全动作可逆审计**：`shadow-copilot pause 60` 立即暂停一切感知；写入 Obsidian / Mac 日历均生成 `audit_id`，随时 `shadow-copilot undo <audit_id>` 撤回。

---

## 🏗️ 系统架构

```mermaid
flowchart LR
    Click["🖱️ 左键点击屏幕<br/>84px 液态涟漪"] --> HUD["ShadowHUD.app<br/>(SwiftUI Liquid Glass)"]
    HUD -->|写入点击坐标 + 28%×16% 裁剪框| Daemon["shadow-copilot daemon"]
    Daemon --> Screen["ShadowScreen<br/>(ScreenCaptureKit + Apple Vision 离线 OCR)"]
    Screen --> P0{"🛡️ P0 隐私防火墙<br/>+ 密钥脱敏"}
    P0 -->|敏感内容直接丢弃| Shield["🔒 隐私保护盾"]
    P0 -->|脱敏焦点 + 全屏上下文| FastLLM["⚡ Fast LLM 层<br/>DeepSeek / OpenAI / Claude / Gemini / Ollama"]
    FastLLM -->|1.5s 结构化 JSON 卡片| HUD
    HUD -->|⌘↩ 让 AI 干| DeepLLM["🧠 Deep Reasoning 层<br/>R1 / o3 / Opus / Pro / Antigravity Agent"]
    Daemon -->|离开电脑进入休息期| DeepLLM
    DeepLLM --> Outputs["📓 Obsidian / 本地 Markdown 报告<br/>📅 macOS 原生 iCloud 日历"]
```

---

## 🚀 30 秒多模型极速上手

### 环境要求
- **macOS 14.0 (Sonoma) 或更高版本**（支持 ScreenCaptureKit 与 Apple Vision）
- **Python 3.10+**（零第三方 pip 依赖）
- **Xcode Command Line Tools**（含 `swiftc`，如未安装运行 `xcode-select --install`）

### 第一步：克隆与一键安装

```bash
git clone https://github.com/LiJie298/shadow-copilot.git
cd shadow-copilot
./install.sh
```

### 第二步：选择你的 AI 大脑（任选其一）

#### 方案 A：DeepSeek（推荐，性价比最高）
```bash
export DEEPSEEK_API_KEY="sk-your-deepseek-key"
./scripts/shadow-copilot init --provider deepseek
```

#### 方案 B：OpenAI
```bash
export OPENAI_API_KEY="sk-your-openai-key"
./scripts/shadow-copilot init --provider openai
```

#### 方案 C：Anthropic Claude
```bash
export ANTHROPIC_API_KEY="sk-ant-your-key"
./scripts/shadow-copilot init --provider anthropic
```

#### 方案 D：Google Gemini
```bash
export GEMINI_API_KEY="AIza-your-key"
./scripts/shadow-copilot init --provider gemini
```

#### 方案 E：Ollama（100% 本地离线免费）
```bash
ollama pull qwen2.5:7b
ollama pull deepseek-r1:14b
./scripts/shadow-copilot init --provider ollama
```

#### 方案 F：Antigravity 原生模式
```bash
./scripts/shadow-copilot init --provider antigravity
```

> 💡 也可以把 API Key 写入 `~/.shadow_copilot/.env`（参考 `.env.example`），程序启动时会自动加载，无需每次手动 `export`。
> 如需联动 Obsidian，初始化时加上 `--obsidian-vault "/path/to/your/vault"` 即可（所有写入严格限定在 `<vault>/Shadow/` 目录内）。

### 第三步：授权录屏权限 & 一键启动

```bash
# 1. 授予本机屏幕录制权限（仅本地 Apple Vision 离线识别，绝不上传截图）
./scripts/shadow-copilot screen-auth

# 2. （可选）授予 macOS 原生 iCloud 日历写入权限
./scripts/shadow-copilot calendar-auth

# 3. 启动完整套件（后台采集 + 实时 AI 副驾 + Liquid Glass 悬浮窗）
./scripts/shadow-copilot start
```

启动后，屏幕右上角菜单栏会出现 **`✦`** 图标，点击屏幕任意位置即可看到 84px 液态涟漪与实时 AI 副驾卡片！

---

## ⌨️ 快捷键与手势速查

| 操作 | 效果 |
| :--- | :--- |
| **鼠标左键点击任意位置** | 绽放 84px 点击涟漪，180ms 后精准捕获点击区域 + 全屏背景并弹出 AI 意图卡片 |
| **双击 `⌥ Option`** | 锁定悬浮卡片，进入键盘选条模式（再双击可退出） |
| **`↑` / `↓` / `Tab` / `1-3` / `j` `k`** | 在 1~3 条高价值建议之间切换高亮 |
| **`↩ Enter`** | 一键复制选中内容 → 收起卡片 → 自动恢复原应用焦点（直接 `⌘V` 粘贴） |
| **`⌘↩` 或 `A`** | **⚡ 让 AI 干**：把当前屏幕上下文 + 你的意图交办给后台 Deep 强推理大脑深度完成 |
| **`Esc`** | 退出选条模式并收起卡片 |
| **菜单栏 `✦`** | 手动立即分析、隐藏悬浮球、静音 30 分钟、打开输出目录 / 今日 Obsidian 笔记 |

---

## 🛠️ 常用命令参考

```bash
shadow-copilot doctor                  # 一键体检（Swift、权限、模型连通性、运行状态）
shadow-copilot status                  # 查看采集统计、暂停状态与各组件存活状态
shadow-copilot start                   # 一键启动采集守护进程 + AI 副驾 + 悬浮窗
shadow-copilot stop                    # 优雅停止全部后台组件
shadow-copilot hud demo                # 推送一张演示卡片，马上试玩双击 ⌥ + 回车复制
shadow-copilot reflect --hours 4       # 用 Deep 强推理模型立即生成一份近 4 小时深度复盘
shadow-copilot pause 60                # 紧急隐私制动：暂停一切感知 60 分钟
shadow-copilot resume                  # 解除暂停
shadow-copilot audit                   # 查看最近 L3 自动化操作审计记录
shadow-copilot undo <audit_id>         # 一键撤回指定操作（如删除误建的日历日程）
```

---

## 🧩 个人画像定制（让 AI 越来越懂你）

在 `~/.shadow_copilot/persona/`（或 Obsidian `<vault>/Shadow/Persona_Memory/`）中创建两个可选 Markdown 文件：
- `preferences.md`：你的沟通风格、学习目标、偏好与雷区（例如“不要对我说教，回答给第一性原理和可运行代码”）。
- `active_projects.md`：你当前正在推进的项目与技术栈关键词。

Shadow Copilot 会在启动时动态内化这两份文档，绝不复述，让每一次点击推演都更贴合你的真实语境。

---

## 📄 开源协议

基于 [MIT License](LICENSE) 开源。欢迎 Star、Fork、提 Issue 与 PR！
