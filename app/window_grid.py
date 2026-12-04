"""Arrange only windows belonging to one PokéBot multi-instance batch.

Windows only.  Uses built-in ctypes/Win32, no external window-manager packages.
Never reads/writes saves, RNG, emulator memory or bot settings. Does not close windows.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def choose_grid(count: int, width: int, height: int) -> tuple[int, int]:
    """Select a sensible column/row grid for compact 1x emulator windows.

    1x GBA screen is 240x160 plus titlebar and window borders.
    """
    if count < 1:
        return (0, 0)
    layouts = []
    for cols in range(1, count + 1):
        rows = (count + cols - 1) // cols
        cw, ch = width / cols, height / rows
        if cw < 260 or ch < 195:
            continue
        aspect_error = abs(math.log((cw / ch) / 1.32))
        unused = (cols * rows - count) / count
        layouts.append((aspect_error + 0.25 * unused, cols, rows))
    if layouts:
        _, cols, rows = min(layouts)
        return cols, rows
    # Small monitors: best effort. Windows may not physically fit without overlap.
    candidates = []
    for cols in range(1, count + 1):
        rows = (count + cols - 1) // cols
        cw, ch = width / cols, height / rows
        fit = min(cw / 260, ch / 195)
        candidates.append((-fit, cols * rows - count, cols, rows))
    _, _, cols, rows = min(candidates)
    return cols, rows


def _log(message: str) -> None:
    try:
        file = ROOT / 'shared_monitor_data' / 'window_grid.log'
        file.parent.mkdir(exist_ok=True)
        with file.open('a', encoding='utf-8') as handle:
            handle.write(time.strftime('%Y-%m-%d %H:%M:%S') + ' ' + message + '\n')
    except OSError:
        pass


class Win:
    def __init__(self) -> None:
        self.user32 = ctypes.WinDLL('user32', use_last_error=True)
        try:
            self.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except (AttributeError, OSError):
            try:
                self.user32.SetProcessDPIAware()
            except (AttributeError, OSError):
                pass
        self.user32.EnumWindows.argtypes = [ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM), wintypes.LPARAM]
        self.user32.EnumWindows.restype = wintypes.BOOL
        self.user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self.user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        self.user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        self.user32.GetWindowTextLengthW.restype = ctypes.c_int
        self.user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.user32.GetWindowTextW.restype = ctypes.c_int
        self.user32.IsWindowVisible.argtypes = [wintypes.HWND]
        self.user32.IsWindowVisible.restype = wintypes.BOOL
        self.user32.IsWindow.argtypes = [wintypes.HWND]
        self.user32.IsWindow.restype = wintypes.BOOL
        self.user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                             ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        self.user32.SetWindowPos.restype = wintypes.BOOL
        self.user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        self.user32.ShowWindow.restype = wintypes.BOOL
        self.user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        self.user32.SetForegroundWindow.restype = wintypes.BOOL
        self.user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        self.user32.MonitorFromWindow.restype = wintypes.HANDLE

        class RECT(ctypes.Structure):
            _fields_ = [('left', wintypes.LONG), ('top', wintypes.LONG),
                        ('right', wintypes.LONG), ('bottom', wintypes.LONG)]

        class MONITORINFO(ctypes.Structure):
            _fields_ = [('cbSize', wintypes.DWORD), ('rcMonitor', RECT),
                        ('rcWork', RECT), ('dwFlags', wintypes.DWORD)]

        self.RECT, self.MONITORINFO = RECT, MONITORINFO
        self.user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
        self.user32.GetMonitorInfoW.restype = wintypes.BOOL

    def windows(self, wanted: set[int]) -> dict[int, tuple[int, str]]:
        found = {}
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        @callback_type
        def inspect(hwnd, _):
            if not self.user32.IsWindowVisible(hwnd):
                return True
            pid = wintypes.DWORD()
            self.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value not in wanted:
                return True
            length = self.user32.GetWindowTextLengthW(hwnd)
            if not length:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            self.user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value
            if 'pokébot gen3' in title.lower() or 'pokebot gen3' in title.lower():
                found[pid.value] = (int(hwnd.value if hasattr(hwnd, 'value') else hwnd), title)
            return True

        self.user32.EnumWindows(inspect, 0)
        return found

    def work_area(self, hwnd: int) -> tuple[int, int, int, int]:
        monitor = self.user32.MonitorFromWindow(hwnd, 2)  # nearest monitor
        info = self.MONITORINFO()
        info.cbSize = ctypes.sizeof(self.MONITORINFO)
        if not self.user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            raise OSError('GetMonitorInfoW failed')
        r = info.rcWork
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def move(self, hwnd: int, x: int, y: int, width: int, height: int) -> bool:
        # NOZORDER | NOACTIVATE | SHOWWINDOW
        return bool(self.user32.SetWindowPos(hwnd, None, x, y, width, height, 0x0004 | 0x0010 | 0x0040))

    def front(self, hwnd: int, x: int, y: int, width: int, height: int) -> None:
        self.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        self.move(hwnd, x, y, width, height)
        self.user32.SetWindowPos(hwnd, wintypes.HWND(-1), 0, 0, 0, 0,
                                 0x0001 | 0x0002 | 0x0010)  # topmost for raise
        self.user32.SetWindowPos(hwnd, wintypes.HWND(-2), 0, 0, 0, 0,
                                 0x0001 | 0x0002 | 0x0010)  # immediately remove topmost
        self.user32.SetForegroundWindow(hwnd)


def arrangement(count: int, area: tuple[int, int, int, int], *,
                dashboard: bool) -> tuple[list[tuple[int, int, int, int]], tuple[int, int, int, int] | None]:
    left, top, totalw, totalh = area
    # Automatically use the selected monitor's usable area (taskbar excluded).
    # Reserve dashboard space only when the resulting game cells can still fit
    # near-native 1x GBA windows. On dense setups (such as 35 bots at 1080p),
    # use all available space for the bots instead of crushing them into a strip.
    reserved = 0
    if dashboard and count >= 2 and totalw >= 1200:
        desired = min(680, max(380, int(totalw * 0.35)))
        prospective_width = totalw - desired
        c, r = choose_grid(count, prospective_width, totalh)
        if prospective_width / c >= 264 and totalh / r >= 198:
            reserved = desired
    game_width = totalw - reserved
    cols, rows = choose_grid(count, game_width, totalh)
    if game_width / cols < 260 or totalh / rows < 195:
        _log(f"Display {totalw}x{totalh} has insufficient physical space for {count} full 1x game windows; best-fit tiles will be small. Consider a second monitor or fewer instances.")
    else:
        _log(f"Auto-detected usable display {totalw}x{totalh}; selected grid {cols}x{rows} for {count} windows.")
    positions = []
    for i in range(count):
        col, row = i % cols, i // cols
        x0 = left + (game_width * col) // cols
        x1 = left + (game_width * (col + 1)) // cols
        y0 = top + (totalh * row) // rows
        y1 = top + (totalh * (row + 1)) // rows
        positions.append((x0 + 2, y0 + 2, max(120, x1 - x0 - 4), max(110, y1 - y0 - 4)))
    dash_position = (left + game_width, top, reserved, totalh) if reserved else None
    return positions, dash_position


def _enable_dpi_awareness() -> None:
    """Obtain physical screen coordinates on scaled Windows displays."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor aware
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def run(batch: str, parent: int, workers: list[int], dashboard: int) -> None:
    if sys.platform != 'win32':
        return
    win = Win()
    bot_pids = [parent] + [p for p in workers if p != parent]
    expected = set(bot_pids + ([dashboard] if dashboard else []))
    last_set = set()
    _enable_dpi_awareness()
    started = time.monotonic()
    placed = False
    monitor_area = None
    while time.monotonic() - started < 50:
        found = win.windows(expected)
        bots = [found[p] for p in bot_pids if p in found]
        visible_ids = {p for p in bot_pids if p in found}
        if bots and (visible_ids != last_set or not placed):
            monitor_area = win.work_area(bots[0][0])
            positions, dash_rect = arrangement(len(bots), monitor_area, dashboard=True)
            for (hwnd, title), (x, y, w, h) in zip(bots, positions):
                win.move(hwnd, x, y, w, h)
            if dash_rect and dashboard in found:
                win.move(found[dashboard][0], *dash_rect)
            _log(f'Tiled {len(bots)}/{len(bot_pids)} bot windows; reserved dashboard strip={bool(dash_rect)}')
            placed, last_set = True, visible_ids
        if len(visible_ids) == len(bot_pids) and (dashboard in found or time.monotonic() - started > 3):
            break
        time.sleep(0.7)
    if not placed:
        _log('No matching PokéBot windows appeared within 50s; no windows moved.')
        return

    # On shiny, the other bots voluntarily exit via the existing coordinator.
    # This helper only raises/enlarges the winner. It never stops a process.
    winner_path = ROOT / 'shared_monitor_data' / 'batches' / batch / 'winner.json'
    alive_start = time.monotonic()
    while True:
        try:
            data = json.loads(winner_path.read_text(encoding='utf-8'))
        except (OSError, ValueError, UnicodeError):
            data = None
        if isinstance(data, dict) and data.get('batch') == batch and isinstance(data.get('profile'), str):
            profile = data['profile']
            # Main/worker GUI must still exist; wait for internal scale restoration.
            time.sleep(1.3)
            for _ in range(12):
                found = win.windows(set(bot_pids))
                match = [hwnd for hwnd, title in found.values() if title.startswith(profile + ' |')]
                if match:
                    if monitor_area is None:
                        monitor_area = win.work_area(match[0])
                    x, y, w, h = monitor_area
                    width = min(w, max(660, int(w * 0.55)))
                    height = min(h, max(500, int(h * 0.70)))
                    win.front(match[0], x + (w-width)//2, y + (h-height)//2, width, height)
                    _log(f'Shiny winner {profile}: restored and raised window.')
                    return
                time.sleep(0.5)
            _log(f'Shiny winner {profile} has no visible GUI window (already closed?).')
            return
        # After a hunt is manually ended, exit instead of running forever.
        found = win.windows(set(bot_pids))
        if not found and time.monotonic() - alive_start > 15:
            return
        time.sleep(1.6)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--batch', required=True)
    parser.add_argument('--parent', type=int, required=True)
    parser.add_argument('--workers', default='')
    parser.add_argument('--dashboard', type=int, default=0)
    args = parser.parse_args()
    import re
    if not re.fullmatch(r'[a-f0-9]{32}', args.batch):
        return
    workers = [int(n) for n in args.workers.split(',') if n.isdecimal()]
    try:
        run(args.batch, args.parent, workers, args.dashboard)
    except Exception as exc:
        _log(f'Window grid error: {type(exc).__name__}: {exc}')


if __name__ == '__main__':
    main()
