# Architecture

Shadow Copilot is built around three core design principles:

1. **Zero Pixels Leave Your Mac**: Native Swift uses macOS `ScreenCaptureKit` + Apple `Vision` (`VNRecognizeTextRequest` in `.accurate` mode) to extract text locally across multiple displays. Only P0-filtered, secret-scrubbed text reaches any LLM.
2. **Click-Only Signal Over Hover Noise**: Instead of spamming LLMs on cursor hover, `ShadowHUD.app` listens for intentional left clicks, triggers an unclipped `84px` liquid ripple at the cursor, waits `180ms` for the clicked UI to settle, and captures both a tight `28%×16%` pinpoint crop around the click and the full multi-display background.
3. **Dual-Tier Pluggable Brains (Fast + Deep)**: Fast models (~1.5s latency) drive the click-triggered HUD cards, while flagship reasoning models (`deepseek-reasoner`, `o3`, `claude-opus-4-6`, `gemini-2.5-pro`, local `deepseek-r1`, or Antigravity Agents) handle explicit **`⚡ Let AI Do It`** delegations and autonomous rest-period reflections.

---

## Component Breakdown

### 1. Native macOS Layer (`native/`)
- **`ShadowHUD.swift` (`ShadowHUD.app`)**:
  - `LSUIElement` borderless `NSPanel` using dark `NSVisualEffectView` (`.hudWindow`, forced `.darkAqua`, continuous rounded `maskImage` with zero rectangular halo).
  - 99% click-through (`ignoresMouseEvents = true`); switches to interactive focus ONLY on hardware-accurate double-tap `⌥ Option` (`CGEventSource.flagsState(.combinedSessionState)`).
  - Restores focus directly back to `previousFrontApp` upon `↩ Enter` copy so the user can immediately `⌘V`.
  - Reads `~/.shadow_copilot/runtime.json` dynamically—zero hardcoded paths.
- **`ShadowScreen.swift` (`shadow-screen`)**:
  - Captures all active displays in parallel via Swift `TaskGroup`, computes combined 64-bit dHash, runs dual-path Vision OCR (`focus_ocr_text` + `ocr_text`), and optionally writes compressed `1440px` keyframes for background archiving.
- **`ShadowCalendar.swift` (`ShadowCalendar.app`)**:
  - Packaged as an ad-hoc signed `LSUIElement` bundle (`io.shadowcopilot.Calendar`) with `NSCalendarsFullAccessUsageDescription` so macOS EventKit TCC attributes permissions cleanly and syncs via iCloud.

### 2. Multi-Provider LLM Engine (`shadow_copilot/providers/`)
- Pure Python 3.10+ standard library (`urllib.request`, `json`) — zero third-party pip dependencies.
- **`OpenAICompatProvider`**: Universal `/chat/completions` client covering DeepSeek, OpenAI, Ollama, LM Studio, OpenRouter, DashScope, SiliconFlow, and vLLM. Automatically adapts reasoning-model quirks (`deepseek-reasoner`, `o1`/`o3`/`o4`/`gpt-5`).
- **`AnthropicProvider`**: Native `/v1/messages` client with optional Extended Thinking budget.
- **`GeminiProvider`**: Native `v1beta/models/<model>:generateContent` client using `x-goog-api-key` header auth.
- **`AntigravityProvider`**: Optional local Connect HTTP+JSON bridge that marks internal HUD conversations `archived: true` immediately so they never clutter the sidebar, while launching visible full-tool Agent tasks on `⚡ Let AI Do It`.
- **`FallbackProvider`**: Automatically fails over across configured fallback models on HTTP 429, rate limits, or timeouts.

### 3. Privacy & Audit Layer (`shadow_copilot/privacy.py`, `storage.py`)
- **Pre-Capture P0 Block**: Password managers (`1Password`, `Keychain Access`, `Bitwarden`, `Passwords`), macOS system auth dialogs (`SecurityAgent`), and locked screens are dropped before pixels are ever captured.
- **Post-OCR P0 Block**: If OCR detects Incognito/Private Browsing, OTP codes, or online banking keywords, the event is dropped and any temporary keyframe is deleted immediately.
- **Secret Scrubbing**: Regex redaction strips API keys (`sk-*`, `AIza*`, `ghp_*`, `AKIA*`), Bearer/JWT tokens, embedded URL passwords, bank card numbers, and national IDs before SQLite or LLM prompts.
- **Reversible Audit Log**: All side-effecting L3 actions (`calendar-add`, `add-todo`, reports) append a JSONL audit entry with `audit_id`, reversible via `shadow-copilot undo <audit_id>`.
