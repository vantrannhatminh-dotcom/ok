import ctypes
import os

from overlay import kernel32
from solver_core import CombinedSolverApp

# DPI awareness
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

# Đặt False để tắt hoàn toàn phím tắt bàn phím, chỉ dùng chuột giữa khi thi toàn màn hình
ENABLE_HOTKEYS = False
USE_MIDDLE_CLICK = True

if __name__ == "__main__":
    if os.name != "nt":
        raise SystemExit("Ứng dụng này chỉ chạy trên Windows.")
    kernel32.SetConsoleTitleW("Windows Audio Device Graph Isolation")
    CombinedSolverApp(
        models=("gemini-3.5-flash", "gemini-3.5-flash-lite"),
        dot_color=(205, 205, 205),
        dot_size=5,
        status_size=5,
        thinking_budget=8192,
        max_output_tokens=16384,
        crop_margins=True,
        enable_hotkeys=ENABLE_HOTKEYS,
        use_middle_click=USE_MIDDLE_CLICK,
    ).run()
