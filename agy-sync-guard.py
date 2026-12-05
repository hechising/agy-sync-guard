#!/usr/bin/env python3
"""Transparent PTY wrapper that injects Mode 2026 Synchronized Output
(\x1b[?2026h ... \x1b[?2026l) around ?25l ... ?25h TUI redraw frames.

Eliminates Antigravity CLI (agy) 100ms redraw flicker inside tmux 3.3+
for both macOS cmux (Ghostty) and iOS/macOS Termius.
Set NO_AGY_SYNC_GUARD=1 to bypass.
"""

from __future__ import annotations

import errno
import fcntl
import os
import pty
import select
import signal
import sys
import termios
import time
import tty
from typing import List, Optional

HIDE_CUR = b"\x1b[?25l"
SHOW_CUR = b"\x1b[?25h"
BSU = b"\x1b[?2026h"
ESU = b"\x1b[?2026l"

TOKENS = (HIDE_CUR, SHOW_CUR, BSU, ESU)
MAX_TOK_LEN = max(len(t) for t in TOKENS)
SYNC_TIMEOUT = 0.080  # 80ms safety cap so screen never stalls
TAIL_TIMEOUT = 0.005  # 5ms max hold for partial ESC prefix


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    total = 0
    n = len(data)
    while total < n:
        try:
            w = os.write(fd, view[total:])
            if w <= 0:
                break
            total += w
        except InterruptedError:
            continue
        except BlockingIOError:
            select.select([], [fd], [], 0.05)


class SyncFrameInjector:
    """Lossless byte-stream filter injecting Mode 2026 around ?25l...?25h."""

    def __init__(self, sync_timeout: float = SYNC_TIMEOUT) -> None:
        self.sync_timeout = sync_timeout
        self.tail = b""
        self.tail_ts = 0.0
        self.in_injected_sync = False
        self.in_native_sync = False
        self.sync_ts = 0.0

    @staticmethod
    def _split_trailing_prefix(buf: bytes) -> tuple[bytes, bytes]:
        max_check = min(len(buf), MAX_TOK_LEN - 1)
        for k in range(max_check, 0, -1):
            suffix = buf[-k:]
            for tok in TOKENS:
                if tok.startswith(suffix):
                    return buf[:-k], suffix
        return buf, b""

    def feed(self, data: bytes, now: float) -> bytes:
        if not data:
            return b""
        buf = self.tail + data
        self.tail = b""

        body, new_tail = self._split_trailing_prefix(buf)
        if new_tail:
            self.tail = new_tail
            self.tail_ts = now
        if not body:
            return b""

        out: List[bytes] = []
        i = 0
        n = len(body)
        while i < n:
            esc = body.find(b"\x1b[?", i)
            if esc == -1:
                out.append(body[i:])
                break
            if esc > i:
                out.append(body[i:esc])

            if body.startswith(BSU, esc):
                if self.in_injected_sync:
                    out.append(ESU)
                    self.in_injected_sync = False
                self.in_native_sync = True
                out.append(BSU)
                i = esc + len(BSU)
            elif body.startswith(ESU, esc):
                self.in_native_sync = False
                out.append(ESU)
                i = esc + len(ESU)
            elif body.startswith(HIDE_CUR, esc):
                if not self.in_native_sync and not self.in_injected_sync:
                    out.append(BSU)
                    self.in_injected_sync = True
                    self.sync_ts = now
                out.append(HIDE_CUR)
                i = esc + len(HIDE_CUR)
            elif body.startswith(SHOW_CUR, esc):
                out.append(SHOW_CUR)
                if self.in_injected_sync:
                    out.append(ESU)
                    self.in_injected_sync = False
                i = esc + len(SHOW_CUR)
            else:
                out.append(body[esc : esc + 3])
                i = esc + 3

        return b"".join(out)

    def next_timeout(self, now: float) -> Optional[float]:
        ts: List[float] = []
        if self.tail:
            ts.append(max(0.0, (self.tail_ts + TAIL_TIMEOUT) - now))
        if self.in_injected_sync:
            ts.append(max(0.0, (self.sync_ts + self.sync_timeout) - now))
        return min(ts) if ts else None

    def tick(self, now: float) -> bytes:
        out: List[bytes] = []
        if self.tail and (now - self.tail_ts) >= TAIL_TIMEOUT:
            out.append(self.tail)
            self.tail = b""
        if self.in_injected_sync and (now - self.sync_ts) >= self.sync_timeout:
            out.append(ESU)
            self.in_injected_sync = False
        return b"".join(out)


def _copy_winsize(src_fd: int, dst_fd: int) -> None:
    try:
        ws = fcntl.ioctl(src_fd, termios.TIOCGWINSZ, b"\x00" * 8)
        fcntl.ioctl(dst_fd, termios.TIOCSWINSZ, ws)
    except OSError:
        pass


