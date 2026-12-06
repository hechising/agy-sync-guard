# agy-sync-guard

**修复 Antigravity CLI (`agy`) 在 `tmux`、`cmux` (Ghostty)、`Termius` 及 SSH 终端中流式输出时高频屏闪 / 闪屏 / 文字抖动的零依赖工具。**  
**Fix Antigravity CLI (`agy`) screen flickering / tearing inside `tmux`, `cmux` (Ghostty), `Termius`, and SSH sessions.**

[English](README.md) | 简体中文

---

## 这是什么？（用途说明）

`agy-sync-guard` 是一个**纯 Python 标准库、零依赖、单文件、不修改 `agy` 二进制**的透明 PTY 包装器。

它只在终端字节流层做一件事：检测到 `agy` 发出成对的隐藏/显示光标重绘帧（`\x1b[?25l` ... `\x1b[?25h`）时，自动在外面套上 **Mode 2026 同步输出控制序列（`\x1b[?2026h` ... `\x1b[?2026l`）**。

`tmux 3.3+` 收到 Mode 2026 后，会把整帧的擦除与重写全缓存在内存里做增量 diff，只向客户端发送真正变化的字符——从而让 **Antigravity CLI 在 `cmux`（libghostty）、`Ghostty`、手机/桌面 `Termius`、`WezTerm`、`Kitty` 和 SSH 会话里像 Claude Code 一样丝滑、彻底不再屏闪**。

---

## 为什么 Antigravity CLI (`agy 1.5.20–1.5.25`) 会频闪？

通过对 **Antigravity CLI `1.5.20`～`1.5.25`** 在 `tmux` 中的原始字节流抓包，定位到明确根因：

1. 流式输出时，`agy` 每 **100ms（10Hz）** 重绘一次 TUI，每一帧都严格执行：
   - `\x1b[?25l`（隐藏光标）
   - 光标跳回顶部，连续数十次 `\x1b[K`（把整行先擦黑）+ 重写整行文字（单帧 ~3KB）
   - `\x1b[?25h`（显示光标）
2. 虽然 `agy`（已实测至 `1.5.25` 仍可复现） 内部写有 Mode 2026 支持，但它启动时会通过 **DECRQM（`\x1b[?2026$p`）** 探测终端能力。在 `tmux` 环境下（特别是 `tmux new -d` 后台先启动再 `attach`，或终端未及时回复查询时），探测会失败，导致 `agy` **静默关闭 Mode 2026**——实测发出的 `\x1b[?2026h` 为 **`0` 次**。
3. 经过 PTY / SSH / tmux 转发时，3KB 的重绘帧会被拆成多个数据包（间隔 3～8ms）。高刷终端（如 `cmux` / `Ghostty` 的 120fps Metal 渲染，或 `Termius`）会在「刚擦黑、字还没写回」的空窗期直接把半成品画上屏幕，于是人眼就看到满屏文字（尤其是加粗/高亮文字）以 10Hz 频率剧烈闪烁。

---

## 核心特性

- **零依赖**：纯 Python 3 标准库（`pty` / `select` / `termios` / `fcntl` / `signal`），无需 `pip install`。
- **零侵入**：完全不改 `agy` 本体文件，`agy` 后续自动升级不受影响。
- **自动向前兼容**：如果未来官方修复了该 Bug 并原生发出 `\x1b[?2026h`，脚本会自动识别并无损透传，不会重复包裹。
- **防卡屏兜底**：内置 **80ms 超时自动释放**（自动补发 `\x1b[?2026l`），绝不会导致终端卡死或黑屏。
- **抗拆包**：即使转义序列被极端切分跨包传输，也能 100% 无损重组匹配。
- **随时一键绕过**：设置环境变量 `NO_AGY_SYNC_GUARD=1` 即可直通原程序；内置 `AGY_SYNC_GUARD_ACTIVE=1` 防止多层嵌套重复包裹。

---

## 安装与使用

### 1. 下载脚本并赋予执行权限

```bash
mkdir -p ~/.local/bin
curl -fsSL https://raw.githubusercontent.com/hechising/agy-sync-guard/main/agy-sync-guard.py -o ~/.local/bin/agy-sync-guard.py
chmod +x ~/.local/bin/agy-sync-guard.py
```

或者直接克隆仓库：

```bash
git clone https://github.com/hechising/agy-sync-guard.git
chmod +x agy-sync-guard/agy-sync-guard.py
```

### 2. 用法

```bash
~/.local/bin/agy-sync-guard.py -- agy
```

支持原样透传任何参数：

```bash
~/.local/bin/agy-sync-guard.py -- agy --resume
```

### 3. 配置 Shell 别名（推荐）

在 `~/.zshrc` 或 `~/.bashrc` 中加入：

```bash
# 方式 A：单独起一个别名
alias agy-safe='~/.local/bin/agy-sync-guard.py -- agy'

# 方式 B：直接接管 agy 命令（无感生效）
# agy() { ~/.local/bin/agy-sync-guard.py -- command agy "$@"; }
```

---

## 配套推荐配置（彻底实现 0 频闪）

### 1. 开启 Antigravity CLI 备用屏幕模式

在 `~/.gemini/antigravity-cli/settings.json` 中加入（或在 `agy` 内输入 `/config` 设置）：

```json
{
  "altScreenMode": "always",
  "runningLightSpeed": "off"
}
```

（将输入框固定在底部、对话在上方滚动，避免行内模式重绘跳动。）

### 2. 在 `~/.tmux.conf` 中开启 `sync`（需 tmux 3.3+）

```tmux
set -as terminal-features ',xterm-256color:RGB:sync'
set -as terminal-features ',xterm-ghostty:RGB:sync'
set -as terminal-features ',tmux-256color:RGB:sync'
```

重载配置：

```bash
tmux source-file ~/.tmux.conf
```

> **提示**：已经打开的旧 tmux 客户端可能需要退出重新 attach 一次，新的 `terminal-features` 协商才会生效。

---

## 开源协议

[MIT License](LICENSE)
