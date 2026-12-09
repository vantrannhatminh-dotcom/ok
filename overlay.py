"""Win32 micro-dot overlay module using ctypes.

Features:
- Independent tiny circular windows (LWA_COLORKEY | LWA_ALPHA + Ellipse) so
  WDA_EXCLUDEFROMCAPTURE works reliably without SetWindowRgn or black screens.
- Strict click-through & non-activating flags (WS_EX_TRANSPARENT, WS_EX_NOACTIVATE,
  WM_NCHITTEST -> HTTRANSPARENT, WM_MOUSEACTIVATE -> MA_NOACTIVATE).
- Event-driven GetMessageW loop (0% idle CPU, instant wakeup via PostMessageW).
- Window pooling (reuses HWNDs across solve turns) and cached GDI brushes.
- Built-in Win32 SetTimer auto-hide support and synchronous hide-before-capture.
"""

import ctypes
from ctypes import wintypes
import queue
import threading

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LPARAM_T = ctypes.c_ssize_t
WPARAM_T = ctypes.c_size_t
LRESULT_T = ctypes.c_ssize_t

# Window styles
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000

# Layered & capture flags
LWA_COLORKEY = 0x00000001
LWA_ALPHA = 0x00000002
WDA_EXCLUDEFROMCAPTURE = 0x00000011

# ShowWindow & SetWindowPos flags
SW_HIDE = 0
SW_SHOWNA = 8
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
HWND_TOPMOST = wintypes.HWND(-1)

# Window messages & return codes
WM_DESTROY = 0x0002
WM_PAINT = 0x000F
WM_CLOSE = 0x0010
WM_ERASEBKGND = 0x0014
WM_MOUSEACTIVATE = 0x0021
WM_NCHITTEST = 0x0084
WM_TIMER = 0x0113
WM_APP_FLUSH = 0x8001

HTTRANSPARENT = -1
MA_NOACTIVATE = 3
NULL_PEN = 8
SM_CXSCREEN = 0
SM_CYSCREEN = 1

AUTO_HIDE_TIMER_ID = 1
TOPMOST_TIMER_ID = 2
BLINK_TIMER_ID = 3
TOPMOST_INTERVAL_MS = 800
BLINK_INTERVAL_MS = 350

WNDPROC = ctypes.WINFUNCTYPE(
    LRESULT_T, wintypes.HWND, wintypes.UINT, WPARAM_T, LPARAM_T
)


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [
        ("hdc", wintypes.HDC),
        ("fErase", wintypes.BOOL),
        ("rcPaint", wintypes.RECT),
        ("fRestore", wintypes.BOOL),
        ("fIncUpdate", wintypes.BOOL),
        ("rgbReserved", ctypes.c_byte * 32),
    ]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


# Explicit 64-bit-safe Win32 signatures
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

gdi32.CreateSolidBrush.argtypes = [wintypes.COLORREF]
gdi32.CreateSolidBrush.restype = wintypes.HBRUSH
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.GetStockObject.argtypes = [ctypes.c_int]
gdi32.GetStockObject.restype = wintypes.HGDIOBJ
gdi32.Ellipse.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
gdi32.Ellipse.restype = wintypes.BOOL
gdi32.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
gdi32.SetBkMode.restype = ctypes.c_int
gdi32.SetTextColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
gdi32.SetTextColor.restype = wintypes.COLORREF
gdi32.TextOutW.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.LPCWSTR, ctypes.c_int]
gdi32.TextOutW.restype = wintypes.BOOL
gdi32.CreateFontW.argtypes = [
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR,
]
gdi32.CreateFontW.restype = wintypes.HFONT

user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DestroyWindow.restype = wintypes.BOOL
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM_T, LPARAM_T]
user32.DefWindowProcW.restype = LRESULT_T
user32.GetMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT
]
user32.GetMessageW.restype = ctypes.c_int
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.TranslateMessage.restype = wintypes.BOOL
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = LRESULT_T
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM_T, LPARAM_T]
user32.PostMessageW.restype = wintypes.BOOL
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.PostQuitMessage.restype = None
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.UINT,
]
user32.SetWindowPos.restype = wintypes.BOOL
user32.InvalidateRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT), wintypes.BOOL]
user32.InvalidateRect.restype = wintypes.BOOL
user32.BeginPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
user32.BeginPaint.restype = wintypes.HDC
user32.EndPaint.argtypes = [wintypes.HWND, ctypes.POINTER(PAINTSTRUCT)]
user32.EndPaint.restype = wintypes.BOOL
user32.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.HBRUSH]
user32.FillRect.restype = ctypes.c_int
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetClientRect.restype = wintypes.BOOL
user32.SetLayeredWindowAttributes.argtypes = [
    wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD
]
user32.SetLayeredWindowAttributes.restype = wintypes.BOOL
user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
user32.SetTimer.restype = ctypes.c_size_t
user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
user32.KillTimer.restype = wintypes.BOOL