def run_proxy(cmd: List[str]) -> int:
    stdin_fd = sys.stdin.fileno()
    stdout_fd = sys.stdout.fileno()

    if (
        os.environ.get("NO_AGY_SYNC_GUARD")
        or os.environ.get("AGY_SYNC_GUARD_ACTIVE")
        or not os.isatty(stdin_fd)
        or not os.isatty(stdout_fd)
    ):
        os.execvp(cmd[0], cmd)

    old_termios = termios.tcgetattr(stdin_fd)
    pid, master_fd = pty.fork()
    if pid == 0:
        os.environ["AGY_SYNC_GUARD_ACTIVE"] = "1"
        os.execvp(cmd[0], cmd)

    _copy_winsize(stdin_fd, master_fd)

    winch_pending = False
    stop_signal: Optional[int] = None

    def on_winch(_signum: int, _frame: object) -> None:
        nonlocal winch_pending
        winch_pending = True

    def on_term(signum: int, _frame: object) -> None:
        nonlocal stop_signal
        stop_signal = signum
        try:
            os.kill(pid, signum)
        except OSError:
            pass

    old_winch = signal.signal(signal.SIGWINCH, on_winch)
    old_hup = signal.signal(signal.SIGHUP, on_term)
    old_term = signal.signal(signal.SIGTERM, on_term)

    inj = SyncFrameInjector()
    exit_code = 0

    try:
        tty.setraw(stdin_fd)
        while True:
            if winch_pending:
                winch_pending = False
                _copy_winsize(stdin_fd, master_fd)

            now = time.monotonic()
            timeout = inj.next_timeout(now)
            if timeout is None:
                timeout = 0.25

            try:
                rlist, _, _ = select.select([stdin_fd, master_fd], [], [], timeout)
            except InterruptedError:
                continue

            now = time.monotonic()

            if master_fd in rlist:
                try:
                    raw = os.read(master_fd, 65536)
                except OSError as exc:
                    if exc.errno == errno.EIO:
                        break
                    raise
                if not raw:
                    break
                filtered = inj.feed(raw, now)
                if filtered:
                    _write_all(stdout_fd, filtered)

            if stdin_fd in rlist:
                try:
                    in_bytes = os.read(stdin_fd, 4096)
                except OSError:
                    break
                if not in_bytes:
                    break
                _write_all(master_fd, in_bytes)

            flushed = inj.tick(time.monotonic())
            if flushed:
                _write_all(stdout_fd, flushed)

            if stop_signal is not None:
                break

            wpid, status = os.waitpid(pid, os.WNOHANG)
            if wpid == pid:
                exit_code = os.waitstatus_to_exitcode(status)
                pid = 0
                while select.select([master_fd], [], [], 0.02)[0]:
                    try:
                        tail = os.read(master_fd, 65536)
                    except OSError:
                        break
                    if not tail:
                        break
                    filtered = inj.feed(tail, time.monotonic())
                    if filtered:
                        _write_all(stdout_fd, filtered)
                rem = inj.tick(time.monotonic() + 1.0)
                if rem:
                    _write_all(stdout_fd, rem)
                break
    finally:
        if inj.in_injected_sync:
            try:
                _write_all(stdout_fd, ESU)
            except OSError:
                pass
        try:
            termios.tcsetattr(stdin_fd, termios.TCSANOW, old_termios)
        except OSError:
            pass
        signal.signal(signal.SIGWINCH, old_winch)
        signal.signal(signal.SIGHUP, old_hup)
        signal.signal(signal.SIGTERM, old_term)
        try:
            os.close(master_fd)
        except OSError:
            pass
        if pid:
            try:
                os.kill(pid, signal.SIGHUP)
            except OSError:
                pass
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                try:
                    wpid, status = os.waitpid(pid, os.WNOHANG)
                except ChildProcessError:
                    pid = 0
                    break
                if wpid == pid:
                    exit_code = os.waitstatus_to_exitcode(status)
                    pid = 0
                    break
                time.sleep(0.02)
            if pid:
                try:
                    os.kill(pid, signal.SIGKILL)
                    _, status = os.waitpid(pid, 0)
                    exit_code = os.waitstatus_to_exitcode(status)
                except OSError:
                    pass

    return exit_code


def main() -> None:
    argv = sys.argv[1:]
    if argv and argv[0] == "--":
        argv = argv[1:]
    if not argv:
        sys.stderr.write("Usage: agy-sync-guard.py -- <command> [args...]\n")
        sys.exit(2)
    sys.exit(run_proxy(argv))


if __name__ == "__main__":
    main()
