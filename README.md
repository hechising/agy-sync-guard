# agy-sync-guard

**Fix Antigravity CLI (`agy`) screen flickering / tearing inside `tmux`, `cmux` (Ghostty), `Termius`, and SSH sessions.**  
**修复 Antigravity CLI (`agy`) 在 `tmux`、`cmux` (Ghostty)、`Termius` 及 SSH 终端中流式输出时高频屏闪 / 闪屏 / 文字抖动的零依赖工具。**

English | [简体中文](README_CN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.8+](https://img.shields.io/badge/Python-3.8%2B-green.svg)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/Dependencies-Zero-brightgreen.svg)](#installation--usage)

---

## What It Does / 用途简介

- **English**: A zero-dependency, single-file transparent PTY wrapper that injects **Mode 2026 Synchronized Output** (`\x1b[?2026h` ... `\x1b[?2026l`) around Antigravity CLI (`agy`) TUI redraw frames (`\x1b[?25l` ... `\x1b[?25h`). It eliminates the 10Hz / 100ms text flickering and screen tearing in `tmux`, `cmux` (libghostty), `Ghostty`, `Termius`, `WezTerm`, `Kitty`, and SSH sessions without modifying the `agy` binary.
- **中文**：一个零依赖、单文件、不侵入修改 `agy` 二进制的透明 PTY 包装器。它自动在 Antigravity CLI（`agy`）每帧重绘（`\x1b[?25l` ... `\x1b[?25h`）外层补全 **Mode 2026 同步输出控制序列**（`\x1b[?2026h` ... `\x1b[?2026l`），彻底消除在 `tmux`、`cmux`（Ghostty）、手机/桌面 `Termius` 及 SSH 环境下流式输出时的 100ms 高频屏闪与文字撕裂。

---

## Why Does Antigravity CLI (`agy 1.5.20–1.5.25`) Flicker in `tmux`?

Packet-level PTY capture on **Antigravity CLI `1.5.20–1.5.25`–`1.5.25`** revealed the root cause:

1. During streaming output, `agy` redraws the TUI every **100ms (10Hz)** using:
   - `\x1b[?25l` (hide cursor)
   - cursor jump to top + dozens of `\x1b[K` (erase entire line to black) + rewrite full text (~3KB per frame)
   - `\x1b[?25h` (show cursor)
2. Although `agy` (verified up to `1.5.25`) internally contains Mode 2026 code, it probes terminal support on startup via **DECRQM (`\x1b[?2026$p`)**. Inside `tmux` (especially detached startup `tmux new -d` before `attach`, or terminals/multiplexers that don't reply to DECRQM in time), the probe fails and `agy` silently disables Mode 2026 — emitting **`0` synchronized update frames**.
3. Over `PTY` / `SSH` / `tmux`, each 3KB redraw gets split into multiple chunks (3–8ms apart). High-refresh-rate terminals like **Ghostty / cmux (120fps Metal)** or **Termius** render the intermediate "erased-to-black" state before the text is redrawn, causing severe flickering (especially visible on bold/highlighted text).
4. By contrast, tools like Claude Code reliably emit `\x1b[?2026h ... \x1b[?2026l` inside `tmux`, allowing `tmux 3.3+` (`sync` feature) to buffer the entire frame in memory and send only the diff.

---

## Features

- **Zero dependencies**: Pure Python 3 standard library (`pty`, `select`, `termios`, `fcntl`, `signal`).
- **Non-invasive**: Never patches or modifies the `agy` binary. Survives `agy` upgrades.
- **Future-proof passthrough**: If a future `agy` release natively emits `\x1b[?2026h`, `agy-sync-guard` detects it and passes it through cleanly without double-wrapping.
- **Anti-stall safety**: Built-in **80ms timeout cap** automatically emits `\x1b[?2026l` if a frame ever hangs, preventing frozen screens.
- **Split-chunk safe**: Handles escape sequences split across arbitrary `read()` boundaries (even 7-byte chunks).
- **Instant bypass**: Set `NO_AGY_SYNC_GUARD=1` to bypass at any time; `AGY_SYNC_GUARD_ACTIVE=1` prevents nested double-wrapping.

---

## Installation & Usage

### 1. Download & make executable

```bash
mkdir -p ~/.local/bin
curl -fsSL https://raw.githubusercontent.com/hechising/agy-sync-guard/main/agy-sync-guard.py -o ~/.local/bin/agy-sync-guard.py
chmod +x ~/.local/bin/agy-sync-guard.py
```

Or clone this repo:

```bash
git clone https://github.com/hechising/agy-sync-guard.git
chmod +x agy-sync-guard/agy-sync-guard.py
```

### 2. Run `agy` through `agy-sync-guard`

```bash
~/.local/bin/agy-sync-guard.py -- agy
```

Pass any `agy` arguments as usual:

```bash
~/.local/bin/agy-sync-guard.py -- agy --resume
```

### 3. Add a shell alias (recommended)

Add to `~/.zshrc` or `~/.bashrc`:

```bash
alias agy-safe='~/.local/bin/agy-sync-guard.py -- agy'
# Or wrap agy directly:
# agy() { ~/.local/bin/agy-sync-guard.py -- command agy "$@"; }
```

---

## Recommended Companion Settings (For 0-Flicker Experience)

For the best result inside `tmux` + `cmux` / `Ghostty` / `Termius`:

### 1. Enable Alternate Screen in Antigravity CLI

In `~/.gemini/antigravity-cli/settings.json` (or via `/config` inside `agy`):

```json
{
  "altScreenMode": "always",
  "runningLightSpeed": "off"
}
```

### 2. Enable `sync` (Mode 2026) in `~/.tmux.conf` (tmux 3.3+)

```tmux
set -as terminal-features ',xterm-256color:RGB:sync'
set -as terminal-features ',xterm-ghostty:RGB:sync'
set -as terminal-features ',tmux-256color:RGB:sync'
```

Reload tmux config:

```bash
tmux source-file ~/.tmux.conf
```

> **Note**: Existing tmux clients may need to detach and re-attach (`tmux detach` -> `tmux attach`) for `terminal-features` to negotiate.

---

## Environment Variables

| Variable | Effect |
| :--- | :--- |
| `NO_AGY_SYNC_GUARD=1` | Bypass the proxy and `exec` the target command directly. |
| `AGY_SYNC_GUARD_ACTIVE=1` | Set automatically inside the child process to prevent double-wrapping. |

---

## Compatibility

- **OS**: macOS, Linux (any POSIX system with Python 3.8+ and `pty`)
- **Verified with**: Antigravity CLI `1.5.20–1.5.25`, `tmux 3.8`, `cmux 0.65.2` (libghostty), `Ghostty`, `Termius` (iOS & macOS), `SSH`
- **Also works for**: Any other TUI CLI tool that brackets redraws with `\x1b[?25l ... \x1b[?25h` but forgets to emit Mode 2026 `\x1b[?2026h ... \x1b[?2026l`.

---

## License

[MIT](LICENSE)