def rgb_to_colorref(r, g, b):
    return (int(r) & 0xFF) | ((int(g) & 0xFF) << 8) | ((int(b) & 0xFF) << 16)


COLORKEY = rgb_to_colorref(1, 0, 1)


class NativeOverlay:
    """Pooled, click-through, non-activating Win32 micro-dot overlay."""

    def __init__(self, dot_color=(212, 212, 212), dot_size=6, status_size=6):
        self.dot_color_rgb = dot_color
        self.dot_size = max(4, int(dot_size))
        self.status_size = max(4, int(status_size))
        self.commands = queue.Queue()
        self.status_hwnd = None
        self.dot_pool = []
        self.active_count = 0
        self.hidden_for_capture = False
        self.hwnd_colors = {}
        self._brushes = {}
        self.status_text = ""
        self._status_pos = (15, 15)
        self._font = None
        self._err_blinking = False
        self._err_blink_phase = False
        self._stopped = False
        self.ready = threading.Event()
        self._proc_ref = WNDPROC(self._wnd_proc)
        self._class_name = "AudioDeviceIsolationMicroDot"
        self._hinst = kernel32.GetModuleHandleW(None)
        self._thread = threading.Thread(target=self._ui_thread, daemon=True)
        self._thread.start()
        if not self.ready.wait(timeout=10):
            raise RuntimeError("Không thể khởi tạo cửa sổ overlay Win32")

    def _get_brush(self, colorref):
        brush = self._brushes.get(colorref)
        if not brush:
            brush = gdi32.CreateSolidBrush(colorref)
            self._brushes[colorref] = brush
        return brush

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_PAINT:
            ps = PAINTSTRUCT()
            hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
            rc = wintypes.RECT()
            user32.GetClientRect(hwnd, ctypes.byref(rc))
            user32.FillRect(hdc, ctypes.byref(rc), self._get_brush(COLORKEY))

            color = self.hwnd_colors.get(hwnd, rgb_to_colorref(*self.dot_color_rgb))
            old_brush = gdi32.SelectObject(hdc, self._get_brush(color))
            old_pen = gdi32.SelectObject(hdc, gdi32.GetStockObject(NULL_PEN))
            if hwnd == self.status_hwnd and self.status_text:
                dot_top = max(0, (rc.bottom - self.status_size) // 2)
                gdi32.Ellipse(hdc, 0, dot_top, self.status_size + 1, dot_top + self.status_size + 1)
                gdi32.SetBkMode(hdc, 1)
                gdi32.SetTextColor(hdc, rgb_to_colorref(205, 205, 205))
                old_font = gdi32.SelectObject(hdc, self._font) if self._font else None
                gdi32.TextOutW(hdc, self.status_size + 6, 1, self.status_text, len(self.status_text))
                if old_font:
                    gdi32.SelectObject(hdc, old_font)
            else:
                gdi32.Ellipse(hdc, 0, 0, rc.right + 1, rc.bottom + 1)
            gdi32.SelectObject(hdc, old_pen)
            gdi32.SelectObject(hdc, old_brush)

            user32.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        if msg == WM_NCHITTEST:
            return HTTRANSPARENT
        if msg == WM_MOUSEACTIVATE:
            return MA_NOACTIVATE
        if msg == WM_ERASEBKGND:
            return 1
        if msg == WM_TIMER and wparam == AUTO_HIDE_TIMER_ID:
            user32.KillTimer(hwnd, AUTO_HIDE_TIMER_ID)
            self._apply_dots([], 0)
            self._apply_status_text("", 0.0)
            self._apply_status(("idle", rgb_to_colorref(205, 205, 205)))
            return 0
        if msg == WM_TIMER and wparam == TOPMOST_TIMER_ID:
            self._reassert_topmost()
            return 0
        if msg == WM_TIMER and wparam == BLINK_TIMER_ID:
            if self._err_blinking and self.status_hwnd:
                self._err_blink_phase = not self._err_blink_phase
                blink_color = (
                    rgb_to_colorref(240, 85, 85)
                    if self._err_blink_phase
                    else rgb_to_colorref(245, 200, 75)
                )
                self.hwnd_colors[self.status_hwnd] = blink_color
                user32.InvalidateRect(self.status_hwnd, None, False)
            return 0
        if msg == WM_APP_FLUSH:
            self._drain_commands()
            return 0
        if msg == WM_CLOSE:
            self._cleanup_windows()
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _create_dot_window(self, x, y, size, colorref, show=True):
        ex_style = (
            WS_EX_TOPMOST
            | WS_EX_LAYERED
            | WS_EX_TRANSPARENT
            | WS_EX_TOOLWINDOW
            | WS_EX_NOACTIVATE
        )
        hwnd = user32.CreateWindowExW(
            ex_style, self._class_name, "", WS_POPUP,
            int(x), int(y), int(size), int(size), None, None, self._hinst, None
        )
        if not hwnd:
            return None, False
        self.hwnd_colors[hwnd] = colorref
        user32.SetLayeredWindowAttributes(hwnd, COLORKEY, 235, LWA_COLORKEY | LWA_ALPHA)
        ok = user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)
        if show:
            user32.ShowWindow(hwnd, SW_SHOWNA)
            user32.SetWindowPos(
                hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW
            )
        return hwnd, bool(ok)

    def _apply_dots(self, dots, auto_hide_seconds=0.0):
        if self.status_hwnd:
            user32.KillTimer(self.status_hwnd, AUTO_HIDE_TIMER_ID)

        dot_color = rgb_to_colorref(*self.dot_color_rgb)
        needed = len(dots)

        while len(self.dot_pool) < needed:
            hwnd, _ = self._create_dot_window(0, 0, self.dot_size, dot_color, show=False)
            if not hwnd:
                break
            self.dot_pool.append(hwnd)

        count = min(needed, len(self.dot_pool))
        for i in range(count):
            hwnd = self.dot_pool[i]
            x, y, h = dots[i]
            dx = max(1, int(x - 10))
            dy = max(1, int(y + (h - self.dot_size) / 2))
            self.hwnd_colors[hwnd] = dot_color
            flags = SWP_NOACTIVATE | (SWP_SHOWWINDOW if not self.hidden_for_capture else 0)
            user32.SetWindowPos(
                hwnd, HWND_TOPMOST, dx, dy, self.dot_size, self.dot_size, flags
            )
            if self.hidden_for_capture:
                user32.ShowWindow(hwnd, SW_HIDE)
            user32.InvalidateRect(hwnd, None, False)

        for i in range(count, len(self.dot_pool)):
            user32.ShowWindow(self.dot_pool[i], SW_HIDE)

        self.active_count = count
        if count > 0 and auto_hide_seconds and auto_hide_seconds > 0 and self.status_hwnd:
            user32.SetTimer(
                self.status_hwnd, AUTO_HIDE_TIMER_ID, int(auto_hide_seconds * 1000), None
            )

    def _apply_status(self, payload):
        if not self.status_hwnd:
            return
        state, colorref = payload
        if state == "err":
            self._err_blinking = True
            self._err_blink_phase = True
            user32.SetTimer(self.status_hwnd, BLINK_TIMER_ID, BLINK_INTERVAL_MS, None)
        else:
            if self._err_blinking:
                self._err_blinking = False
                user32.KillTimer(self.status_hwnd, BLINK_TIMER_ID)
        self.hwnd_colors[self.status_hwnd] = colorref
        if not self.hidden_for_capture:
            user32.ShowWindow(self.status_hwnd, SW_SHOWNA)
            user32.SetWindowPos(
                self.status_hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW
            )
        user32.InvalidateRect(self.status_hwnd, None, False)

    def _apply_status_text(self, text, auto_hide_seconds=0.0):
        self.status_text = str(text or "").strip()
        if not self.status_hwnd:
            return
        sx, sy = self._status_pos
        if self.status_text:
            w = max(self.status_size + 24, self.status_size + 24 + len(self.status_text) * 14)
            h = max(self.status_size, 28)
            y = max(2, sy - (h - self.status_size) // 2)
        else:
            w = self.status_size
            h = self.status_size
            y = sy
        flags = SWP_NOACTIVATE | (SWP_SHOWWINDOW if not self.hidden_for_capture else 0)
        user32.SetWindowPos(self.status_hwnd, HWND_TOPMOST, sx, y, w, h, flags)
        user32.InvalidateRect(self.status_hwnd, None, True)
        if self.status_text and auto_hide_seconds and auto_hide_seconds > 0:
            user32.SetTimer(
                self.status_hwnd, AUTO_HIDE_TIMER_ID, int(auto_hide_seconds * 1000), None
            )

    def _apply_hide_all(self):
        self.hidden_for_capture = True
        if self.status_hwnd:
            user32.ShowWindow(self.status_hwnd, SW_HIDE)
        for i in range(self.active_count):
            user32.ShowWindow(self.dot_pool[i], SW_HIDE)

    def _reassert_topmost(self):
        if self.hidden_for_capture:
            return
        flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW
        if self.status_hwnd:
            user32.SetWindowPos(self.status_hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
        for i in range(self.active_count):
            user32.SetWindowPos(self.dot_pool[i], HWND_TOPMOST, 0, 0, 0, 0, flags)

    def _apply_restore_all(self):
        self.hidden_for_capture = False
        if self.status_hwnd:
            user32.ShowWindow(self.status_hwnd, SW_SHOWNA)
            user32.SetWindowPos(
                self.status_hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW
            )
        for i in range(self.active_count):
            hwnd = self.dot_pool[i]
            user32.ShowWindow(hwnd, SW_SHOWNA)
            user32.SetWindowPos(
                hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW
            )

    def _drain_commands(self):
        try:
            while True:
                action, payload = self.commands.get_nowait()
                if action == "dots":
                    dots, auto_hide_seconds = payload
                    self._apply_dots(dots, auto_hide_seconds)
                elif action == "status":
                    self._apply_status(payload)
                elif action == "status_text":
                    text, auto_hide_seconds = payload
                    self._apply_status_text(text, auto_hide_seconds)
                elif action == "hide_all":
                    self._apply_hide_all()
                    if payload is not None:
                        payload.set()
                elif action == "restore_all":
                    self._apply_restore_all()
        except queue.Empty:
            pass

    def _cleanup_windows(self):
        if self.status_hwnd:
            user32.KillTimer(self.status_hwnd, AUTO_HIDE_TIMER_ID)
            user32.KillTimer(self.status_hwnd, TOPMOST_TIMER_ID)
            user32.KillTimer(self.status_hwnd, BLINK_TIMER_ID)
            self.hwnd_colors.pop(self.status_hwnd, None)
            user32.DestroyWindow(self.status_hwnd)
            self.status_hwnd = None
        for hwnd in self.dot_pool:
            self.hwnd_colors.pop(hwnd, None)
            user32.DestroyWindow(hwnd)
        self.dot_pool.clear()
        self.active_count = 0
        for brush in self._brushes.values():
            gdi32.DeleteObject(brush)
        self._brushes.clear()
        if self._font:
            gdi32.DeleteObject(self._font)
            self._font = None

    def _ui_thread(self):
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._proc_ref
        wc.hInstance = self._hinst
        wc.lpszClassName = self._class_name
        user32.RegisterClassExW(ctypes.byref(wc))

        sh = user32.GetSystemMetrics(SM_CYSCREEN)
        sx, sy = 15, max(10, sh - 62)
        self._status_pos = (sx, sy)
        # iQuality=3 (NONANTIALIASED_QUALITY) prevents dark/purple halo fringes on COLORKEY windows
        self._font = gdi32.CreateFontW(
            22, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 3, 0, "Segoe UI"
        )
        hwnd, ok = self._create_dot_window(
            sx, sy, self.status_size, rgb_to_colorref(205, 205, 205)
        )
        if hwnd:
            self.status_hwnd = hwnd
            user32.SetTimer(
                self.status_hwnd, TOPMOST_TIMER_ID, TOPMOST_INTERVAL_MS, None
            )
            if ok:
                print("[OK] Đã bật tàng hình 100% trước Meet & Snipping Tool (không đen màn hình).")
            else:
                print(f"[Cảnh báo] Windows từ chối ẩn capture (mã {ctypes.get_last_error()})")
        self.ready.set()

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _post(self, action, payload=None):
        if self._stopped or not self.status_hwnd:
            return
        self.commands.put((action, payload))
        user32.PostMessageW(self.status_hwnd, WM_APP_FLUSH, 0, 0)

    def mark(self, dots, auto_hide_seconds=0.0):
        self._post("dots", (list(dots), float(auto_hide_seconds or 0.0)))

    def clear(self):
        self.mark([], 0.0)
        self.set_status_text("", 0.0)

    def set_status_text(self, text, auto_hide_seconds=0.0):
        self._post("status_text", (str(text or ""), float(auto_hide_seconds or 0.0)))

    def hide_temporarily(self, wait=True):
        if self._stopped or not self.status_hwnd:
            return
        done = threading.Event() if wait else None
        self._post("hide_all", done)
        if done:
            done.wait(timeout=0.2)

    def restore_visibility(self):
        self._post("restore_all", None)

    def set_status(self, state):
        colors = {
            "idle": rgb_to_colorref(205, 205, 205),  # Trắng xám nhạt (Sẵn sàng)
            "busy": rgb_to_colorref(235, 205, 130),  # Vàng nhạt (Đang giải)
            "ok":   rgb_to_colorref(175, 220, 185),  # Xanh nhạt (Xong)
            "err":  rgb_to_colorref(240, 85, 85),    # Đỏ-Vàng nhấp nháy (Lỗi)
        }
        norm_state = state if state in colors else "idle"
        self._post("status", (norm_state, colors[norm_state]))

    def stop(self):
        if self._stopped:
            return
        self._stopped = True
        if self.status_hwnd:
            user32.PostMessageW(self.status_hwnd, WM_CLOSE, 0, 0)
            self._thread.join(timeout=1.0)
