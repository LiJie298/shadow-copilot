#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
echo "✦ Installing Shadow Copilot (zero third-party pip dependencies)..."

# 1. Verify macOS, Python 3.10+, and Swift toolchain
if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "Error: Shadow Copilot requires macOS 14+ (ScreenCaptureKit & Apple Vision)."
  exit 1
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 not found. Please install Python 3.10+."
  exit 1
fi

python3 -c 'import sys; assert sys.version_info >= (3, 10), "Python 3.10+ required"'

if ! command -v swiftc >/dev/null 2>&1; then
  echo "Error: swiftc not found. Run: xcode-select --install"
  exit 1
fi

chmod +x "$PROJECT_ROOT/scripts/shadow-copilot"

# 2. Pre-create ~/.shadow_copilot and optionally seed .env
SHADOW_HOME="${SHADOW_COPILOT_HOME:-$HOME/.shadow_copilot}"
mkdir -p "$SHADOW_HOME"
chmod 700 "$SHADOW_HOME"
if [[ ! -f "$SHADOW_HOME/.env" && -f "$PROJECT_ROOT/.env.example" ]]; then
  cp "$PROJECT_ROOT/.env.example" "$SHADOW_HOME/.env"
  chmod 600 "$SHADOW_HOME/.env"
fi

# 3. Symlink convenience CLI into ~/.local/bin if writable
mkdir -p "$HOME/.local/bin"
ln -sf "$PROJECT_ROOT/scripts/shadow-copilot" "$HOME/.local/bin/shadow-copilot"

echo ""
echo "✓ Shadow Copilot installed cleanly!"
echo "  CLI:    $PROJECT_ROOT/scripts/shadow-copilot (linked at ~/.local/bin/shadow-copilot)"
echo "  Config: $SHADOW_HOME/config.json"
echo ""
echo "Next steps:"
echo "  1. Pick a provider:  ./scripts/shadow-copilot init --provider deepseek"
echo "     (choices: deepseek | openai | anthropic | gemini | ollama | antigravity)"
echo "  2. Add API key in:   $SHADOW_HOME/.env"
echo "  3. Grant OCR access: ./scripts/shadow-copilot screen-auth"
echo "  4. Launch everything: ./scripts/shadow-copilot start"
