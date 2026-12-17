# Contributing to Shadow Copilot

Thank you for your interest in contributing to **Shadow Copilot**!

## Development Setup

```bash
git clone https://github.com/LiJie298/shadow-copilot.git
cd shadow-copilot
./install.sh
```

Shadow Copilot intentionally maintains **zero third-party Python runtime dependencies** (Python 3.10+ stdlib only) and compiles its native macOS Swift helpers directly with `swiftc`.

## Running Tests & Privacy Audit

Before opening a Pull Request, please run the full test suite and automated privacy audit:

```bash
python3 -m unittest discover -s tests -v
```

You should also verify that all three native Swift sources compile cleanly:

```bash
swiftc -O -parse-as-library -framework CoreGraphics -framework ImageIO -framework ScreenCaptureKit -framework UniformTypeIdentifiers -framework Vision native/ShadowScreen.swift -o /tmp/check_screen
swiftc -O -parse-as-library -framework AppKit -framework CoreGraphics -framework Foundation -framework SwiftUI native/ShadowHUD.swift -o /tmp/check_hud
swiftc -O -framework AppKit -framework EventKit -framework Foundation native/ShadowCalendar.swift -o /tmp/check_cal
rm -f /tmp/check_screen /tmp/check_hud /tmp/check_cal
```

## Guidelines
- Keep runtime Python dependencies at zero unless there is a compelling, widely discussed reason.
- Never log raw API keys, tokens, or unredacted screen OCR text.
- Preserve P0 drop-at-source privacy boundaries for every new sensor or integration.
- Follow the MIT License for all contributions.
