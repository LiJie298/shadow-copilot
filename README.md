<div align="center">

# ✦ Shadow Copilot

**Click-Triggered Native macOS Liquid Glass AI Copilot & Rest-Period Deep Reflector**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![macOS 14+](https://img.shields.io/badge/macOS-14%2B%20Sonoma%20%2F%20Sequoia-black?logo=apple)](https://www.apple.com/macos/)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/pip%20dependencies-0-brightgreen)](#)
[![Providers](https://img.shields.io/badge/LLM-DeepSeek%20%7C%20OpenAI%20%7C%20Claude%20%7C%20Gemini%20%7C%20Ollama%20%7C%20Antigravity-6366f1)](#-30-second-quickstart)

[简体中文说明](README.zh-CN.md) · [Architecture](ARCHITECTURE.md) · [Contributing](CONTRIBUTING.md)

<br />

<img src="assets/demo.gif" alt="Shadow Copilot Live Liquid Glass Demo" width="800" />

</div>

---

> **Not another copy-paste chat box. Not a noisy screen narrator.**
>
> **Shadow Copilot** is a 99% click-through, native macOS Liquid Glass floating HUD that follows your workflow quietly. Whenever you click on screen, an 84px unclipped liquid ripple blooms at the cursor, local **Apple Vision** reads both the tight `28%×16%` click spotlight and full multi-display context **100% offline (zero images sent to the cloud)**, and your chosen fast LLM deduces *why* you clicked in ~1.5s.
>
> Double-tap `⌥ Option` to select an option, hit `↩ Enter` to copy & snap focus right back to your active window, or hit `⌘↩` (**⚡ Let AI Do It**) to delegate deep work to your flagship reasoning model. When you step away to rest, Shadow Copilot automatically reflects on your session and writes actionable insights to Markdown / Obsidian & native macOS iCloud Calendar.

---

## ✨ Why Shadow Copilot?

### 1. 🧊 Native macOS Liquid Glass HUD (SwiftUI + AppKit)
- **Click-triggered, zero hover spam**: Only activates on intentional left clicks, accompanied by an `84px` unclipped liquid ripple at the click point.
- **99% click-through**: Never steals window focus during normal work; locks focus only when you **double-tap `⌥ Option`**.
- **Sub-second keyboard loop**: `↑↓` / `1-3` to pick → `↩ Enter` copies to clipboard, collapses HUD, and restores focus to your previous app → `⌘↩` / `A` triggers **⚡ Let AI Do It**.

### 2. 🧠 Scene-First Intent Deduction
Clicking a timestamp or term means completely different things depending on context. Shadow Copilot fuses **click pinpoint OCR + full-screen context + recent 3-step behavioral trail + personal persona memory**:

| Active Scene | What You Clicked | Generic AI | ✦ Shadow Copilot |
| :--- | :--- | :--- | :--- |
| **Logs / Traces / Profiler** | `1612ms` latency | "You clicked 1612ms" | Identifies likely serialization bottleneck + concrete speedup & profiling command + `⚡ Find Bottleneck` |
| **Papers / Docs / GitHub** | `Hybrid Logical Clock` | "Text says HLC" | Crisp plain-English definition & "why it exists" + copyable note + deep follow-up question |
| **IDE / Code Review** | Unsynchronized cache fetch | "This is an async function" | Flags thundering-herd race condition + singleflight lock fix |
| **Personal Chat** | "Sat 9:30 AM run?" | "Received, will handle later" ❌ | Ignores left sidebar previews + drafts natural human replies + one-click macOS Calendar event |

### 3. 🔌 Dual-Tier Multi-Provider LLM Engine (Zero pip Dependencies)
Built purely on Python's standard library (`urllib`), completely vendor-neutral, with separate **`fast`** (~1.5s HUD) and **`deep`** (delegated tasks & rest-period reflections) tiers plus automatic **HTTP 429 / timeout fallback chains**:

| Provider | Default Fast Model (HUD) | Default Deep Model (`⚡ Let AI Do It` & Reflect) | Highlights |
| :--- | :--- | :--- | :--- |
| **DeepSeek** | `deepseek-chat` | `deepseek-reasoner` (R1) | Ultra-low cost, strong CJK + coding |
| **OpenAI** | `gpt-4.1-mini` | `o3` (fallback: `gpt-4.1`) | Automatic reasoning-model param handling |
| **Anthropic Claude** | `claude-haiku-4-5` | `claude-opus-4-6` (+Extended Thinking) | Native `/v1/messages` + thinking budget |
| **Google Gemini** | `gemini-2.5-flash` | `gemini-2.5-pro` | Header-auth REST API, fast JSON mode |
| **Ollama / LM Studio** | `qwen2.5:7b` | `deepseek-r1:14b` | **100% offline & free** on Apple Silicon |
| **Antigravity Native** | `gemini-3.5-flash-lite` (auto-archived) | `claude-opus-5-5-high` → `neon` | Launches full visible Agent tasks on `⌘↩` |

> Also works seamlessly with **OpenRouter, DashScope, SiliconFlow, vLLM**, or any OpenAI-compatible gateway.

### 4. 🛡️ Privacy-First by Architecture
- **Zero pixels leave your Mac**: Native Swift `ScreenCaptureKit` + `Vision` runs offline OCR across all displays—**never sends screenshots to cloud APIs**.
- **P0 Drop-at-Source Shield**: Password managers (`1Password`, `Keychain Access`, `Bitwarden`), macOS auth dialogs (`SecurityAgent`), Incognito windows, banking, and OTP screens are dropped *before* storage or LLM calls.
- **Automatic Secret/PII Redaction**: Strips API keys, Bearer tokens, JWTs, credentials in URLs, card numbers, and IDs before hitting SQLite or prompts.
- **Instant Kill Switch & Reversible Audit Log**: Run `shadow-copilot pause 60` anytime; every calendar/file write records an `audit_id` reversible via `shadow-copilot undo <audit_id>`.

---

## 🏗️ Architecture

```mermaid
flowchart LR
    Click["🖱️ Left Click<br/>84px Liquid Ripple"] --> HUD["ShadowHUD.app<br/>(SwiftUI Liquid Glass)"]
    HUD -->|Click coords + 28%×16% crop| Daemon["shadow-copilot daemon"]
    Daemon --> Screen["ShadowScreen<br/>(ScreenCaptureKit + Offline Apple Vision OCR)"]
    Screen --> P0{"🛡️ P0 Privacy Guard<br/>& Secret Scrubbing"}
    P0 -->|Blocked App / OTP| Shield["🔒 Privacy Shield"]
    P0 -->|Scrubbed Focus + Full Context| FastLLM["⚡ Fast Tier LLM<br/>DeepSeek / OpenAI / Claude / Gemini / Ollama"]
    FastLLM -->|~1.5s JSON Card| HUD
    HUD -->|⌘↩ Let AI Do It| DeepLLM["🧠 Deep Tier LLM<br/>R1 / o3 / Opus / Pro / Antigravity Agent"]
    Daemon -->|Idle / Rest Period| DeepLLM
    DeepLLM --> Outputs["📓 Obsidian / Local Markdown Reports<br/>📅 Native macOS iCloud Calendar"]
```

---

## 🚀 30-Second Quickstart

### Requirements
- **macOS 14.0+ (Sonoma / Sequoia)**
- **Python 3.10+** (zero third-party pip packages required)
- **Xcode Command Line Tools** (`xcode-select --install` if `swiftc` is not installed)

### 1. Clone & Install
```bash
git clone https://github.com/LiJie298/shadow-copilot.git
cd shadow-copilot
./install.sh
```

### 2. Pick Your LLM Provider

```bash
# DeepSeek (fast + R1 reasoning)
export DEEPSEEK_API_KEY="sk-..."
./scripts/shadow-copilot init --provider deepseek

# OpenAI (gpt-4.1-mini + o3)
export OPENAI_API_KEY="sk-..."
./scripts/shadow-copilot init --provider openai

# Anthropic Claude (Haiku + Opus with Extended Thinking)
export ANTHROPIC_API_KEY="sk-ant-..."
./scripts/shadow-copilot init --provider anthropic

# Google Gemini (2.5 Flash + 2.5 Pro)
export GEMINI_API_KEY="AIza..."
./scripts/shadow-copilot init --provider gemini

# Ollama (100% Local & Offline, no API key needed)
ollama pull qwen2.5:7b && ollama pull deepseek-r1:14b
./scripts/shadow-copilot init --provider ollama

# Native Antigravity (auto-archived HUD + full Agent delegation)
./scripts/shadow-copilot init --provider antigravity
```

> Tip: Save keys in `~/.shadow_copilot/.env` (see `.env.example`) for automatic loading on startup. Pass `--obsidian-vault "/path/to/vault"` to sync notes cleanly under `<vault>/Shadow/`.

### 3. Grant Local Permissions & Start
```bash
# Grant macOS Screen Recording (for offline local Apple Vision OCR)
./scripts/shadow-copilot screen-auth

# (Optional) Grant macOS Calendar access (syncs via iCloud)
./scripts/shadow-copilot calendar-auth

# Compile native Swift helpers & launch Daemon + AI Worker + ShadowHUD.app
./scripts/shadow-copilot start
```

Look for the **`✦`** icon in your macOS menu bar, then click anywhere on your screen to see Shadow Copilot come alive!

---

## ⌨️ Keyboard & Gesture Cheat Sheet

| Action | Behavior |
| :--- | :--- |
| **Left-click anywhere** | Blooms 84px liquid ripple, captures pinpoint + full-screen OCR, shows intent card |
| **Double-tap `⌥ Option`** | Locks HUD card into keyboard select mode (double-tap again to exit) |
| **`↑` / `↓` / `Tab` / `1-3` / `j` `k`** | Switch between suggested options |
| **`↩ Enter`** | Copy selected item → collapse card → restore focus to previous window |
| **`⌘↩` or `A`** | **⚡ Let AI Do It** — dispatch deep reasoning task to your `deep` tier model |
| **`Esc`** | Exit select mode and dismiss card |
| **Menu Bar `✦`** | Analyze Now, Show/Hide HUD, Mute 30m, Open Outputs / Obsidian Daily Note |

---

## 🛠️ CLI Reference

```bash
shadow-copilot doctor                  # Check Swift toolchain, TCC permissions, and provider config
shadow-copilot status                  # Show storage stats, pause state, and running processes
shadow-copilot start                   # Start collector daemon + AI worker + ShadowHUD.app
shadow-copilot stop                    # Gracefully stop all Shadow Copilot processes
shadow-copilot hud demo                # Show an interactive demo HUD card immediately
shadow-copilot reflect --hours 4       # Run a deep reflection over the last 4 hours of activity
shadow-copilot pause 60                # Kill Switch: pause all sensing for 60 minutes
shadow-copilot resume                  # Resume sensing
shadow-copilot audit                   # View recent L3 action audit entries
shadow-copilot undo <audit_id>         # Revert a reversible action (e.g. remove calendar event)
```

---

## 📄 License

Released under the [MIT License](LICENSE). Contributions, issues, and PRs are warmly welcome!
