import copy
import ctypes
import ctypes.wintypes
from contextlib import contextmanager
import json
from pathlib import Path
import re
import shutil
import sys
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk
import traceback
import unicodedata
import uuid


user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

SCRIPT_FILE = Path(__file__).with_name("last_script.json")
SCRIPT_LIBRARY_FILE = Path(__file__).with_name("script_library.json")
SETTINGS_FILE = Path(__file__).with_name("tool_settings.json")
ERROR_LOG_FILE = Path(__file__).with_name("error.log")
SCRIPTS_DIR = Path(__file__).with_name("scripts")
APP_ICON_FILE = Path(__file__).with_name("clicker_icon_crisp.ico")
APP_ICON_SIZES = (256, 128, 64, 48, 40, 32, 24, 20, 16)
APP_USER_MODEL_ID = "WXdian.AutoOperationScriptTool"
SCRIPT_LIBRARY_VERSION = 1
SCRIPT_NAME_MAX_LENGTH = 40
SCRIPT_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")
MAX_UNDO_HISTORY = 50
DRAG_THRESHOLD_PX = 12

DPI_AWARENESS_CONTEXT_UNAWARE = ctypes.c_void_p(-1)
DPI_AWARENESS_CONTEXT_SYSTEM_AWARE = ctypes.c_void_p(-2)
GA_ROOT = 2
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020

_get_window_long_ptr = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
_set_window_long_ptr = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
_get_window_long_ptr.argtypes = [ctypes.wintypes.HWND, ctypes.c_int]
_get_window_long_ptr.restype = ctypes.c_ssize_t
_set_window_long_ptr.argtypes = [ctypes.wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
_set_window_long_ptr.restype = ctypes.c_ssize_t
user32.SetWindowPos.argtypes = [
    ctypes.wintypes.HWND,
    ctypes.wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.wintypes.UINT,
]
user32.SetWindowPos.restype = ctypes.wintypes.BOOL


def make_window_click_through(hwnd):
    """Apply WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE so clicks pass straight through."""
    try:
        ex_style = _get_window_long_ptr(hwnd, GWL_EXSTYLE)
        new_style = (
            ex_style
            | WS_EX_LAYERED
            | WS_EX_TRANSPARENT
            | WS_EX_NOACTIVATE
            | WS_EX_TOOLWINDOW
        )
        _set_window_long_ptr(hwnd, GWL_EXSTYLE, new_style)
        user32.SetWindowPos(
            hwnd,
            0,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
        return True
    except Exception:
        return False

# Configure Win32 function prototypes explicitly for 64-bit safety.
user32.GetCursorPos.argtypes = [ctypes.POINTER(ctypes.wintypes.POINT)]
user32.GetCursorPos.restype = ctypes.wintypes.BOOL
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = ctypes.wintypes.BOOL
user32.mouse_event.argtypes = [
    ctypes.wintypes.DWORD,
    ctypes.wintypes.DWORD,
    ctypes.wintypes.DWORD,
    ctypes.wintypes.DWORD,
    ctypes.c_size_t,
]
user32.mouse_event.restype = None
user32.keybd_event.argtypes = [
    ctypes.wintypes.BYTE,
    ctypes.wintypes.BYTE,
    ctypes.wintypes.DWORD,
    ctypes.c_size_t,
]
user32.keybd_event.restype = None
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetWindowRect.argtypes = [
    ctypes.wintypes.HWND,
    ctypes.POINTER(ctypes.wintypes.RECT),
]
user32.GetWindowRect.restype = ctypes.wintypes.BOOL
user32.WindowFromPoint.argtypes = [ctypes.wintypes.POINT]
user32.WindowFromPoint.restype = ctypes.wintypes.HWND
user32.GetAncestor.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.UINT]
user32.GetAncestor.restype = ctypes.wintypes.HWND


def _query_process_dpi_aware():
    try:
        awareness = ctypes.c_int()
        get_awareness = ctypes.windll.shcore.GetProcessDpiAwareness
        get_awareness.argtypes = [ctypes.wintypes.HANDLE, ctypes.POINTER(ctypes.c_int)]
        get_awareness.restype = ctypes.c_long
        if get_awareness(None, ctypes.byref(awareness)) == 0:
            return awareness.value != 0
    except (AttributeError, OSError):
        pass
    return False


def _enable_sharp_dpi_rendering():
    """Enable sharp Windows text before Tk creates its first native window."""
    try:
        set_context = user32.SetProcessDpiAwarenessContext
        set_context.argtypes = [ctypes.c_void_p]
        set_context.restype = ctypes.wintypes.BOOL
        if set_context(DPI_AWARENESS_CONTEXT_SYSTEM_AWARE):
            return True
    except (AttributeError, OSError):
        pass

    if _query_process_dpi_aware():
        return True

    try:
        set_aware = user32.SetProcessDPIAware
        set_aware.argtypes = []
        set_aware.restype = ctypes.wintypes.BOOL
        if set_aware():
            return True
    except (AttributeError, OSError):
        pass
    return _query_process_dpi_aware()


PROCESS_DPI_AWARE = _enable_sharp_dpi_rendering()


def _set_windows_app_identity():
    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        set_app_id = shell32.SetCurrentProcessExplicitAppUserModelID
        set_app_id.argtypes = [ctypes.c_wchar_p]
        set_app_id.restype = ctypes.c_long
        return set_app_id(APP_USER_MODEL_ID) == 0
    except (AttributeError, OSError):
        return False


WINDOWS_APP_ID_SET = _set_windows_app_identity()


def is_user_admin():
    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        shell32.IsUserAnAdmin.argtypes = []
        shell32.IsUserAnAdmin.restype = ctypes.wintypes.BOOL
        return bool(shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def get_system_dpi():
    try:
        get_dpi = user32.GetDpiForSystem
        get_dpi.argtypes = []
        get_dpi.restype = ctypes.c_uint
        dpi = int(get_dpi() or 0)
        if dpi:
            return max(96, dpi)
    except (AttributeError, OSError):
        pass

    try:
        user32.GetDC.argtypes = [ctypes.wintypes.HWND]
        user32.GetDC.restype = ctypes.wintypes.HDC
        user32.ReleaseDC.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.HDC]
        user32.ReleaseDC.restype = ctypes.c_int
        gdi32.GetDeviceCaps.argtypes = [ctypes.wintypes.HDC, ctypes.c_int]
        gdi32.GetDeviceCaps.restype = ctypes.c_int
        hdc = user32.GetDC(None)
        if hdc:
            try:
                dpi = int(gdi32.GetDeviceCaps(hdc, 88))  # LOGPIXELSX
                if dpi:
                    return max(96, dpi)
            finally:
                user32.ReleaseDC(None, hdc)
    except (AttributeError, OSError):
        pass
    return 96


SYSTEM_DPI = get_system_dpi()


def win32_muldiv(value, numerator, denominator):
    kernel32.MulDiv.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int]
    kernel32.MulDiv.restype = ctypes.c_int
    return int(kernel32.MulDiv(int(value), int(numerator), int(denominator)))


@contextmanager
def legacy_v1_dpi_context():
    """Make cursor APIs use the same 96-DPI coordinates as existing v1 scripts."""
    try:
        set_thread_context = user32.SetThreadDpiAwarenessContext
        set_thread_context.argtypes = [ctypes.c_void_p]
        set_thread_context.restype = ctypes.c_void_p
        previous_context = set_thread_context(DPI_AWARENESS_CONTEXT_UNAWARE)
    except (AttributeError, OSError):
        previous_context = None
        set_thread_context = None

    if not previous_context:
        yield False
        return

    try:
        yield True
    finally:
        if not set_thread_context(previous_context):
            raise ctypes.WinError(ctypes.get_last_error())


MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800

KEYEVENTF_KEYUP = 0x0002

VK_LBUTTON = 0x01
VK_RBUTTON = 0x02
VK_MBUTTON = 0x04
VK_XBUTTON1 = 0x05
VK_XBUTTON2 = 0x06
VK_BACK = 0x08
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_PAUSE = 0x13
VK_CAPITAL = 0x14
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_PRIOR = 0x21
VK_NEXT = 0x22
VK_END = 0x23
VK_HOME = 0x24
VK_LEFT = 0x25
VK_UP = 0x26
VK_RIGHT = 0x27
VK_DOWN = 0x28
VK_SNAPSHOT = 0x2C
VK_INSERT = 0x2D
VK_DELETE = 0x2E
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_F7 = 0x76
VK_F8 = 0x77
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_V = 0x56
VK_OEM_1 = 0xBA       # ;:
VK_OEM_PLUS = 0xBB    # =+
VK_OEM_COMMA = 0xBC   # ,<
VK_OEM_MINUS = 0xBD   # -_
VK_OEM_PERIOD = 0xBE  # .>
VK_OEM_2 = 0xBF       # /?
VK_OEM_3 = 0xC0       # `~
VK_OEM_4 = 0xDB       # [{
VK_OEM_5 = 0xDC       # \|
VK_OEM_6 = 0xDD       # ]}
VK_OEM_7 = 0xDE       # '"

MODIFIER_VKS = (VK_CONTROL, VK_MENU, VK_SHIFT, VK_LWIN, VK_RWIN)
DUPLICATE_MODIFIER_VKS = {
    VK_LSHIFT,
    VK_RSHIFT,
    VK_LCONTROL,
    VK_RCONTROL,
    VK_LMENU,
    VK_RMENU,
}

SPECIAL_KEYS = {
    VK_BACK: "Backspace",
    VK_TAB: "Tab",
    VK_RETURN: "Enter",
    VK_SHIFT: "Shift",
    VK_CONTROL: "Ctrl",
    VK_MENU: "Alt",
    VK_PAUSE: "Pause",
    VK_CAPITAL: "CapsLock",
    VK_ESCAPE: "Esc",
    VK_SPACE: "Space",
    VK_PRIOR: "PageUp",
    VK_NEXT: "PageDown",
    VK_END: "End",
    VK_HOME: "Home",
    VK_LEFT: "Left",
    VK_UP: "Up",
    VK_RIGHT: "Right",
    VK_DOWN: "Down",
    VK_SNAPSHOT: "PrintScreen",
    VK_INSERT: "Insert",
    VK_DELETE: "Delete",
    VK_LWIN: "Win",
    VK_RWIN: "RWin",
    VK_LSHIFT: "LShift",
    VK_RSHIFT: "RShift",
    VK_LCONTROL: "LCtrl",
    VK_RCONTROL: "RCtrl",
    VK_LMENU: "LAlt",
    VK_RMENU: "RAlt",
    VK_OEM_1: ";",
    VK_OEM_PLUS: "=",
    VK_OEM_COMMA: ",",
    VK_OEM_MINUS: "-",
    VK_OEM_PERIOD: ".",
    VK_OEM_2: "/",
    VK_OEM_3: "`",
    VK_OEM_4: "[",
    VK_OEM_5: "\\",
    VK_OEM_6: "]",
    VK_OEM_7: "'",
}

for _number in range(1, 25):
    SPECIAL_KEYS[0x6F + _number] = f"F{_number}"

for _code in range(ord("A"), ord("Z") + 1):
    SPECIAL_KEYS[_code] = chr(_code)

for _code in range(ord("0"), ord("9") + 1):
    SPECIAL_KEYS[_code] = chr(_code)

for _num in range(10):
    SPECIAL_KEYS[0x60 + _num] = f"Num{_num}"

KEY_NAME_ALIASES = {
    "CTRL": VK_CONTROL,
    "CONTROL": VK_CONTROL,
    "LCTRL": VK_LCONTROL,
    "RCTRL": VK_RCONTROL,
    "ALT": VK_MENU,
    "MENU": VK_MENU,
    "LALT": VK_LMENU,
    "RALT": VK_RMENU,
    "SHIFT": VK_SHIFT,
    "LSHIFT": VK_LSHIFT,
    "RSHIFT": VK_RSHIFT,
    "WIN": VK_LWIN,
    "LWIN": VK_LWIN,
    "WINDOWS": VK_LWIN,
    "META": VK_LWIN,
    "RWIN": VK_RWIN,
    "ENTER": VK_RETURN,
    "RETURN": VK_RETURN,
    "TAB": VK_TAB,
    "ESC": VK_ESCAPE,
    "ESCAPE": VK_ESCAPE,
    "SPACE": VK_SPACE,
    "BACKSPACE": VK_BACK,
    "BS": VK_BACK,
    "DELETE": VK_DELETE,
    "DEL": VK_DELETE,
    "INSERT": VK_INSERT,
    "INS": VK_INSERT,
    "HOME": VK_HOME,
    "END": VK_END,
    "PAGEUP": VK_PRIOR,
    "PGUP": VK_PRIOR,
    "PAGEDOWN": VK_NEXT,
    "PGDN": VK_NEXT,
    "UP": VK_UP,
    "DOWN": VK_DOWN,
    "LEFT": VK_LEFT,
    "RIGHT": VK_RIGHT,
    "CAPSLOCK": VK_CAPITAL,
    "CAPS": VK_CAPITAL,
    "PAUSE": VK_PAUSE,
    "PRINTSCREEN": VK_SNAPSHOT,
    "PRTSC": VK_SNAPSHOT,
    "PLUS": VK_OEM_PLUS,
    ";": VK_OEM_1,
    "=": VK_OEM_PLUS,
    ",": VK_OEM_COMMA,
    "-": VK_OEM_MINUS,
    ".": VK_OEM_PERIOD,
    "/": VK_OEM_2,
    "`": VK_OEM_3,
    "[": VK_OEM_4,
    "\\": VK_OEM_5,
    "]": VK_OEM_6,
    "'": VK_OEM_7,
}

BUTTON_CHOICES = ("左键", "右键", "中键")


def safe_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def safe_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def parse_strict_int(value, field_name, min_value=None, max_value=None):
    raw = str(value).strip()
    if not raw:
        raise ValueError(f"请输入{field_name}")
    try:
        parsed = int(raw)
    except ValueError as exc:
        raise ValueError(f"{field_name}必须是整数") from exc
    if min_value is not None and parsed < min_value:
        raise ValueError(f"{field_name}不能小于 {min_value}")
    if max_value is not None and parsed > max_value:
        raise ValueError(f"{field_name}不能大于 {max_value}")
    return parsed


def parse_strict_float(value, field_name, min_value=None, max_value=None):
    raw = str(value).strip()
    if not raw:
        raise ValueError(f"请输入{field_name}")
    try:
        parsed = float(raw)
    except ValueError as exc:
        raise ValueError(f"{field_name}必须是数字") from exc
    if parsed != parsed or parsed in (float("inf"), float("-inf")):
        raise ValueError(f"{field_name}必须是有效数字")
    if min_value is not None and parsed < min_value:
        raise ValueError(f"{field_name}不能小于 {min_value}")
    if max_value is not None and parsed > max_value:
        raise ValueError(f"{field_name}不能大于 {max_value}")
    return parsed


def format_seconds(value):
    seconds = max(0.0, safe_float(value, 0.0))
    text = f"{seconds:.3f}".rstrip("0").rstrip(".")
    return f"{text or '0'}s"


def normalize_script_name(value):
    name = unicodedata.normalize("NFKC", str(value or "")).strip()
    if name.casefold().endswith(".json"):
        name = name[:-5].rstrip()
    if not name or name in {".", ".."}:
        raise ValueError("脚本名称不能为空")
    if len(name) > SCRIPT_NAME_MAX_LENGTH:
        raise ValueError(f"脚本名称不能超过 {SCRIPT_NAME_MAX_LENGTH} 个字符")
    if re.search(r'[\\/:*?"<>|\x00-\x1f]', name) or name.endswith("."):
        raise ValueError('名称不能包含 \\ / : * ? " < > | 或换行')
    reserved_names = {"CON", "PRN", "AUX", "NUL"}
    reserved_names.update({f"COM{number}" for number in range(1, 10)})
    reserved_names.update({f"LPT{number}" for number in range(1, 10)})
    if name.split(".", 1)[0].upper() in reserved_names:
        raise ValueError("该名称是 Windows 保留名称，请换一个")
    return name


def key_name(vk):
    return SPECIAL_KEYS.get(int(vk), f"VK{int(vk)}")


def parse_key_token(token):
    raw = str(token or "").strip()
    if not raw:
        return None
    upper = raw.upper()
    if upper in KEY_NAME_ALIASES:
        return KEY_NAME_ALIASES[upper]
    if len(upper) == 1 and upper.isascii() and upper.isalnum():
        return ord(upper)
    if upper.startswith("F") and upper[1:].isdigit():
        number = int(upper[1:])
        if 1 <= number <= 24:
            return 0x6F + number
    if upper.startswith("NUM") and upper[3:].isdigit():
        number = int(upper[3:])
        if 0 <= number <= 9:
            return 0x60 + number
    if upper.startswith("VK") and upper[2:].isdigit():
        code = int(upper[2:])
        if 1 <= code <= 254:
            return code
    return None


def parse_hotkey_string(text):
    raw = str(text or "").strip()
    if not raw:
        raise ValueError("快捷键不能为空，例如 Ctrl+V 或 Alt+Tab")
    parts = [part.strip() for part in raw.split("+")]
    if any(not part for part in parts):
        raise ValueError("快捷键格式无效，请不要有多余的 + 号")
    vks = []
    canonical_parts = []
    seen = set()
    for part in parts:
        vk = parse_key_token(part)
        if vk is None:
            raise ValueError(
                f"不支持的按键：{part}（支持 Ctrl/Alt/Shift/Win、A-Z、0-9、F1-F24、Enter、Tab、Esc、Space、Backspace、Delete、方向键等）"
            )
        if vk in seen:
            continue
        seen.add(vk)
        vks.append(vk)
        canonical_parts.append(key_name(vk))
    if not vks:
        raise ValueError("快捷键不能为空")
    return "+".join(canonical_parts), vks


def get_cursor_pos():
    point = ctypes.wintypes.POINT()
    with legacy_v1_dpi_context() as windows_virtualized:
        if not user32.GetCursorPos(ctypes.byref(point)):
            raise ctypes.WinError(ctypes.get_last_error())
    if PROCESS_DPI_AWARE and not windows_virtualized:
        point.x = win32_muldiv(point.x, 96, SYSTEM_DPI)
        point.y = win32_muldiv(point.y, 96, SYSTEM_DPI)
    return point.x, point.y


def set_cursor_pos(x, y):
    with legacy_v1_dpi_context() as windows_virtualized:
        target_x = int(x)
        target_y = int(y)
        if PROCESS_DPI_AWARE and not windows_virtualized:
            target_x = win32_muldiv(target_x, SYSTEM_DPI, 96)
            target_y = win32_muldiv(target_y, SYSTEM_DPI, 96)
        if not user32.SetCursorPos(target_x, target_y):
            raise ctypes.WinError(ctypes.get_last_error())


def mouse_event(flags, data=0):
    dword_data = int(data) & 0xFFFFFFFF
    user32.mouse_event(int(flags), 0, 0, dword_data, 0)


def key_down(vk):
    user32.keybd_event(int(vk) & 0xFF, 0, 0, 0)


def key_up(vk):
    user32.keybd_event(int(vk) & 0xFF, 0, KEYEVENTF_KEYUP, 0)


def press_key(vk, hold=0.03):
    key_down(vk)
    try:
        time.sleep(hold)
    finally:
        key_up(vk)


def is_key_down(vk):
    return bool(user32.GetAsyncKeyState(int(vk)) & 0x8000)


def show_windows_error_box(title, message):
    try:
        user32.MessageBoxW(0, str(message), str(title), 0x10)
    except Exception:
        pass


def log_and_show_fatal_error(exc_type, exc_value, exc_tb):
    detail = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        with ERROR_LOG_FILE.open("a", encoding="utf-8") as handle:
            handle.write(f"\n=== {timestamp} ===\n{detail}\n")
    except OSError:
        pass
    show_windows_error_box(
        "自动操作脚本工具 - 运行出错",
        f"程序遇到未处理异常：\n{exc_value}\n\n详细日志已写入：\n{ERROR_LOG_FILE}",
    )


class ActionEditDialog(tk.Toplevel):
    """Unified dialog for adding or editing any action in the timeline."""

    def __init__(self, parent, action=None, title="编辑动作"):
        super().__init__(parent)
        self.app = parent
        self.result = None
        self.original_action = copy.deepcopy(action) if action else {
            "type": "click",
            "button": "左键",
            "x": 0,
            "y": 0,
            "delay": 0.2,
        }
        self.kind = self.original_action.get("type", "click")

        self.title(title)
        self.configure(background=parent.colors["app_bg"])
        self.resizable(True, False)
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", self.on_cancel)

        self.delay_var = tk.StringVar(
            value=str(self.original_action.get("delay", 0.2))
        )
        self.button_var = tk.StringVar(
            value=self.original_action.get("button", "左键")
        )
        self.click_mode_var = tk.StringVar(
            value="双击" if self.kind == "double_click" else "单击"
        )
        self.x_var = tk.StringVar(
            value=""
            if self.original_action.get("x") is None
            else str(self.original_action.get("x"))
        )
        self.y_var = tk.StringVar(
            value=""
            if self.original_action.get("y") is None
            else str(self.original_action.get("y"))
        )
        self.end_x_var = tk.StringVar(
            value=str(self.original_action.get("end_x", 0))
        )
        self.end_y_var = tk.StringVar(
            value=str(self.original_action.get("end_y", 0))
        )
        self.seconds_var = tk.StringVar(
            value=str(self.original_action.get("seconds", 1.0))
        )
        self.amount_var = tk.StringVar(
            value=str(self.original_action.get("amount", -5))
        )
        self.hotkey_var = tk.StringVar(
            value=str(self.original_action.get("keys", ""))
        )
        self.key_var = tk.StringVar(
            value=key_name(self.original_action.get("vk", VK_RETURN))
        )
        self.text_widget = None

        self._build_ui()
        self.grab_set()
        self._center_over_parent()
        self.bind("<Escape>", lambda _event: self.on_cancel())
        if self.kind != "text":
            self.bind("<Return>", lambda _event: self.on_confirm())
        else:
            self.bind("<Control-Return>", lambda _event: self.on_confirm())

    def _build_ui(self):
        pad = self.app.ui_px(14)
        outer = ttk.Frame(self, padding=pad, style="App.TFrame")
        outer.pack(fill="both", expand=True)

        card = ttk.Frame(outer, style="AppleCard.TFrame", padding=pad)
        card.pack(fill="both", expand=True)
        card.columnconfigure(1, weight=1)

        row = 0
        if self.kind in ("click", "double_click", "mouse_down", "mouse_up"):
            if self.kind in ("click", "double_click"):
                ttk.Label(card, text="点击方式", style="Surface.TLabel").grid(
                    row=row, column=0, sticky="w", pady=(0, self.app.ui_px(8))
                )
                ttk.Combobox(
                    card,
                    textvariable=self.click_mode_var,
                    values=("单击", "双击"),
                    state="readonly",
                ).grid(
                    row=row,
                    column=1,
                    columnspan=2,
                    sticky="ew",
                    padx=(self.app.ui_px(10), 0),
                    pady=(0, self.app.ui_px(8)),
                )
                row += 1

            ttk.Label(card, text="鼠标按键", style="Surface.TLabel").grid(
                row=row, column=0, sticky="w", pady=(0, self.app.ui_px(8))
            )
            ttk.Combobox(
                card,
                textvariable=self.button_var,
                values=BUTTON_CHOICES,
                state="readonly",
            ).grid(
                row=row,
                column=1,
                columnspan=2,
                sticky="ew",
                padx=(self.app.ui_px(10), 0),
                pady=(0, self.app.ui_px(8)),
            )
            row += 1

            row = self._add_coord_row(card, row, "坐标 X / Y", self.x_var, self.y_var)

        elif self.kind == "drag":
            ttk.Label(card, text="鼠标按键", style="Surface.TLabel").grid(
                row=row, column=0, sticky="w", pady=(0, self.app.ui_px(8))
            )
            ttk.Combobox(
                card,
                textvariable=self.button_var,
                values=BUTTON_CHOICES,
                state="readonly",
            ).grid(
                row=row,
                column=1,
                columnspan=2,
                sticky="ew",
                padx=(self.app.ui_px(10), 0),
                pady=(0, self.app.ui_px(8)),
            )
            row += 1
            row = self._add_coord_row(card, row, "起点 X / Y", self.x_var, self.y_var)
            row = self._add_coord_row(
                card, row, "终点 X / Y", self.end_x_var, self.end_y_var
            )

        elif self.kind == "wait":
            ttk.Label(card, text="等待秒数", style="Surface.TLabel").grid(
                row=row, column=0, sticky="w", pady=(0, self.app.ui_px(8))
            )
            entry = ttk.Entry(card, textvariable=self.seconds_var)
            entry.grid(
                row=row,
                column=1,
                columnspan=2,
                sticky="ew",
                padx=(self.app.ui_px(10), 0),
                pady=(0, self.app.ui_px(8)),
            )
            entry.focus_set()
            row += 1

        elif self.kind == "scroll":
            ttk.Label(card, text="滚动格数", style="Surface.TLabel").grid(
                row=row, column=0, sticky="w", pady=(0, self.app.ui_px(8))
            )
            entry = ttk.Entry(card, textvariable=self.amount_var)
            entry.grid(
                row=row,
                column=1,
                columnspan=2,
                sticky="ew",
                padx=(self.app.ui_px(10), 0),
                pady=(0, self.app.ui_px(8)),
            )
            entry.focus_set()
            row += 1
            ttk.Label(
                card,
                text="正数向上滚动，负数向下滚动。",
                style="Muted.Surface.TLabel",
            ).grid(
                row=row,
                column=1,
                columnspan=2,
                sticky="w",
                padx=(self.app.ui_px(10), 0),
                pady=(0, self.app.ui_px(8)),
            )
            row += 1
            row = self._add_coord_row(
                card, row, "滚动位置(可选)", self.x_var, self.y_var
            )
            ttk.Label(
                card,
                text="坐标留空则在当前鼠标所在位置滚动。",
                style="Muted.Surface.TLabel",
            ).grid(
                row=row,
                column=1,
                columnspan=2,
                sticky="w",
                padx=(self.app.ui_px(10), 0),
                pady=(0, self.app.ui_px(8)),
            )
            row += 1

        elif self.kind == "text":
            ttk.Label(card, text="文字内容", style="Surface.TLabel").grid(
                row=row, column=0, sticky="nw", pady=(self.app.ui_px(4), self.app.ui_px(8))
            )
            text_frame = ttk.Frame(card, style="Surface.TFrame")
            text_frame.grid(
                row=row,
                column=1,
                columnspan=2,
                sticky="nsew",
                padx=(self.app.ui_px(10), 0),
                pady=(0, self.app.ui_px(8)),
            )
            text_frame.columnconfigure(0, weight=1)
            text_frame.rowconfigure(0, weight=1)
            self.text_widget = tk.Text(
                text_frame,
                width=42,
                height=7,
                wrap="word",
                font=self.app.fonts["body"],
                background=self.app.colors["surface"],
                foreground=self.app.colors["text"],
                relief="solid",
                borderwidth=1,
                highlightthickness=1,
                highlightbackground=self.app.colors["border"],
                highlightcolor=self.app.colors["accent"],
                padx=self.app.ui_px(8),
                pady=self.app.ui_px(6),
            )
            self.text_widget.insert("1.0", str(self.original_action.get("text", "")))
            text_scroll = ttk.Scrollbar(
                text_frame, orient="vertical", command=self.text_widget.yview
            )
            self.text_widget.configure(yscrollcommand=text_scroll.set)
            self.text_widget.grid(row=0, column=0, sticky="nsew")
            text_scroll.grid(row=0, column=1, sticky="ns")
            self.text_widget.focus_set()
            row += 1
            ttk.Label(
                card,
                text="支持多行换行粘贴；按 Ctrl+Enter 快速保存。",
                style="Muted.Surface.TLabel",
            ).grid(
                row=row,
                column=1,
                columnspan=2,
                sticky="w",
                padx=(self.app.ui_px(10), 0),
                pady=(0, self.app.ui_px(8)),
            )
            row += 1

        elif self.kind == "hotkey":
            ttk.Label(card, text="快捷键", style="Surface.TLabel").grid(
                row=row, column=0, sticky="w", pady=(0, self.app.ui_px(8))
            )
            entry = ttk.Entry(card, textvariable=self.hotkey_var)
            entry.grid(
                row=row,
                column=1,
                columnspan=2,
                sticky="ew",
                padx=(self.app.ui_px(10), 0),
                pady=(0, self.app.ui_px(8)),
            )
            entry.focus_set()
            row += 1
            ttk.Label(
                card,
                text="例如 Ctrl+V、Alt+Tab、Ctrl+Shift+S、Win+D、Ctrl+Delete",
                style="Muted.Surface.TLabel",
                wraplength=self.app.ui_px(320),
                justify="left",
            ).grid(
                row=row,
                column=1,
                columnspan=2,
                sticky="w",
                padx=(self.app.ui_px(10), 0),
                pady=(0, self.app.ui_px(8)),
            )
            row += 1

        elif self.kind in ("key_press", "key_down", "key_up"):
            ttk.Label(card, text="按键名称", style="Surface.TLabel").grid(
                row=row, column=0, sticky="w", pady=(0, self.app.ui_px(8))
            )
            entry = ttk.Entry(card, textvariable=self.key_var)
            entry.grid(
                row=row,
                column=1,
                columnspan=2,
                sticky="ew",
                padx=(self.app.ui_px(10), 0),
                pady=(0, self.app.ui_px(8)),
            )
            entry.focus_set()
            row += 1
            ttk.Label(
                card,
                text="可填 Enter、Tab、Space、A、F5 或 VK13 等虚拟键码。",
                style="Muted.Surface.TLabel",
            ).grid(
                row=row,
                column=1,
                columnspan=2,
                sticky="w",
                padx=(self.app.ui_px(10), 0),
                pady=(0, self.app.ui_px(8)),
            )
            row += 1

        ttk.Label(card, text="执行前等待(秒)", style="Surface.TLabel").grid(
            row=row, column=0, sticky="w"
        )
        ttk.Entry(card, textvariable=self.delay_var).grid(
            row=row,
            column=1,
            columnspan=2,
            sticky="ew",
            padx=(self.app.ui_px(10), 0),
        )

        button_bar = ttk.Frame(outer, style="App.TFrame")
        button_bar.pack(fill="x", pady=(self.app.ui_px(12), 0))
        ttk.Button(
            button_bar,
            text="确定",
            command=self.on_confirm,
            style="Accent.TButton",
        ).pack(side="right")
        ttk.Button(
            button_bar,
            text="取消",
            command=self.on_cancel,
        ).pack(side="right", padx=(0, self.app.ui_px(8)))

    def _add_coord_row(self, parent, row, label, x_var, y_var):
        ttk.Label(parent, text=label, style="Surface.TLabel").grid(
            row=row, column=0, sticky="w", pady=(0, self.app.ui_px(8))
        )
        coords = ttk.Frame(parent, style="Surface.TFrame")
        coords.grid(
            row=row,
            column=1,
            columnspan=2,
            sticky="ew",
            padx=(self.app.ui_px(10), 0),
            pady=(0, self.app.ui_px(8)),
        )
        coords.columnconfigure(0, weight=1)
        coords.columnconfigure(1, weight=1)
        ttk.Entry(coords, textvariable=x_var, width=9).grid(
            row=0, column=0, sticky="ew", padx=(0, self.app.ui_px(6))
        )
        ttk.Entry(coords, textvariable=y_var, width=9).grid(
            row=0, column=1, sticky="ew", padx=(0, self.app.ui_px(8))
        )
        ttk.Button(
            coords,
            text="拾取(F7)",
            command=lambda xv=x_var, yv=y_var: self._pick_into(xv, yv),
        ).grid(row=0, column=2, sticky="e")
        return row + 1

    def _pick_into(self, x_var, y_var):
        self.grab_release()
        self.withdraw()
        try:
            picked = self.app.pick_screen_coordinate(restore_main=False)
        finally:
            if self.app.winfo_exists():
                self.app.deiconify()
            if self.winfo_exists():
                self.deiconify()
                self.lift()
                self.grab_set()
                self.focus_force()
        if picked is not None:
            x_var.set(str(picked[0]))
            y_var.set(str(picked[1]))

    def _center_over_parent(self):
        self.update_idletasks()
        width = max(self.app.ui_px(440), self.winfo_reqwidth())
        height = self.winfo_reqheight()
        parent_x = self.app.winfo_rootx()
        parent_y = self.app.winfo_rooty()
        parent_w = self.app.winfo_width()
        parent_h = self.app.winfo_height()
        pos_x = max(20, parent_x + (parent_w - width) // 2)
        pos_y = max(20, parent_y + (parent_h - height) // 2)
        self.geometry(f"{width}x{height}+{pos_x}+{pos_y}")

    def on_confirm(self):
        try:
            delay = round(
                parse_strict_float(self.delay_var.get(), "执行前等待", min_value=0.0),
                3,
            )
            action = copy.deepcopy(self.original_action)
            action["delay"] = delay

            if self.kind in ("click", "double_click", "mouse_down", "mouse_up"):
                x = parse_strict_int(self.x_var.get(), "X 坐标")
                y = parse_strict_int(self.y_var.get(), "Y 坐标")
                button = self.button_var.get()
                if button not in BUTTON_CHOICES:
                    button = "左键"
                if self.kind in ("click", "double_click"):
                    action["type"] = (
                        "double_click"
                        if self.click_mode_var.get() == "双击"
                        else "click"
                    )
                action["button"] = button
                action["x"] = x
                action["y"] = y

            elif self.kind == "drag":
                x = parse_strict_int(self.x_var.get(), "起点 X 坐标")
                y = parse_strict_int(self.y_var.get(), "起点 Y 坐标")
                end_x = parse_strict_int(self.end_x_var.get(), "终点 X 坐标")
                end_y = parse_strict_int(self.end_y_var.get(), "终点 Y 坐标")
                button = self.button_var.get()
                if button not in BUTTON_CHOICES:
                    button = "左键"
                action["type"] = "drag"
                action["button"] = button
                action["x"] = x
                action["y"] = y
                action["end_x"] = end_x
                action["end_y"] = end_y

            elif self.kind == "wait":
                seconds = round(
                    parse_strict_float(self.seconds_var.get(), "等待秒数", min_value=0.0),
                    3,
                )
                action["type"] = "wait"
                action["seconds"] = seconds

            elif self.kind == "scroll":
                amount = parse_strict_int(self.amount_var.get(), "滚动格数")
                if amount == 0:
                    raise ValueError("滚动格数不能为 0")
                raw_x = self.x_var.get().strip()
                raw_y = self.y_var.get().strip()
                if raw_x or raw_y:
                    action["x"] = parse_strict_int(raw_x, "滚动 X 坐标")
                    action["y"] = parse_strict_int(raw_y, "滚动 Y 坐标")
                else:
                    action.pop("x", None)
                    action.pop("y", None)
                action["type"] = "scroll"
                action["amount"] = amount

            elif self.kind == "text":
                content = self.text_widget.get("1.0", "end-1c")
                if not content:
                    raise ValueError("文字内容不能为空")
                action["type"] = "text"
                action["text"] = content

            elif self.kind == "hotkey":
                normalized, _vks = parse_hotkey_string(self.hotkey_var.get())
                action["type"] = "hotkey"
                action["keys"] = normalized

            elif self.kind in ("key_press", "key_down", "key_up"):
                vk = parse_key_token(self.key_var.get())
                if vk is None:
                    raise ValueError(f"无法识别的按键：{self.key_var.get()}")
                action["vk"] = vk

        except ValueError as exc:
            messagebox.showwarning("输入有误", str(exc), parent=self)
            return

        self.result = action
        self.destroy()

    def on_cancel(self):
        self.result = None
        self.destroy()


class AutoFairyStyleTool(tk.Tk):
    def __init__(self):
        super().__init__()
        self.apply_window_icon()
        self.window_dpi = self.get_window_dpi()
        self.ui_scale = self.window_dpi / 96.0
        self.tk.call("tk", "scaling", self.window_dpi / 72.0)
        self.title("自动操作脚本工具")
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        window_width = max(
            self.ui_px(780),
            min(self.ui_px(1200), screen_width - self.ui_px(80)),
        )
        window_height = max(
            self.ui_px(580),
            min(self.ui_px(740), screen_height - self.ui_px(140)),
        )
        window_x = max(self.ui_px(20), (screen_width - window_width) // 2)
        window_y = max(self.ui_px(20), (screen_height - window_height) // 2)
        self.geometry(f"{window_width}x{window_height}+{window_x}+{window_y}")
        self.minsize(
            min(self.ui_px(860), window_width),
            min(self.ui_px(640), window_height),
        )

        self.actions = []
        self.undo_stack = []
        self.redo_stack = []
        self.recording = False
        self.playing = False
        self.counting_down = False
        self.picking = False
        self.stop_requested = False
        self.last_record_time = None
        self.f8_was_down = False
        self.mouse_states = {
            VK_LBUTTON: False,
            VK_RBUTTON: False,
            VK_MBUTTON: False,
        }
        self.mouse_down_info = {}
        self.ignored_mouse_buttons = set()
        self.key_states = {}
        self.modifier_used_in_combo = set()

        self.record_keys_var = tk.BooleanVar(value=False)
        self.show_play_overlay_var = tk.BooleanVar(value=True)
        self.record_count_var = tk.StringVar(value="脚本动作：0")
        self.loop_count_var = tk.StringVar(value="3")
        self.play_delay_var = tk.StringVar(value="2")
        self.loop_interval_var = tk.StringVar(value="0")
        self.speed_var = tk.StringVar(value="1.0")
        self.record_delay_var = tk.StringVar(value="2")
        self.status_var = tk.StringVar(value="准备好了")
        self.cursor_var = tk.StringVar(value="当前鼠标位置：0, 0")
        self.script_name_var = tk.StringVar(value="默认脚本")

        self.overlay_window = None
        self.record_window = None
        self.overlay_click_through = False
        self.overlay_title_var = tk.StringVar(value="")
        self.overlay_badge_var = tk.StringVar(value="")
        self.overlay_hint_var = tk.StringVar(value="")
        self.overlay_button = None
        self.overlay_cancel_callback = None

        self.script_records = []
        self.current_script_id = None
        self._updating_script_selector = False
        self._cursor_poll_id = None
        self._record_poll_id = None
        self.is_admin = is_user_admin()

        self.load_settings()
        self.configure_styles()
        self.build_ui()
        self.bind_shortcuts()
        self.initialize_script_library()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.poll_cursor()
        self.poll_recording()

    def apply_window_icon(self):
        self._window_icon_photos = ()
        if not APP_ICON_FILE.is_file():
            return
        try:
            self.iconbitmap(default=str(APP_ICON_FILE))
        except (OSError, tk.TclError):
            pass
        try:
            from PIL import Image, ImageTk

            with Image.open(APP_ICON_FILE) as source:
                available_sizes = set(source.ico.sizes())
                photos = [
                    ImageTk.PhotoImage(
                        image=source.ico.getimage((size, size)).convert("RGBA"),
                        master=self,
                    )
                    for size in APP_ICON_SIZES
                    if (size, size) in available_sizes
                ]
            self._window_icon_photos = tuple(photos)
            if self._window_icon_photos:
                self.iconphoto(True, *self._window_icon_photos)
        except (ImportError, OSError, KeyError, ValueError, tk.TclError):
            pass

    def get_window_dpi(self):
        try:
            get_dpi = user32.GetDpiForWindow
            get_dpi.argtypes = [ctypes.wintypes.HWND]
            get_dpi.restype = ctypes.c_uint
            return max(96, int(get_dpi(self.winfo_id()) or SYSTEM_DPI))
        except (AttributeError, OSError, tk.TclError):
            return SYSTEM_DPI

    def ui_px(self, value):
        return max(1, win32_muldiv(value, self.window_dpi, 96))

    def load_header_icon(self):
        try:
            from PIL import Image, ImageTk

            icon_size = self.ui_px(42)
            with Image.open(APP_ICON_FILE) as source:
                available_sizes = set(source.ico.sizes())
                source_size = min(
                    available_sizes,
                    key=lambda item: abs(item[0] - icon_size),
                )
                image = source.ico.getimage(source_size).convert("RGBA")
                image = image.resize(
                    (icon_size, icon_size),
                    Image.Resampling.LANCZOS,
                )
            return ImageTk.PhotoImage(image=image, master=self)
        except (ImportError, OSError, KeyError, ValueError, tk.TclError):
            return None

    def load_settings(self):
        if not SETTINGS_FILE.is_file():
            return
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(data, dict):
            return
        if "loop_count" in data:
            self.loop_count_var.set(str(data["loop_count"]))
        if "play_delay" in data:
            self.play_delay_var.set(str(data["play_delay"]))
        if "loop_interval" in data:
            self.loop_interval_var.set(str(data["loop_interval"]))
        if "speed" in data:
            speed_val = str(data["speed"])
            if speed_val in ("0.5", "1.0", "2.0", "3.0"):
                self.speed_var.set(speed_val)
        if "record_delay" in data:
            self.record_delay_var.set(str(data["record_delay"]))
        if "record_keys" in data:
            self.record_keys_var.set(bool(data["record_keys"]))
        if "show_play_overlay" in data:
            self.show_play_overlay_var.set(bool(data["show_play_overlay"]))

    def save_settings(self):
        data = {
            "version": 1,
            "loop_count": self.loop_count_var.get().strip(),
            "play_delay": self.play_delay_var.get().strip(),
            "loop_interval": self.loop_interval_var.get().strip(),
            "speed": self.speed_var.get().strip(),
            "record_delay": self.record_delay_var.get().strip(),
            "record_keys": bool(self.record_keys_var.get()),
            "show_play_overlay": bool(self.show_play_overlay_var.get()),
        }
        try:
            self.atomic_write_json(SETTINGS_FILE, data)
        except OSError:
            pass

    def configure_styles(self):
        self.colors = {
            "app_bg": "#ECEEF4",
            "surface": "#FFFFFF",
            "surface_glass": "#F8F8FB",
            "surface_muted": "#E9E9EE",
            "surface_hover": "#E5E5EA",
            "surface_pressed": "#D8D8DD",
            "border": "#D2D2D7",
            "separator": "#E5E5EA",
            "text": "#1D1D1F",
            "text_muted": "#636366",
            "text_tertiary": "#8E8E93",
            "accent": "#0071E3",
            "accent_hover": "#006EDC",
            "accent_pressed": "#0062C3",
            "accent_soft": "#E8F3FF",
            "accent_border": "#BEDDFF",
            "danger": "#D70015",
            "danger_hover": "#B00012",
            "danger_soft": "#FFF0F1",
            "danger_border": "#FFC7CC",
            "success": "#248A3D",
        }
        self.configure(background=self.colors["app_bg"])

        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        self.fonts = {
            "body": ("Microsoft YaHei UI", 10),
            "body_bold": ("Microsoft YaHei UI", 10, "bold"),
            "section": ("Microsoft YaHei UI", 11, "bold"),
            "title": ("Microsoft YaHei UI", 18, "bold"),
            "record_title": ("Microsoft YaHei UI", 14, "bold"),
        }
        style.configure(".", font=self.fonts["body"])
        style.configure("App.TFrame", background=self.colors["app_bg"])
        style.configure("Surface.TFrame", background=self.colors["surface"])
        style.configure("Function.TFrame", background=self.colors["surface_glass"])
        style.configure("Glass.TFrame", background=self.colors["surface_glass"])
        style.configure("Muted.TFrame", background=self.colors["surface_muted"])

        native_surface_styles = {
            "AppleHeader.TFrame": ("surface_glass", "border"),
            "ApplePanel.TFrame": ("surface", "border"),
            "AppleFunctionPanel.TFrame": ("surface_glass", "border"),
            "AppleCard.TFrame": ("surface", "separator"),
            "AppleStatus.TFrame": ("surface_glass", "border"),
            "ApplePill.TFrame": ("accent_soft", "accent_border"),
            "AppleCountPill.TFrame": ("accent_soft", "accent_border"),
            "SegmentTrack.TFrame": ("surface_muted", "border"),
        }
        for style_name, (background_key, border_key) in native_surface_styles.items():
            style.configure(
                style_name,
                background=self.colors[background_key],
                bordercolor=self.colors[border_key],
                borderwidth=1,
                relief="solid",
            )
        style.configure("TPanedwindow", background=self.colors["app_bg"])
        style.configure(
            "Apple.TPanedwindow",
            background=self.colors["app_bg"],
            sashwidth=self.ui_px(14),
            sashpad=0,
            sashrelief="flat",
            borderwidth=0,
        )

        style.configure(
            "TLabel",
            background=self.colors["app_bg"],
            foreground=self.colors["text"],
        )
        style.configure(
            "Surface.TLabel",
            background=self.colors["surface"],
            foreground=self.colors["text"],
        )
        style.configure(
            "Header.TLabel",
            background=self.colors["surface_glass"],
            foreground=self.colors["text"],
        )
        style.configure(
            "HeaderTitle.TLabel",
            background=self.colors["surface_glass"],
            foreground=self.colors["text"],
            font=self.fonts["title"],
        )
        style.configure(
            "HeaderSubtitle.TLabel",
            background=self.colors["surface_glass"],
            foreground=self.colors["text_muted"],
            font=self.fonts["body"],
        )
        style.configure(
            "CardTitle.TLabel",
            background=self.colors["surface"],
            foreground=self.colors["text"],
            font=self.fonts["section"],
        )
        style.configure(
            "Pill.TLabel",
            background=self.colors["accent_soft"],
            foreground=self.colors["accent"],
            font=self.fonts["body_bold"],
        )
        style.configure(
            "PanelTitle.TLabel",
            background=self.colors["surface"],
            foreground=self.colors["text"],
            font=self.fonts["section"],
        )
        style.configure(
            "Muted.Surface.TLabel",
            background=self.colors["surface"],
            foreground=self.colors["text_muted"],
            font=self.fonts["body"],
        )
        style.configure(
            "Count.TLabel",
            background=self.colors["accent_soft"],
            foreground=self.colors["accent"],
            bordercolor="#C8E2FF",
            borderwidth=1,
            relief="solid",
            padding=(self.ui_px(11), self.ui_px(6)),
            font=self.fonts["body_bold"],
        )
        style.configure(
            "Status.TLabel",
            background=self.colors["surface_glass"],
            foreground=self.colors["text"],
            padding=(self.ui_px(8), 0),
            font=self.fonts["body"],
        )
        style.configure(
            "StatusTitle.TLabel",
            background=self.colors["surface_glass"],
            foreground=self.colors["text_muted"],
            font=self.fonts["body_bold"],
        )
        style.configure(
            "RecordTitle.TLabel",
            background=self.colors["surface"],
            foreground=self.colors["danger"],
            font=self.fonts["record_title"],
        )
        style.configure(
            "OverlayAccentTitle.TLabel",
            background=self.colors["surface"],
            foreground=self.colors["accent"],
            font=self.fonts["record_title"],
        )

        button_padding = (self.ui_px(12), self.ui_px(8))
        style.configure(
            "TButton",
            background=self.colors["surface_muted"],
            foreground=self.colors["text"],
            bordercolor=self.colors["border"],
            borderwidth=1,
            relief="flat",
            anchor="center",
            focusthickness=2,
            focuscolor=self.colors["accent"],
            padding=button_padding,
            font=self.fonts["body"],
        )
        style.map(
            "TButton",
            background=[
                ("disabled", self.colors["surface_glass"]),
                ("pressed", self.colors["surface_pressed"]),
                ("active", self.colors["surface_hover"]),
            ],
            bordercolor=[
                ("focus", self.colors["accent"]),
                ("active", "#C7C7CC"),
            ],
            foreground=[("disabled", self.colors["text_tertiary"])],
        )
        style.configure(
            "Accent.TButton",
            background=self.colors["accent"],
            foreground="#FFFFFF",
            bordercolor=self.colors["accent"],
            borderwidth=1,
            focuscolor="#8CC8FF",
            padding=button_padding,
            font=self.fonts["body_bold"],
        )
        style.map(
            "Accent.TButton",
            background=[
                ("disabled", "#9DC7F1"),
                ("pressed", self.colors["accent_pressed"]),
                ("active", self.colors["accent_hover"]),
            ],
            bordercolor=[
                ("focus", "#72B7FF"),
                ("active", self.colors["accent_hover"]),
            ],
            foreground=[("disabled", "#F5F8FC"), ("!disabled", "#FFFFFF")],
        )
        style.configure(
            "Danger.TButton",
            background=self.colors["danger_soft"],
            foreground=self.colors["danger"],
            bordercolor=self.colors["danger_border"],
            borderwidth=1,
            focuscolor="#FF8A96",
            padding=button_padding,
            font=self.fonts["body_bold"],
        )
        style.map(
            "Danger.TButton",
            background=[("pressed", "#FFD1D6"), ("active", "#FFE1E4")],
            bordercolor=[("focus", self.colors["danger"]), ("active", "#FFABB4")],
            foreground=[
                ("disabled", "#C99CA2"),
                ("active", self.colors["danger_hover"]),
            ],
        )

        style.configure(
            "Treeview",
            background=self.colors["surface"],
            fieldbackground=self.colors["surface"],
            foreground=self.colors["text"],
            bordercolor=self.colors["separator"],
            borderwidth=0,
            rowheight=self.ui_px(36),
            font=self.fonts["body"],
        )
        style.map(
            "Treeview",
            background=[("selected", self.colors["accent_soft"])],
            foreground=[("selected", self.colors["text"])],
        )
        style.configure(
            "Treeview.Heading",
            background="#F5F5F7",
            foreground="#3A3A3C",
            bordercolor=self.colors["separator"],
            relief="flat",
            padding=(self.ui_px(10), self.ui_px(8)),
            font=self.fonts["body_bold"],
        )
        style.map(
            "Treeview.Heading",
            background=[("active", self.colors["surface_muted"])],
        )

        style.configure(
            "TEntry",
            fieldbackground=self.colors["surface"],
            foreground=self.colors["text"],
            bordercolor=self.colors["border"],
            lightcolor=self.colors["border"],
            darkcolor=self.colors["border"],
            borderwidth=1,
            padding=(self.ui_px(9), self.ui_px(7)),
            font=self.fonts["body"],
        )
        style.map(
            "TEntry",
            bordercolor=[("focus", self.colors["accent"])],
            lightcolor=[("focus", self.colors["accent"])],
            darkcolor=[("focus", self.colors["accent"])],
        )
        style.configure(
            "TCombobox",
            fieldbackground=self.colors["surface"],
            foreground=self.colors["text"],
            bordercolor=self.colors["border"],
            lightcolor=self.colors["border"],
            darkcolor=self.colors["border"],
            arrowcolor=self.colors["text_muted"],
            borderwidth=1,
            padding=(self.ui_px(9), self.ui_px(7)),
            font=self.fonts["body"],
        )
        style.map(
            "TCombobox",
            fieldbackground=[
                ("readonly", self.colors["surface"]),
                ("focus", self.colors["surface"]),
            ],
            bordercolor=[("focus", self.colors["accent"]), ("active", "#C7C7CC")],
            lightcolor=[("focus", self.colors["accent"])],
            darkcolor=[("focus", self.colors["accent"])],
        )
        style.configure(
            "TCheckbutton",
            background=self.colors["surface"],
            foreground=self.colors["text"],
            font=self.fonts["body"],
            padding=(0, self.ui_px(2)),
        )
        style.map("TCheckbutton", background=[("active", self.colors["surface"])])

        style.configure(
            "TScrollbar",
            background="#C7C7CC",
            troughcolor=self.colors["surface"],
            bordercolor=self.colors["surface"],
            lightcolor="#C7C7CC",
            darkcolor="#C7C7CC",
            arrowcolor=self.colors["text_muted"],
        )
        style.map(
            "TScrollbar",
            background=[
                ("pressed", self.colors["text_tertiary"]),
                ("active", "#AEAEB2"),
            ],
            arrowcolor=[("active", self.colors["text"])],
        )
        style.configure(
            "Segment.TRadiobutton",
            background=self.colors["surface_muted"],
            foreground=self.colors["text_muted"],
            borderwidth=0,
            padding=(self.ui_px(12), self.ui_px(8)),
            anchor="center",
            font=self.fonts["body_bold"],
        )
        style.layout(
            "Segment.TRadiobutton",
            [
                (
                    "Radiobutton.padding",
                    {
                        "sticky": "nswe",
                        "children": [
                            ("Radiobutton.label", {"sticky": "nswe"}),
                        ],
                    },
                )
            ],
        )
        style.map(
            "Segment.TRadiobutton",
            background=[
                ("selected", self.colors["surface"]),
                ("active", self.colors["surface_hover"]),
            ],
            foreground=[
                ("selected", self.colors["text"]),
                ("active", self.colors["text"]),
            ],
        )
        style.configure(
            "Hidden.TNotebook",
            background=self.colors["surface_glass"],
            borderwidth=0,
            tabmargins=(0, 0, 0, 0),
        )
        style.layout("Hidden.TNotebook.Tab", [])

    def build_ui(self):
        root = ttk.Frame(
            self,
            padding=(self.ui_px(16), self.ui_px(14), self.ui_px(16), self.ui_px(12)),
            style="App.TFrame",
        )
        root.pack(fill="both", expand=True)
        root.rowconfigure(1, weight=1)
        root.columnconfigure(0, weight=1)

        top = ttk.Frame(
            root,
            style="AppleHeader.TFrame",
            padding=(self.ui_px(16), self.ui_px(11)),
        )
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)

        self._header_icon_photo = self.load_header_icon()
        if self._header_icon_photo is not None:
            ttk.Label(
                top,
                image=self._header_icon_photo,
                style="Header.TLabel",
            ).grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, self.ui_px(13)))

        title_group = ttk.Frame(top, style="Glass.TFrame")
        title_group.grid(row=0, column=1, rowspan=2, sticky="ew")
        ttk.Label(
            title_group,
            text="自动操作脚本工具",
            style="HeaderTitle.TLabel",
        ).pack(anchor="w")
        subtitle_text = "桌面动作录制、编辑与循环执行"
        if self.is_admin:
            subtitle_text += "（管理员权限）"
        ttk.Label(
            title_group,
            text=subtitle_text,
            style="HeaderSubtitle.TLabel",
        ).pack(anchor="w", pady=(self.ui_px(2), 0))

        cursor_pill = ttk.Frame(
            top,
            style="ApplePill.TFrame",
            padding=(self.ui_px(12), self.ui_px(6)),
        )
        cursor_pill.grid(
            row=0, column=2, rowspan=2, sticky="e", padx=(self.ui_px(16), 0)
        )
        ttk.Label(
            cursor_pill,
            textvariable=self.cursor_var,
            style="Pill.TLabel",
        ).pack()

        main = ttk.PanedWindow(root, orient="horizontal", style="Apple.TPanedwindow")
        main.grid(row=1, column=0, sticky="nsew", pady=(self.ui_px(12), self.ui_px(10)))
        self.main_paned = main

        left = ttk.Frame(
            main,
            style="ApplePanel.TFrame",
            padding=self.ui_px(8),
        )
        right = ttk.Frame(
            main,
            style="AppleFunctionPanel.TFrame",
            padding=self.ui_px(10),
            width=self.ui_px(410),
        )
        main.add(left, weight=1)
        main.add(right, weight=0)

        list_header = ttk.Frame(
            left,
            padding=(self.ui_px(10), self.ui_px(8), self.ui_px(10), self.ui_px(9)),
            style="Surface.TFrame",
        )
        list_header.pack(fill="x")
        ttk.Label(list_header, text="动作时间线", style="PanelTitle.TLabel").pack(
            side="left"
        )
        ttk.Label(
            list_header,
            text="双击可编辑动作 · 支持 Ctrl/Shift 多选",
            style="Muted.Surface.TLabel",
        ).pack(side="left", padx=(self.ui_px(10), 0))
        count_pill = ttk.Frame(
            list_header,
            style="AppleCountPill.TFrame",
            padding=(self.ui_px(10), self.ui_px(5)),
        )
        count_pill.pack(side="right")
        ttk.Label(
            count_pill,
            textvariable=self.record_count_var,
            style="Pill.TLabel",
        ).pack()

        tree_area = ttk.Frame(
            left, padding=(self.ui_px(10), 0, self.ui_px(10), 0), style="Surface.TFrame"
        )
        tree_area.pack(fill="both", expand=True)
        tree_area.rowconfigure(0, weight=1)
        tree_area.columnconfigure(0, weight=1)

        self.tree = ttk.Treeview(
            tree_area,
            columns=("step", "type", "params", "delay"),
            show="headings",
            selectmode="extended",
        )
        self.tree.heading("step", text="#")
        self.tree.heading("type", text="动作")
        self.tree.heading("params", text="参数")
        self.tree.heading("delay", text="前置等待")
        self.tree.column(
            "step",
            width=self.ui_px(48),
            minwidth=self.ui_px(44),
            anchor="center",
            stretch=False,
        )
        self.tree.column(
            "type",
            width=self.ui_px(104),
            minwidth=self.ui_px(88),
            anchor="center",
            stretch=False,
        )
        self.tree.column(
            "params",
            width=self.ui_px(400),
            minwidth=self.ui_px(200),
        )
        self.tree.column(
            "delay",
            width=self.ui_px(94),
            minwidth=self.ui_px(84),
            anchor="center",
            stretch=False,
        )
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.tree.bind("<Double-1>", lambda _event: self.edit_selected_action())
        self.tree.bind("<Delete>", lambda _event: self.delete_selected())

        vertical_scroll = ttk.Scrollbar(
            tree_area,
            orient="vertical",
            command=self.tree.yview,
        )
        horizontal_scroll = ttk.Scrollbar(
            tree_area,
            orient="horizontal",
            command=self.tree.xview,
        )
        vertical_scroll.grid(row=0, column=1, sticky="ns")
        horizontal_scroll.grid(row=1, column=0, sticky="ew")
        self.tree.configure(
            yscrollcommand=vertical_scroll.set, xscrollcommand=horizontal_scroll.set
        )

        list_actions = ttk.Frame(
            left,
            padding=(self.ui_px(10), self.ui_px(10), self.ui_px(10), self.ui_px(8)),
            style="Surface.TFrame",
        )
        list_actions.pack(fill="x")
        row = ttk.Frame(list_actions, style="Surface.TFrame")
        row.pack(fill="x")
        toolbar_buttons = [
            ("编辑", self.edit_selected_action, "TButton"),
            ("复制", self.duplicate_selected, "TButton"),
            ("上移", lambda: self.move_selected(-1), "TButton"),
            ("下移", lambda: self.move_selected(1), "TButton"),
            ("撤销", self.undo_actions, "TButton"),
            ("删除", self.delete_selected, "TButton"),
            ("清空", self.clear_actions, "Danger.TButton"),
        ]
        for column, (label, command, btn_style) in enumerate(toolbar_buttons):
            row.columnconfigure(column, weight=1)
            padx = (0, self.ui_px(4)) if column == 0 else (
                (self.ui_px(4), 0) if column == len(toolbar_buttons) - 1 else (self.ui_px(4), self.ui_px(4))
            )
            ttk.Button(row, text=label, command=command, style=btn_style).grid(
                row=0, column=column, sticky="ew", padx=padx
            )

        notebook = ttk.Notebook(right, style="Hidden.TNotebook")
        self.control_notebook = notebook

        self.control_segment_var = tk.IntVar(value=0)
        segment_bar = ttk.Frame(
            right,
            style="SegmentTrack.TFrame",
            padding=self.ui_px(3),
        )
        segment_bar.pack(fill="x", pady=(0, self.ui_px(10)))
        for column in range(3):
            segment_bar.columnconfigure(column, weight=1, uniform="control_tabs")
        for index, label in enumerate(("录制与执行", "添加与编辑", "脚本库")):
            ttk.Radiobutton(
                segment_bar,
                text=label,
                variable=self.control_segment_var,
                value=index,
                style="Segment.TRadiobutton",
                takefocus=True,
                command=lambda page=index: notebook.select(page),
            ).grid(
                row=0,
                column=index,
                sticky="ew",
                padx=(0, self.ui_px(2)) if index < 2 else 0,
            )

        notebook.pack(fill="both", expand=True)
        run_tab = ttk.Frame(notebook, padding=(4, 2, 4, 4), style="Function.TFrame")
        edit_tab = ttk.Frame(notebook, padding=(4, 2, 4, 4), style="Function.TFrame")
        file_tab = ttk.Frame(notebook, padding=(4, 2, 4, 4), style="Function.TFrame")
        notebook.add(run_tab, text="录制与执行")
        notebook.add(edit_tab, text="添加与编辑")
        notebook.add(file_tab, text="脚本库")

        def create_card(parent, title):
            card = ttk.Frame(
                parent,
                style="AppleCard.TFrame",
                padding=(
                    self.ui_px(14),
                    self.ui_px(12),
                    self.ui_px(14),
                    self.ui_px(14),
                ),
            )
            ttk.Label(card, text=title, style="CardTitle.TLabel").pack(
                anchor="w",
                pady=(0, self.ui_px(10)),
            )
            body = ttk.Frame(card, style="Surface.TFrame")
            body.pack(fill="both", expand=True)
            return card, body

        record_card, record_box = create_card(run_tab, "录制")
        record_card.pack(fill="x")
        record_box.columnconfigure(1, weight=1)
        record_box.columnconfigure(3, weight=1)
        ttk.Label(record_box, text="录制前等待", style="Surface.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Entry(record_box, textvariable=self.record_delay_var, width=7).grid(
            row=0, column=1, sticky="ew", padx=(self.ui_px(8), self.ui_px(10))
        )
        ttk.Checkbutton(
            record_box, text="同时录键盘/组合键", variable=self.record_keys_var
        ).grid(row=0, column=2, columnspan=2, sticky="w")
        ttk.Button(
            record_box,
            text="开始录制",
            command=self.start_recording_countdown,
            style="Accent.TButton",
        ).grid(
            row=1,
            column=0,
            columnspan=2,
            sticky="ew",
            pady=(self.ui_px(12), 0),
            padx=(0, self.ui_px(5)),
        )
        ttk.Button(
            record_box,
            text="停止录制 F8",
            command=self.stop_recording,
            style="Danger.TButton",
        ).grid(
            row=1,
            column=2,
            columnspan=2,
            sticky="ew",
            pady=(self.ui_px(12), 0),
            padx=(self.ui_px(5), 0),
        )
        ttk.Label(
            record_box,
            text="支持录制左/右/中键点击、拖拽及键盘组合键；点击悬浮窗不会被误录。",
            style="Muted.Surface.TLabel",
            wraplength=self.ui_px(340),
            justify="left",
        ).grid(row=2, column=0, columnspan=4, sticky="w", pady=(self.ui_px(10), 0))

        play_card, play_box = create_card(run_tab, "循环播放")
        play_card.pack(fill="x", pady=(self.ui_px(12), 0))
        play_box.columnconfigure(1, weight=1)
        play_box.columnconfigure(3, weight=1)
        ttk.Label(play_box, text="播放前等待", style="Surface.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Entry(play_box, textvariable=self.play_delay_var, width=7).grid(
            row=0, column=1, sticky="ew", padx=(self.ui_px(8), self.ui_px(10))
        )
        ttk.Label(play_box, text="循环(0=无限)", style="Surface.TLabel").grid(
            row=0, column=2, sticky="w"
        )
        ttk.Entry(play_box, textvariable=self.loop_count_var, width=7).grid(
            row=0, column=3, sticky="ew", padx=(self.ui_px(8), 0)
        )
        ttk.Label(play_box, text="每轮间隔", style="Surface.TLabel").grid(
            row=1, column=0, sticky="w", pady=(self.ui_px(10), 0)
        )
        ttk.Entry(play_box, textvariable=self.loop_interval_var, width=7).grid(
            row=1,
            column=1,
            sticky="ew",
            padx=(self.ui_px(8), self.ui_px(10)),
            pady=(self.ui_px(10), 0),
        )
        ttk.Label(play_box, text="播放速度", style="Surface.TLabel").grid(
            row=1, column=2, sticky="w", pady=(self.ui_px(10), 0)
        )
        ttk.Combobox(
            play_box,
            textvariable=self.speed_var,
            values=("0.5", "1.0", "2.0", "3.0"),
            width=7,
            state="readonly",
        ).grid(
            row=1,
            column=3,
            sticky="ew",
            padx=(self.ui_px(8), 0),
            pady=(self.ui_px(10), 0),
        )
        ttk.Button(
            play_box,
            text="播放全部",
            command=self.start_playback,
            style="Accent.TButton",
        ).grid(
            row=2,
            column=0,
            columnspan=2,
            sticky="ew",
            pady=(self.ui_px(14), 0),
            padx=(0, self.ui_px(5)),
        )
        ttk.Button(
            play_box,
            text="从选中处播放",
            command=self.start_playback_from_selected,
        ).grid(
            row=2,
            column=2,
            columnspan=2,
            sticky="ew",
            pady=(self.ui_px(14), 0),
            padx=(self.ui_px(5), 0),
        )
        ttk.Button(
            play_box, text="单步测试选中", command=self.run_selected_action
        ).grid(
            row=3,
            column=0,
            columnspan=2,
            sticky="ew",
            pady=(self.ui_px(8), 0),
            padx=(0, self.ui_px(5)),
        )
        ttk.Button(
            play_box,
            text="停止播放 F8",
            command=self.stop_playback,
            style="Danger.TButton",
        ).grid(
            row=3,
            column=2,
            columnspan=2,
            sticky="ew",
            pady=(self.ui_px(8), 0),
            padx=(self.ui_px(5), 0),
        )
        ttk.Checkbutton(
            play_box,
            text="播放时显示顶部穿透提示条（不挡点击）",
            variable=self.show_play_overlay_var,
        ).grid(row=4, column=0, columnspan=4, sticky="w", pady=(self.ui_px(10), 0))

        add_card, add_box = create_card(edit_tab, "添加动作（插入到选中项后）")
        add_card.pack(fill="x")
        add_box.columnconfigure(0, weight=1)
        add_box.columnconfigure(1, weight=1)
        buttons = [
            ("拾取坐标点击 (F7)", self.add_click_by_pick),
            ("点击 / 双击坐标", self.add_click_by_dialog),
            ("鼠标拖拽", self.add_drag),
            ("滚轮滚动", self.add_scroll),
            ("输入多行文字", self.add_text),
            ("快捷键", self.add_hotkey),
            ("等待延时", self.add_wait),
            ("单键按键", self.add_key_press),
        ]
        for index, (label, command) in enumerate(buttons):
            ttk.Button(add_box, text=label, command=command).grid(
                row=index // 2,
                column=index % 2,
                sticky="ew",
                padx=(0, self.ui_px(5)) if index % 2 == 0 else (self.ui_px(5), 0),
                pady=(0, self.ui_px(8)),
            )

        edit_card, edit_box = create_card(edit_tab, "编辑与批量调整")
        edit_card.pack(fill="x", pady=(self.ui_px(12), 0))
        edit_box.columnconfigure(0, weight=1)
        edit_box.columnconfigure(1, weight=1)
        ttk.Button(
            edit_box,
            text="编辑选中动作",
            command=self.edit_selected_action,
            style="Accent.TButton",
        ).grid(row=0, column=0, sticky="ew", padx=(0, self.ui_px(5)))
        ttk.Button(edit_box, text="仅改前置等待", command=self.edit_selected_delay).grid(
            row=0, column=1, sticky="ew", padx=(self.ui_px(5), 0)
        )
        ttk.Button(edit_box, text="批量设置等待", command=self.set_all_delays).grid(
            row=1,
            column=0,
            sticky="ew",
            padx=(0, self.ui_px(5)),
            pady=(self.ui_px(8), 0),
        )
        ttk.Button(
            edit_box, text="清零全部等待", command=lambda: self.set_all_delays(0)
        ).grid(
            row=1,
            column=1,
            sticky="ew",
            padx=(self.ui_px(5), 0),
            pady=(self.ui_px(8), 0),
        )

        file_card, file_box = create_card(file_tab, "脚本库")
        file_card.pack(fill="x")
        file_box.columnconfigure(0, weight=1)
        file_box.columnconfigure(1, weight=1)
        ttk.Label(
            file_box,
            text="当前脚本",
            style="Muted.Surface.TLabel",
        ).grid(row=0, column=0, columnspan=2, sticky="w")
        self.script_selector = ttk.Combobox(
            file_box,
            textvariable=self.script_name_var,
            state="readonly",
        )
        self.script_selector.grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(self.ui_px(6), self.ui_px(10))
        )
        self.script_selector.bind("<<ComboboxSelected>>", self.on_script_selected)
        ttk.Button(
            file_box,
            text="保存当前脚本",
            command=self.save_current_script,
            style="Accent.TButton",
        ).grid(row=2, column=0, sticky="ew", padx=(0, self.ui_px(5)))
        ttk.Button(file_box, text="新建空白脚本", command=self.create_script).grid(
            row=2, column=1, sticky="ew", padx=(self.ui_px(5), 0)
        )
        ttk.Button(file_box, text="另存并命名", command=self.save_as_named_script).grid(
            row=3,
            column=0,
            sticky="ew",
            padx=(0, self.ui_px(5)),
            pady=(self.ui_px(8), 0),
        )
        ttk.Button(file_box, text="重命名", command=self.rename_current_script).grid(
            row=3,
            column=1,
            sticky="ew",
            padx=(self.ui_px(5), 0),
            pady=(self.ui_px(8), 0),
        )
        ttk.Button(file_box, text="导入 JSON", command=self.import_script_file).grid(
            row=4,
            column=0,
            sticky="ew",
            padx=(0, self.ui_px(5)),
            pady=(self.ui_px(8), 0),
        )
        ttk.Button(file_box, text="导出 JSON", command=self.export_script_file).grid(
            row=4,
            column=1,
            sticky="ew",
            padx=(self.ui_px(5), 0),
            pady=(self.ui_px(8), 0),
        )
        ttk.Button(
            file_box,
            text="删除当前脚本",
            command=self.delete_current_script,
            style="Danger.TButton",
        ).grid(row=5, column=0, columnspan=2, sticky="ew", pady=(self.ui_px(8), 0))
        ttk.Label(
            file_box,
            text="切换时会自动保存；删除最后一个脚本后会建立新的空白默认脚本。",
            style="Muted.Surface.TLabel",
            wraplength=self.ui_px(330),
            justify="left",
        ).grid(row=6, column=0, columnspan=2, sticky="w", pady=(self.ui_px(10), 0))

        usage_card, usage_box = create_card(file_tab, "使用提示")
        usage_card.pack(fill="x", pady=(self.ui_px(12), 0))
        admin_hint = (
            "当前已具备管理员权限，可操作提权窗口。"
            if self.is_admin
            else "如果目标软件是以管理员权限运行的，请右键以管理员身份运行本工具，否则点击/按键会被系统拦截。"
        )
        ttk.Label(
            usage_box,
            text=(
                "· 倒计时、录制、播放期间均可随时按 F8 立即停止。\n"
                "· 拾取坐标时按 F7 锁定当前位置，不误触目标按钮。\n"
                "· Ctrl+Z / Ctrl+Y 可撤销或重做动作编辑。\n"
                f"· {admin_hint}"
            ),
            style="Muted.Surface.TLabel",
            wraplength=self.ui_px(340),
            justify="left",
        ).pack(anchor="w")

        status_frame = ttk.Frame(
            root,
            padding=(self.ui_px(14), self.ui_px(8)),
            style="AppleStatus.TFrame",
        )
        status_frame.grid(row=2, column=0, sticky="ew")
        status_dot_size = self.ui_px(10)
        status_dot = tk.Canvas(
            status_frame,
            width=status_dot_size,
            height=status_dot_size,
            background=self.colors["surface_glass"],
            highlightthickness=0,
            borderwidth=0,
        )
        status_dot.create_oval(
            1,
            1,
            status_dot_size - 1,
            status_dot_size - 1,
            fill=self.colors["success"],
            outline="",
        )
        status_dot.pack(side="left", padx=(0, self.ui_px(8)))
        ttk.Label(status_frame, text="状态", style="StatusTitle.TLabel").pack(side="left")
        ttk.Label(
            status_frame, textvariable=self.status_var, style="Status.TLabel"
        ).pack(side="left", fill="x", expand=True)
        self.after_idle(self.set_initial_pane_position)

    def bind_shortcuts(self):
        self.bind_all("<Control-z>", self._on_ctrl_z)
        self.bind_all("<Control-Z>", self._on_ctrl_z)
        self.bind_all("<Control-y>", self._on_ctrl_y)
        self.bind_all("<Control-Y>", self._on_ctrl_y)

    def _is_text_input_focused(self):
        widget = self.focus_get()
        if widget is None:
            return False
        return widget.winfo_class() in ("Entry", "TEntry", "Text", "TCombobox")

    def _on_ctrl_z(self, _event=None):
        if self._is_text_input_focused() or self.is_busy():
            return None
        self.undo_actions()
        return "break"

    def _on_ctrl_y(self, _event=None):
        if self._is_text_input_focused() or self.is_busy():
            return None
        self.redo_actions()
        return "break"

    def is_busy(self):
        return bool(self.recording or self.playing or self.counting_down or self.picking)

    def set_initial_pane_position(self):
        self.update_idletasks()
        total_width = self.main_paned.winfo_width()
        if total_width <= 1:
            return
        right_width = max(
            self.ui_px(350),
            min(self.ui_px(420), int(total_width * 0.37)),
        )
        try:
            self.main_paned.sashpos(0, max(self.ui_px(360), total_width - right_width))
        except tk.TclError:
            pass

    def poll_cursor(self):
        self._cursor_poll_id = None
        if not self.winfo_exists():
            return
        try:
            x, y = get_cursor_pos()
            self.cursor_var.set(f"当前鼠标位置：{x}, {y}")
        except Exception:
            pass
        self._cursor_poll_id = self.after(200, self.poll_cursor)

    def poll_recording(self):
        self._record_poll_id = None
        if not self.winfo_exists():
            return
        f8_down = is_key_down(VK_F8)
        if f8_down and not self.f8_was_down:
            if self.recording:
                self.stop_recording()
            elif self.playing or self.counting_down or self.picking:
                self.stop_playback()
        self.f8_was_down = f8_down

        if self.recording:
            self.capture_mouse_changes()
            if self.record_keys_var.get():
                self.capture_key_changes()
            self.update_record_count()

        self._record_poll_id = self.after(20, self.poll_recording)

    def destroy(self):
        for attr in ("_cursor_poll_id", "_record_poll_id"):
            job_id = getattr(self, attr, None)
            if job_id is not None:
                try:
                    self.after_cancel(job_id)
                except tk.TclError:
                    pass
                setattr(self, attr, None)
        super().destroy()

    def set_status(self, text):
        self.status_var.set(text)
        try:
            self.update_idletasks()
        except tk.TclError:
            pass

    # --- Unified Overlay HUD ---

    def _overlay_anchor_positions(self, width, height):
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        margin = self.ui_px(14)
        taskbar_pad = self.ui_px(60)
        return (
            (max(margin, (screen_w - width) // 2), margin),
            (max(margin, screen_w - width - margin), margin),
            (max(margin, screen_w - width - margin), max(margin, screen_h - height - taskbar_pad)),
            (max(margin, (screen_w - width) // 2), max(margin, screen_h - height - taskbar_pad)),
            (margin, max(margin, screen_h - height - taskbar_pad)),
        )

    def _position_overlay(self, anchor="top_center"):
        if not (self.overlay_window and self.overlay_window.winfo_exists()):
            return
        overlay = self.overlay_window
        overlay.update_idletasks()
        width = overlay.winfo_reqwidth()
        height = overlay.winfo_reqheight()
        positions = self._overlay_anchor_positions(width, height)
        if anchor == "bottom_right":
            pos_x, pos_y = positions[2]
        elif anchor == "top_right":
            pos_x, pos_y = positions[1]
        else:
            pos_x, pos_y = positions[0]
        overlay.geometry(f"{width}x{height}+{pos_x}+{pos_y}")

    def dodge_overlay_from_point(self, script_x, script_y):
        """Move click-through HUD away if a target/cursor point is near it."""
        if not (
            self.overlay_window
            and self.overlay_window.winfo_exists()
            and self.overlay_click_through
        ):
            return
        try:
            overlay = self.overlay_window
            phys_x = win32_muldiv(int(script_x), self.window_dpi, 96)
            phys_y = win32_muldiv(int(script_y), self.window_dpi, 96)
            ox = overlay.winfo_rootx()
            oy = overlay.winfo_rooty()
            ow = max(overlay.winfo_width(), overlay.winfo_reqwidth())
            oh = max(overlay.winfo_height(), overlay.winfo_reqheight())
            pad = self.ui_px(36)
            if (ox - pad) <= phys_x <= (ox + ow + pad) and (oy - pad) <= phys_y <= (oy + oh + pad):
                candidates = self._overlay_anchor_positions(ow, oh)
                best_x, best_y = max(
                    candidates,
                    key=lambda pos: (pos[0] + ow / 2 - phys_x) ** 2 + (pos[1] + oh / 2 - phys_y) ** 2,
                )
                overlay.geometry(f"{ow}x{oh}+{best_x}+{best_y}")
                overlay.update_idletasks()
        except Exception:
            pass

    def dodge_overlay_from_action(self, action):
        if not isinstance(action, dict):
            return
        if action.get("x") is not None and action.get("y") is not None:
            self.dodge_overlay_from_point(action["x"], action["y"])

    def show_overlay_window(
        self,
        title,
        badge,
        hint="",
        button_text="停止 F8",
        cancel_callback=None,
        danger=True,
        click_through=False,
    ):
        self.overlay_title_var.set(title)
        self.overlay_badge_var.set(badge)
        self.overlay_hint_var.set(hint)
        self.overlay_cancel_callback = cancel_callback or self.stop_playback

        # Recreate overlay cleanly if switching between click-through pill and interactive bar
        if (
            self.overlay_window
            and self.overlay_window.winfo_exists()
            and self.overlay_click_through != bool(click_through)
        ):
            self.hide_overlay_window()

        if self.overlay_window and self.overlay_window.winfo_exists():
            if click_through:
                dot_color = self.colors["danger"] if danger else self.colors["accent"]
                if getattr(self, "overlay_dot_canvas", None) is not None:
                    self.overlay_dot_canvas.itemconfigure(
                        self.overlay_dot_item, fill=dot_color
                    )
                self.overlay_window.update_idletasks()
            else:
                self.overlay_window.title(title)
                self.overlay_title_label.configure(
                    style="RecordTitle.TLabel" if danger else "OverlayAccentTitle.TLabel"
                )
                if self.overlay_button is not None:
                    self.overlay_button.configure(
                        text=button_text,
                        command=self.overlay_cancel_callback,
                        style="Danger.TButton" if danger else "TButton",
                    )
                self.overlay_window.deiconify()
                self.overlay_window.lift()
                self.overlay_window.update_idletasks()
            return

        overlay = tk.Toplevel(self)
        self.overlay_window = overlay
        self.record_window = overlay
        self.overlay_click_through = bool(click_through)
        self.overlay_dot_canvas = None
        self.overlay_dot_item = None
        self.overlay_button = None

        if click_through:
            # Slim, frameless, semi-transparent, 100% click-through & non-focus-stealing HUD pill
            overlay.overrideredirect(True)
            overlay.attributes("-topmost", True)
            try:
                overlay.attributes("-alpha", 0.88)
            except tk.TclError:
                pass
            bg_color = "#1F2430"
            border_color = "#3A4254"
            overlay.configure(background=border_color)

            pill = tk.Frame(
                overlay,
                background=bg_color,
                padx=self.ui_px(12),
                pady=self.ui_px(7),
            )
            pill.pack(fill="both", expand=True, padx=1, pady=1)

            dot_size = self.ui_px(9)
            dot_color = self.colors["danger"] if danger else self.colors["accent"]
            dot_canvas = tk.Canvas(
                pill,
                width=dot_size,
                height=dot_size,
                background=bg_color,
                highlightthickness=0,
                borderwidth=0,
            )
            dot_item = dot_canvas.create_oval(
                1, 1, dot_size - 1, dot_size - 1, fill=dot_color, outline=""
            )
            dot_canvas.pack(side="left", padx=(0, self.ui_px(8)))
            self.overlay_dot_canvas = dot_canvas
            self.overlay_dot_item = dot_item

            tk.Label(
                pill,
                textvariable=self.overlay_title_var,
                background=bg_color,
                foreground="#FFFFFF",
                font=self.fonts["body_bold"],
            ).pack(side="left")
            tk.Label(
                pill,
                text="·",
                background=bg_color,
                foreground="#8E96A8",
                font=self.fonts["body_bold"],
            ).pack(side="left", padx=self.ui_px(6))
            tk.Label(
                pill,
                textvariable=self.overlay_badge_var,
                background=bg_color,
                foreground="#9AD0FF",
                font=self.fonts["body_bold"],
            ).pack(side="left")
            tk.Label(
                pill,
                textvariable=self.overlay_hint_var,
                background=bg_color,
                foreground="#C8CEDB",
                font=self.fonts["body"],
            ).pack(side="left", padx=(self.ui_px(10), 0))

            self._position_overlay(anchor="top_center")
            overlay.update()
            hwnd = user32.GetAncestor(overlay.winfo_id(), GA_ROOT) or overlay.winfo_id()
            make_window_click_through(hwnd)
            return

        # Interactive compact bar for active recording (placed bottom-right away from WeChat sidebar)
        overlay.title(title)
        overlay.resizable(False, False)
        overlay.configure(background=self.colors["app_bg"])
        overlay.attributes("-topmost", True)
        overlay.attributes("-toolwindow", True)
        overlay.protocol("WM_DELETE_WINDOW", lambda: self._invoke_overlay_cancel())

        frame = ttk.Frame(
            overlay,
            padding=(self.ui_px(12), self.ui_px(10)),
            style="Surface.TFrame",
        )
        frame.pack(fill="both", expand=True)

        top_row = ttk.Frame(frame, style="Surface.TFrame")
        top_row.pack(fill="x")
        self.overlay_title_label = ttk.Label(
            top_row,
            textvariable=self.overlay_title_var,
            style="RecordTitle.TLabel" if danger else "OverlayAccentTitle.TLabel",
        )
        self.overlay_title_label.pack(side="left")
        ttk.Label(
            top_row,
            textvariable=self.overlay_badge_var,
            style="Count.TLabel",
        ).pack(side="right", padx=(self.ui_px(10), 0))

        ttk.Label(
            frame,
            textvariable=self.overlay_hint_var,
            style="Muted.Surface.TLabel",
            wraplength=self.ui_px(270),
            justify="left",
        ).pack(anchor="w", pady=(self.ui_px(8), self.ui_px(8)))

        self.overlay_button = ttk.Button(
            frame,
            text=button_text,
            command=self.overlay_cancel_callback,
            style="Danger.TButton" if danger else "TButton",
        )
        self.overlay_button.pack(fill="x")

        self._position_overlay(anchor="bottom_right")

    def _invoke_overlay_cancel(self):
        if callable(self.overlay_cancel_callback):
            self.overlay_cancel_callback()

    def update_overlay_window(self, badge=None, hint=None, title=None):
        if title is not None:
            self.overlay_title_var.set(title)
        if badge is not None:
            self.overlay_badge_var.set(badge)
        if hint is not None:
            self.overlay_hint_var.set(hint)
        if self.overlay_window and self.overlay_window.winfo_exists():
            try:
                self.overlay_window.update_idletasks()
                if self.overlay_click_through:
                    req_w = self.overlay_window.winfo_reqwidth()
                    req_h = self.overlay_window.winfo_reqheight()
                    cur_x = self.overlay_window.winfo_rootx()
                    cur_y = self.overlay_window.winfo_rooty()
                    screen_w = self.winfo_screenwidth()
                    margin = self.ui_px(14)
                    clamped_x = max(margin, min(cur_x, screen_w - req_w - margin))
                    self.overlay_window.geometry(f"{req_w}x{req_h}+{clamped_x}+{cur_y}")
            except tk.TclError:
                pass

    def hide_overlay_window(self):
        if self.overlay_window and self.overlay_window.winfo_exists():
            try:
                self.overlay_window.destroy()
            except tk.TclError:
                pass
        self.overlay_window = None
        self.record_window = None
        self.overlay_click_through = False
        self.overlay_dot_canvas = None
        self.overlay_dot_item = None
        self.overlay_button = None
        self.overlay_cancel_callback = None

    def is_cursor_over_overlay(self, x, y):
        if not (self.overlay_window and self.overlay_window.winfo_exists()):
            return False
        try:
            child_hwnd = self.overlay_window.winfo_id()
            root_hwnd = user32.GetAncestor(child_hwnd, GA_ROOT) or child_hwnd
            rect = ctypes.wintypes.RECT()
            with legacy_v1_dpi_context() as virtualized:
                if user32.GetWindowRect(root_hwnd, ctypes.byref(rect)):
                    left, top, right, bottom = (
                        rect.left,
                        rect.top,
                        rect.right,
                        rect.bottom,
                    )
                    if PROCESS_DPI_AWARE and not virtualized:
                        left = win32_muldiv(left, 96, SYSTEM_DPI)
                        top = win32_muldiv(top, 96, SYSTEM_DPI)
                        right = win32_muldiv(right, 96, SYSTEM_DPI)
                        bottom = win32_muldiv(bottom, 96, SYSTEM_DPI)
                    if left <= x <= right and top <= y <= bottom:
                        return True
            raw_point = ctypes.wintypes.POINT()
            if user32.GetCursorPos(ctypes.byref(raw_point)):
                hit_hwnd = user32.WindowFromPoint(raw_point)
                if hit_hwnd:
                    hit_root = user32.GetAncestor(hit_hwnd, GA_ROOT) or hit_hwnd
                    if hit_root == root_hwnd:
                        return True
        except Exception:
            pass
        return False

    # --- Recording ---

    def start_recording_countdown(self):
        if self.is_busy():
            self.set_status("当前正在执行其他任务，请先按 F8 停止")
            return
        try:
            delay = parse_strict_float(
                self.record_delay_var.get(), "录制前等待", min_value=0.0
            )
        except ValueError as exc:
            messagebox.showwarning("参数有误", str(exc), parent=self)
            return

        if self.actions:
            choice = messagebox.askyesnocancel(
                "已有动作",
                f"当前脚本已有 {len(self.actions)} 个动作。\n\n"
                "· 选“是”：清空现有动作，重新录制\n"
                "· 选“否”：保留现有动作，新录制追加到末尾\n"
                "· 选“取消”：暂不录制",
                parent=self,
            )
            if choice is None:
                return
            self.push_undo_state()
            if choice:
                self.actions = []
                self.refresh_tree()
                self.safe_auto_save()
        else:
            self.push_undo_state()

        self.save_settings()
        self.stop_requested = False
        self.counting_down = "record"
        self.withdraw()
        self.after(60, lambda: self.begin_recording_after_delay(delay))

    def begin_recording_after_delay(self, delay):
        try:
            if delay > 0:
                self.show_overlay_window(
                    title="准备录制",
                    badge=f"{delay:.1f} 秒后开始",
                    hint="切到目标窗口 · 按 F8 取消",
                    cancel_callback=self.stop_playback,
                    danger=False,
                    click_through=True,
                )
                self.wait_with_status(
                    delay,
                    "请切到目标窗口，{remain} 秒后开始录制",
                    overlay_template="{remain} 秒后开始",
                )
            if self.stop_requested:
                self.counting_down = False
                self.stop_requested = False
                self.hide_overlay_window()
                if self.winfo_exists():
                    self.deiconify()
                self.set_status("已取消录制")
                return

            self.counting_down = False
            self.recording = True
            self.last_record_time = time.time()
            self.mouse_states = {
                VK_LBUTTON: is_key_down(VK_LBUTTON),
                VK_RBUTTON: is_key_down(VK_RBUTTON),
                VK_MBUTTON: is_key_down(VK_MBUTTON),
            }
            self.mouse_down_info = {}
            self.ignored_mouse_buttons = set()
            self.key_states = {vk: is_key_down(vk) for vk in self.recordable_keys()}
            self.modifier_used_in_combo = set()
            self.show_overlay_window(
                title="正在录制",
                badge=f"{len(self.actions)} 个动作",
                hint="按 F8 或点下方按钮停止（点此窗不会误录）",
                button_text="停止录制并保存 F8",
                cancel_callback=self.stop_recording,
                danger=True,
                click_through=False,
            )
            self.set_status("正在录制：按 F8 停止。")
        except Exception as exc:
            self.counting_down = False
            self.recording = False
            self.stop_requested = False
            self.hide_overlay_window()
            if self.winfo_exists():
                self.deiconify()
                self.set_status(f"录制启动失败：{exc}")
                messagebox.showerror("录制失败", str(exc), parent=self)

    def stop_recording(self):
        if not self.recording:
            return
        self.recording = False
        self.ignored_mouse_buttons.clear()
        self.mouse_down_info.clear()
        self.modifier_used_in_combo.clear()
        self.hide_overlay_window()
        if self.winfo_exists():
            self.deiconify()
            self.refresh_tree()
            self.safe_auto_save()
            self.set_status(f"录制完成，共 {len(self.actions)} 个动作，已自动保存")

    def capture_mouse_changes(self):
        mapping = {
            VK_LBUTTON: "左键",
            VK_RBUTTON: "右键",
            VK_MBUTTON: "中键",
        }

        for vk, button in mapping.items():
            down = is_key_down(vk)
            if down != self.mouse_states[vk]:
                try:
                    x, y = get_cursor_pos()
                except OSError:
                    self.mouse_states[vk] = down
                    continue

                if down:
                    if self.is_cursor_over_overlay(x, y):
                        self.ignored_mouse_buttons.add(vk)
                    else:
                        self.ignored_mouse_buttons.discard(vk)
                        self.mouse_down_info[vk] = (x, y)
                else:
                    if vk in self.ignored_mouse_buttons:
                        self.ignored_mouse_buttons.discard(vk)
                        self.mouse_down_info.pop(vk, None)
                    else:
                        start_x, start_y = self.mouse_down_info.pop(vk, (x, y))
                        if self.is_cursor_over_overlay(start_x, start_y):
                            self.mouse_states[vk] = down
                            continue
                        distance = abs(x - start_x) + abs(y - start_y)
                        if distance >= DRAG_THRESHOLD_PX:
                            self.add_recorded_action(
                                {
                                    "type": "drag",
                                    "button": button,
                                    "x": start_x,
                                    "y": start_y,
                                    "end_x": x,
                                    "end_y": y,
                                }
                            )
                        else:
                            self.add_recorded_action(
                                {
                                    "type": "click",
                                    "button": button,
                                    "x": start_x,
                                    "y": start_y,
                                }
                            )
                self.mouse_states[vk] = down

    def capture_key_changes(self):
        for vk in self.recordable_keys():
            down = is_key_down(vk)
            previous = self.key_states.get(vk, False)
            if down == previous:
                continue
            self.key_states[vk] = down
            if vk in MODIFIER_VKS:
                if down:
                    self.modifier_used_in_combo.discard(vk)
                else:
                    if vk not in self.modifier_used_in_combo:
                        self.add_recorded_action({"type": "key_press", "vk": vk})
                    self.modifier_used_in_combo.discard(vk)
            elif down:
                active_modifiers = [
                    mod for mod in MODIFIER_VKS if self.key_states.get(mod, False)
                ]
                if active_modifiers:
                    for mod in active_modifiers:
                        self.modifier_used_in_combo.add(mod)
                    combo_parts = [key_name(mod) for mod in active_modifiers]
                    combo_parts.append(key_name(vk))
                    self.add_recorded_action(
                        {"type": "hotkey", "keys": "+".join(combo_parts)}
                    )
                else:
                    self.add_recorded_action({"type": "key_press", "vk": vk})

    def recordable_keys(self):
        blocked = {
            VK_LBUTTON,
            VK_RBUTTON,
            VK_MBUTTON,
            VK_XBUTTON1,
            VK_XBUTTON2,
            VK_F8,
        } | DUPLICATE_MODIFIER_VKS
        return [vk for vk in range(8, 255) if vk not in blocked]

    def add_recorded_action(self, action):
        now = time.time()
        delay = (
            0.0 if self.last_record_time is None else max(0.0, now - self.last_record_time)
        )
        action["delay"] = round(delay, 3)
        self.last_record_time = now
        self.actions.append(action)
        self.update_record_count()
        if self.recording:
            self.update_overlay_window(badge=f"{len(self.actions)} 个动作")
        if len(self.actions) % 5 == 0:
            self.safe_auto_save()

    def update_record_count(self):
        self.record_count_var.set(f"脚本动作：{len(self.actions)}")

    # --- Coordinate Picker ---

    def pick_screen_coordinate(self, restore_main=True):
        if self.recording or self.playing or self.picking:
            return None
        self.picking = True
        self.counting_down = "pick"
        self.stop_requested = False
        if restore_main:
            self.withdraw()
        picked = None
        try:
            f7_was_down = is_key_down(VK_F7)
            esc_was_down = is_key_down(VK_ESCAPE)
            x, y = get_cursor_pos()
            self.show_overlay_window(
                title="拾取坐标",
                badge=f"X={x}, Y={y}",
                hint="移到目标按 F7 确认 · F8/Esc 取消",
                cancel_callback=self.stop_playback,
                danger=False,
                click_through=True,
            )
            while not self.stop_requested:
                x, y = get_cursor_pos()
                self.update_overlay_window(badge=f"X={x}, Y={y}")
                self.dodge_overlay_from_point(x, y)
                f7_down = is_key_down(VK_F7)
                esc_down = is_key_down(VK_ESCAPE)
                if f7_down and not f7_was_down:
                    picked = (x, y)
                    break
                if esc_down and not esc_was_down:
                    break
                f7_was_down = f7_down
                esc_was_down = esc_down
                self.update()
                time.sleep(0.025)
        except Exception as exc:
            self.set_status(f"拾取坐标失败：{exc}")
        finally:
            self.picking = False
            self.counting_down = False
            self.stop_requested = False
            self.hide_overlay_window()
            if restore_main and self.winfo_exists():
                self.deiconify()
                self.lift()
        return picked

    # --- Undo / Redo & Action Editing ---

    def push_undo_state(self):
        snapshot = copy.deepcopy(self.actions)
        if self.undo_stack and self.undo_stack[-1] == snapshot:
            return
        self.undo_stack.append(snapshot)
        if len(self.undo_stack) > MAX_UNDO_HISTORY:
            self.undo_stack.pop(0)
        self.redo_stack.clear()

    def clear_undo_history(self):
        self.undo_stack.clear()
        self.redo_stack.clear()

    def undo_actions(self):
        if self.is_busy():
            return
        if not self.undo_stack:
            self.set_status("没有可撤销的操作")
            return
        self.redo_stack.append(copy.deepcopy(self.actions))
        self.actions = self.undo_stack.pop()
        self.refresh_tree()
        self.safe_auto_save()
        self.set_status("已撤销上一步编辑")

    def redo_actions(self):
        if self.is_busy():
            return
        if not self.redo_stack:
            self.set_status("没有可重做的操作")
            return
        self.undo_stack.append(copy.deepcopy(self.actions))
        self.actions = self.redo_stack.pop()
        self.refresh_tree()
        self.safe_auto_save()
        self.set_status("已重做编辑")

    def add_action(self, action):
        action.setdefault("delay", 0.2)
        self.push_undo_state()
        selected = self.selected_indices()
        if selected:
            insert_index = selected[-1] + 1
            self.actions.insert(insert_index, action)
        else:
            insert_index = len(self.actions)
            self.actions.append(action)
        self.refresh_tree()
        self.select_indices([insert_index])
        self.safe_auto_save()

    def open_action_dialog(self, action, title):
        dialog = ActionEditDialog(self, action=action, title=title)
        self.wait_window(dialog)
        return dialog.result

    def add_click_by_pick(self):
        if self.is_busy():
            return
        picked = self.pick_screen_coordinate(restore_main=True)
        if picked is None:
            self.set_status("已取消拾取坐标")
            return
        x, y = picked
        self.add_action(
            {"type": "click", "button": "左键", "x": x, "y": y, "delay": 0.2}
        )
        self.set_status(f"已添加点击动作：左键 ({x}, {y})")

    def add_click_by_dialog(self):
        if self.is_busy():
            return
        try:
            x, y = get_cursor_pos()
        except OSError:
            x, y = 0, 0
        action = self.open_action_dialog(
            {"type": "click", "button": "左键", "x": x, "y": y, "delay": 0.2},
            "添加点击 / 双击动作",
        )
        if action:
            self.add_action(action)
            self.set_status(f"已添加{self.action_title(action)}动作")

    def add_drag(self):
        if self.is_busy():
            return
        action = self.open_action_dialog(
            {
                "type": "drag",
                "button": "左键",
                "x": 0,
                "y": 0,
                "end_x": 200,
                "end_y": 200,
                "delay": 0.2,
            },
            "添加拖拽动作",
        )
        if action:
            self.add_action(action)
            self.set_status("已添加鼠标拖拽动作")

    def add_wait(self):
        if self.is_busy():
            return
        action = self.open_action_dialog(
            {"type": "wait", "seconds": 1.0, "delay": 0.0},
            "添加等待动作",
        )
        if action:
            self.add_action(action)
            self.set_status(f"已添加等待 {action['seconds']} 秒")

    def add_scroll(self):
        if self.is_busy():
            return
        action = self.open_action_dialog(
            {"type": "scroll", "amount": -5, "delay": 0.2},
            "添加滚轮动作",
        )
        if action:
            self.add_action(action)
            self.set_status(f"已添加滚轮滚动 {action['amount']} 格")

    def add_text(self):
        if self.is_busy():
            return
        action = self.open_action_dialog(
            {"type": "text", "text": "", "delay": 0.2},
            "添加输入文字",
        )
        if action:
            self.add_action(action)
            self.set_status("已添加输入文字动作")

    def add_hotkey(self):
        if self.is_busy():
            return
        action = self.open_action_dialog(
            {"type": "hotkey", "keys": "Ctrl+V", "delay": 0.2},
            "添加快捷键",
        )
        if action:
            self.add_action(action)
            self.set_status(f"已添加快捷键 {action['keys']}")

    def add_key_press(self):
        if self.is_busy():
            return
        action = self.open_action_dialog(
            {"type": "key_press", "vk": VK_RETURN, "delay": 0.2},
            "添加单键按键",
        )
        if action:
            self.add_action(action)
            self.set_status(f"已添加按键 {key_name(action['vk'])}")

    def edit_selected_action(self):
        if self.is_busy():
            return
        index = self.selected_index()
        if index is None:
            messagebox.showwarning("没有选中动作", "请先在左侧选中一个动作。", parent=self)
            return
        updated = self.open_action_dialog(
            self.actions[index],
            f"编辑第 {index + 1} 步（{self.action_title(self.actions[index])}）",
        )
        if updated is None:
            return
        self.push_undo_state()
        self.actions[index] = updated
        self.refresh_tree()
        self.select_indices([index])
        self.safe_auto_save()
        self.set_status(f"已更新第 {index + 1} 个动作")

    def refresh_tree(self):
        self.tree.delete(*self.tree.get_children())
        for index, action in enumerate(self.actions, start=1):
            self.tree.insert(
                "",
                "end",
                iid=str(index - 1),
                values=(
                    index,
                    self.action_title(action),
                    self.action_params(action),
                    format_seconds(action.get("delay", 0)),
                ),
            )
        self.update_record_count()

    def action_title(self, action):
        names = {
            "click": "点击",
            "double_click": "双击",
            "drag": "拖拽",
            "mouse_down": "鼠标按下",
            "mouse_up": "鼠标松开",
            "scroll": "滚轮",
            "wait": "等待",
            "text": "输入文字",
            "hotkey": "快捷键",
            "key_down": "按键按下",
            "key_up": "按键松开",
            "key_press": "按键",
        }
        return names.get(action.get("type"), action.get("type", "动作"))

    def action_params(self, action):
        kind = action.get("type")
        if kind in ("click", "double_click", "mouse_down", "mouse_up"):
            return f"{action.get('button', '左键')}，坐标 {action.get('x')}, {action.get('y')}"
        if kind == "drag":
            return (
                f"{action.get('button', '左键')}，"
                f"({action.get('x')}, {action.get('y')}) → "
                f"({action.get('end_x')}, {action.get('end_y')})"
            )
        if kind == "scroll":
            detail = f"{action.get('amount')} 格"
            if action.get("x") is not None and action.get("y") is not None:
                detail += f"，坐标 {action.get('x')}, {action.get('y')}"
            return detail
        if kind == "wait":
            return f"{action.get('seconds')} 秒"
        if kind == "text":
            text = str(action.get("text", "")).replace("\r\n", "\n").replace("\n", " ↵ ")
            return text if len(text) <= 48 else text[:48] + "..."
        if kind == "hotkey":
            return action.get("keys", "")
        if kind in ("key_down", "key_up", "key_press"):
            return key_name(action.get("vk", 0))
        return json.dumps(action, ensure_ascii=False)

    def selected_indices(self):
        return sorted(int(item) for item in self.tree.selection())

    def selected_index(self):
        indices = self.selected_indices()
        return indices[0] if indices else None

    def select_indices(self, indices):
        valid = [str(i) for i in indices if 0 <= i < len(self.actions)]
        if valid:
            self.tree.selection_set(valid)
            self.tree.focus(valid[0])
            self.tree.see(valid[0])

    def duplicate_selected(self):
        if self.is_busy():
            return
        indices = self.selected_indices()
        if not indices:
            messagebox.showwarning("没有选中动作", "请先在左侧选中要复制的动作。", parent=self)
            return
        self.push_undo_state()
        clones = [copy.deepcopy(self.actions[i]) for i in indices]
        insert_at = indices[-1] + 1
        for offset, clone in enumerate(clones):
            self.actions.insert(insert_at + offset, clone)
        self.refresh_tree()
        self.select_indices(list(range(insert_at, insert_at + len(clones))))
        self.safe_auto_save()
        self.set_status(f"已复制 {len(clones)} 个动作")

    def delete_selected(self):
        if self.is_busy():
            return
        indices = self.selected_indices()
        if not indices:
            return
        self.push_undo_state()
        for index in reversed(indices):
            del self.actions[index]
        self.refresh_tree()
        if self.actions:
            next_index = min(indices[0], len(self.actions) - 1)
            self.select_indices([next_index])
        self.safe_auto_save()
        self.set_status(f"已删除 {len(indices)} 个动作")

    def move_selected(self, direction):
        if self.is_busy():
            return
        indices = self.selected_indices()
        if not indices:
            return
        if direction < 0 and indices[0] <= 0:
            return
        if direction > 0 and indices[-1] >= len(self.actions) - 1:
            return
        self.push_undo_state()
        ordered = indices if direction < 0 else list(reversed(indices))
        for index in ordered:
            target = index + direction
            self.actions[index], self.actions[target] = (
                self.actions[target],
                self.actions[index],
            )
        new_indices = [index + direction for index in indices]
        self.refresh_tree()
        self.select_indices(new_indices)
        self.safe_auto_save()

    def edit_selected_delay(self):
        if self.is_busy():
            return
        indices = self.selected_indices()
        if not indices:
            messagebox.showwarning("没有选中动作", "请先在左侧选中一个动作。", parent=self)
            return

        current = safe_float(self.actions[indices[0]].get("delay", 0), 0)
        prompt = (
            "这个动作执行前等待几秒？"
            if len(indices) == 1
            else f"把选中的 {len(indices)} 个动作执行前等待都设为几秒？"
        )
        value = simpledialog.askfloat(
            "修改动作等待",
            prompt,
            initialvalue=current,
            minvalue=0.0,
            parent=self,
        )
        if value is None:
            return

        self.push_undo_state()
        delay = round(float(value), 3)
        for index in indices:
            self.actions[index]["delay"] = delay
        self.refresh_tree()
        self.select_indices(indices)
        self.safe_auto_save()
        if len(indices) == 1:
            self.set_status(f"已修改第 {indices[0] + 1} 个动作的等待时间为 {delay} 秒")
        else:
            self.set_status(f"已修改 {len(indices)} 个选中动作的等待时间为 {delay} 秒")

    def set_all_delays(self, value=None):
        if self.is_busy() or not self.actions:
            return

        if value is None:
            value = simpledialog.askfloat(
                "批量设置等待",
                "把所有动作的前置等待设置为几秒？",
                initialvalue=0.2,
                minvalue=0.0,
                parent=self,
            )
            if value is None:
                return

        self.push_undo_state()
        delay = round(max(0.0, float(value)), 3)
        for action in self.actions:
            action["delay"] = delay

        self.refresh_tree()
        self.safe_auto_save()
        self.set_status(f"已把所有动作等待设置为 {delay} 秒")

    def clear_actions(self):
        if self.is_busy():
            return
        if self.actions and not messagebox.askyesno(
            "清空脚本", "确定清空所有动作吗？（清空后可按 Ctrl+Z 撤销）", parent=self
        ):
            return
        if not self.actions:
            return
        self.push_undo_state()
        self.actions = []
        self.refresh_tree()
        self.safe_auto_save()
        self.set_status("脚本已清空")

    # --- Playback ---

    def parse_playback_params(self):
        play_delay = parse_strict_float(
            self.play_delay_var.get(), "播放前等待", min_value=0.0
        )
        loops = parse_strict_int(self.loop_count_var.get(), "循环次数", min_value=0)
        loop_interval = parse_strict_float(
            self.loop_interval_var.get(), "每轮间隔", min_value=0.0
        )
        speed = parse_strict_float(
            self.speed_var.get(), "播放速度", min_value=0.1, max_value=20.0
        )
        return play_delay, loops, loop_interval, speed

    def start_playback(self, start_index=0):
        if self.is_busy():
            self.set_status("当前正在执行其他任务，请先按 F8 停止")
            return
        if not self.actions:
            messagebox.showwarning("没有动作", "请先录制或添加动作。", parent=self)
            return
        if start_index < 0 or start_index >= len(self.actions):
            messagebox.showwarning("没有选中动作", "请先在左侧选中一个动作。", parent=self)
            return
        try:
            delay, loops, loop_interval, speed = self.parse_playback_params()
        except ValueError as exc:
            messagebox.showwarning("参数有误", str(exc), parent=self)
            return

        self.save_settings()
        self.stop_requested = False
        self.counting_down = "play"
        self.withdraw()
        self.after(
            60,
            lambda: self.play_after_delay(
                delay, start_index, loops, loop_interval, speed
            ),
        )

    def start_playback_from_selected(self):
        index = self.selected_index()
        if index is None:
            messagebox.showwarning("没有选中动作", "请先在左侧选中一个动作。", parent=self)
            return
        self.start_playback(index)

    def run_selected_action(self):
        if self.is_busy():
            self.set_status("当前正在执行其他任务，无法单步测试")
            return
        index = self.selected_index()
        if index is None:
            messagebox.showwarning("没有选中动作", "请先在左侧选中一个动作。", parent=self)
            return
        try:
            delay = parse_strict_float(
                self.play_delay_var.get(), "播放前等待", min_value=0.0
            )
            speed = parse_strict_float(
                self.speed_var.get(), "播放速度", min_value=0.1, max_value=20.0
            )
        except ValueError as exc:
            messagebox.showwarning("参数有误", str(exc), parent=self)
            return

        action = copy.deepcopy(self.actions[index])
        self.stop_requested = False
        self.counting_down = "single"
        self.withdraw()
        self.after(60, lambda: self._execute_single_action(action, index, delay, speed))

    def _execute_single_action(self, action, index, delay, speed):
        error = None
        try:
            if delay > 0:
                if self.show_play_overlay_var.get():
                    self.show_overlay_window(
                        title="单步测试",
                        badge=f"{delay:.1f} 秒后执行第 {index + 1} 步",
                        hint="按 F8 取消",
                        cancel_callback=self.stop_playback,
                        danger=False,
                        click_through=True,
                    )
                self.wait_with_status(
                    delay,
                    "单步测试：请切到目标窗口，{remain} 秒后执行",
                    overlay_template=f"{{remain}} 秒后执行第 {index + 1} 步",
                )
            if self.stop_requested:
                return
            self.counting_down = False
            self.playing = True
            if self.show_play_overlay_var.get():
                self.show_overlay_window(
                    title="单步执行",
                    badge=f"第 {index + 1} 步（{self.action_title(action)}）",
                    hint="按 F8 停止",
                    cancel_callback=self.stop_playback,
                    danger=True,
                    click_through=True,
                )
            self.execute_action(action, speed=speed)
        except Exception as exc:
            error = exc
        finally:
            stopped = self.stop_requested
            self.playing = False
            self.counting_down = False
            self.stop_requested = False
            self.hide_overlay_window()
            if self.winfo_exists():
                self.deiconify()
                if error is not None:
                    self.set_status(f"单步运行出错：{error}")
                    messagebox.showerror("执行失败", str(error), parent=self)
                elif stopped:
                    self.set_status("单步测试已取消")
                else:
                    self.set_status(f"第 {index + 1} 步运行完成")

    def play_after_delay(self, delay, start_index, loops, loop_interval, speed):
        error = None
        stopped = False
        try:
            if delay > 0:
                if self.show_play_overlay_var.get():
                    self.show_overlay_window(
                        title="准备播放",
                        badge=f"{delay:.1f} 秒后开始",
                        hint="切到目标窗口 · 按 F8 取消",
                        cancel_callback=self.stop_playback,
                        danger=False,
                        click_through=True,
                    )
                self.wait_with_status(
                    delay,
                    "请切到目标窗口，{remain} 秒后开始播放",
                    overlay_template="{remain} 秒后开始",
                )
            if self.stop_requested:
                stopped = True
                return

            self.counting_down = False
            self.play_script(
                start_index=start_index,
                loops=loops,
                loop_interval=loop_interval,
                speed=speed,
            )
            stopped = self.stop_requested
        except Exception as exc:
            error = exc
        finally:
            self.playing = False
            self.counting_down = False
            self.stop_requested = False
            self.hide_overlay_window()
            if self.winfo_exists():
                self.deiconify()
                if error is not None:
                    self.set_status(f"播放中断：{error}")
                    messagebox.showerror("播放出错", str(error), parent=self)
                else:
                    self.set_status("播放已停止" if stopped else "播放完成")

    def play_script(self, start_index=0, loops=None, loop_interval=None, speed=None):
        self.playing = True
        if loops is None:
            loops = max(0, safe_int(self.loop_count_var.get(), 1))
        if loop_interval is None:
            loop_interval = max(0.0, safe_float(self.loop_interval_var.get(), 0.0))
        if speed is None:
            speed = self.playback_speed()
        actions_to_play = copy.deepcopy(self.actions[start_index:])
        total_steps = len(actions_to_play)
        infinite = loops == 0

        if self.show_play_overlay_var.get():
            self.show_overlay_window(
                title="播放中",
                badge="准备执行...",
                hint="按 F8 停止",
                cancel_callback=self.stop_playback,
                danger=True,
                click_through=True,
            )
        else:
            self.hide_overlay_window()

        loop_index = 0
        while infinite or loop_index < loops:
            if self.stop_requested:
                break
            round_label = (
                f"第 {loop_index + 1}/∞ 轮"
                if infinite
                else f"第 {loop_index + 1}/{loops} 轮"
            )
            for step_offset, action in enumerate(actions_to_play, start=1):
                if self.stop_requested:
                    break
                step_title = self.action_title(action)
                badge_text = f"{round_label} · {step_offset}/{total_steps}（{step_title}）"
                if self.show_play_overlay_var.get():
                    self.update_overlay_window(
                        badge=badge_text,
                        hint="按 F8 停止",
                    )
                    self.dodge_overlay_from_action(action)
                wait_seconds = safe_float(action.get("delay", 0), 0.0) / speed
                if wait_seconds > 0:
                    self.wait_with_status(
                        wait_seconds,
                        f"正在播放 {badge_text}",
                        overlay_template=None,
                    )
                if self.stop_requested:
                    break
                self.execute_action(action, speed=speed)
                if self.stop_requested:
                    break
                self.update()

            if self.stop_requested:
                break
            has_next_round = infinite or (loop_index + 1 < loops)
            if loop_interval > 0 and has_next_round:
                self.wait_with_status(
                    loop_interval / speed,
                    f"{round_label}完成，{{remain}} 秒后进入下一轮",
                    overlay_template=f"{round_label}完成，{{remain}} 秒后下一轮",
                )
            loop_index += 1

    def stop_playback(self):
        self.stop_requested = True
        self.set_status("正在停止...")

    def playback_speed(self):
        return max(0.1, safe_float(self.speed_var.get(), 1.0))

    def execute_action(self, action, speed=1.0):
        self.dodge_overlay_from_action(action)
        kind = action.get("type")
        if kind == "click":
            set_cursor_pos(action.get("x", 0), action.get("y", 0))
            time.sleep(0.01)
            self._mouse_click(action.get("button"))
        elif kind == "double_click":
            set_cursor_pos(action.get("x", 0), action.get("y", 0))
            time.sleep(0.01)
            self._mouse_click(action.get("button"))
            time.sleep(0.06)
            if not self.stop_requested:
                self._mouse_click(action.get("button"))
        elif kind == "drag":
            self._execute_drag(action, speed=speed)
        elif kind == "mouse_down":
            set_cursor_pos(action.get("x", 0), action.get("y", 0))
            mouse_event(self.mouse_flag(action.get("button"), True))
        elif kind == "mouse_up":
            set_cursor_pos(action.get("x", 0), action.get("y", 0))
            mouse_event(self.mouse_flag(action.get("button"), False))
        elif kind == "scroll":
            if action.get("x") is not None and action.get("y") is not None:
                set_cursor_pos(action["x"], action["y"])
                time.sleep(0.01)
            mouse_event(MOUSEEVENTF_WHEEL, safe_int(action.get("amount"), 0) * 120)
        elif kind == "wait":
            self.wait_with_status(
                safe_float(action.get("seconds"), 0) / max(0.1, speed),
                "等待中，剩余 {remain} 秒",
                overlay_template=None,
            )
        elif kind == "text":
            self._execute_text_paste(str(action.get("text", "")))
        elif kind == "hotkey":
            self.press_hotkey(action.get("keys", ""))
        elif kind == "key_down":
            key_down(action.get("vk", 0))
        elif kind == "key_up":
            key_up(action.get("vk", 0))
        elif kind == "key_press":
            press_key(action.get("vk", 0))

    def _mouse_click(self, button):
        down_flag = self.mouse_flag(button, True)
        up_flag = self.mouse_flag(button, False)
        mouse_event(down_flag)
        try:
            time.sleep(0.03)
        finally:
            mouse_event(up_flag)

    def _execute_drag(self, action, speed=1.0):
        start_x = safe_int(action.get("x"), 0)
        start_y = safe_int(action.get("y"), 0)
        end_x = safe_int(action.get("end_x"), start_x)
        end_y = safe_int(action.get("end_y"), start_y)
        button = action.get("button", "左键")
        steps = 12
        duration = max(0.06, 0.18 / max(0.1, speed))

        set_cursor_pos(start_x, start_y)
        time.sleep(0.02)
        mouse_event(self.mouse_flag(button, True))
        try:
            for step in range(1, steps + 1):
                if self.stop_requested:
                    break
                ratio = step / steps
                cur_x = int(round(start_x + (end_x - start_x) * ratio))
                cur_y = int(round(start_y + (end_y - start_y) * ratio))
                set_cursor_pos(cur_x, cur_y)
                time.sleep(duration / steps)
        finally:
            mouse_event(self.mouse_flag(button, False))

    def _set_clipboard_with_retry(self, text, retries=3):
        last_error = None
        for _ in range(retries):
            try:
                self.clipboard_clear()
                self.clipboard_append(text)
                self.update()
                return
            except tk.TclError as exc:
                last_error = exc
                time.sleep(0.04)
        if last_error is not None:
            raise last_error

    def _execute_text_paste(self, text):
        previous_clipboard = None
        try:
            previous_clipboard = self.clipboard_get()
        except tk.TclError:
            previous_clipboard = None

        self._set_clipboard_with_retry(text)
        time.sleep(0.05)
        if self.stop_requested:
            return
        key_down(VK_CONTROL)
        try:
            time.sleep(0.02)
            press_key(VK_V)
            time.sleep(0.02)
        finally:
            key_up(VK_CONTROL)

        time.sleep(0.08)
        if previous_clipboard is not None:
            try:
                self._set_clipboard_with_retry(previous_clipboard, retries=2)
            except tk.TclError:
                pass

    def mouse_flag(self, button, down):
        if button == "右键":
            return MOUSEEVENTF_RIGHTDOWN if down else MOUSEEVENTF_RIGHTUP
        if button == "中键":
            return MOUSEEVENTF_MIDDLEDOWN if down else MOUSEEVENTF_MIDDLEUP
        return MOUSEEVENTF_LEFTDOWN if down else MOUSEEVENTF_LEFTUP

    def press_hotkey(self, text):
        try:
            _normalized, vks = parse_hotkey_string(text)
        except ValueError:
            return
        pressed = []
        try:
            for vk in vks:
                key_down(vk)
                pressed.append(vk)
                time.sleep(0.02)
            time.sleep(0.02)
        finally:
            for vk in reversed(pressed):
                key_up(vk)
                time.sleep(0.02)

    def parse_key(self, text):
        return parse_key_token(text)

    def wait_with_status(self, seconds, template, overlay_template=None):
        end_time = time.time() + max(0.0, seconds)
        while time.time() < end_time:
            if self.stop_requested:
                return
            remain = max(0.0, round(end_time - time.time(), 1))
            if "{remain}" in template:
                self.set_status(template.format(remain=remain))
            else:
                self.set_status(template)
            if overlay_template:
                text = (
                    overlay_template.format(remain=remain)
                    if "{remain}" in overlay_template
                    else overlay_template
                )
                self.update_overlay_window(badge=text)
            self.update()
            remaining = end_time - time.time()
            if remaining > 0:
                time.sleep(min(0.03, remaining))

    # --- Persistence & Script Library ---

    def safe_auto_save(self):
        try:
            self.save_script(SCRIPT_FILE, quiet=True)
        except OSError as exc:
            self.set_status(f"自动保存失败（稍后可手动保存）：{exc}")

    def save_script(self, path, quiet=False):
        path = Path(path)
        if path.resolve() == SCRIPT_FILE.resolve() and self.current_script_id:
            self.save_current_script(quiet=quiet)
            return
        self.write_actions_file(path, self.actions)
        if not quiet:
            self.set_status(f"已保存：{path}")

    def script_payload(self, actions):
        return {
            "version": 1,
            "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "actions": actions,
        }

    def atomic_write_json(self, path, data):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            temporary_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            temporary_path.replace(path)
        finally:
            if temporary_path.exists():
                try:
                    temporary_path.unlink()
                except OSError:
                    pass

    def write_actions_file(self, path, actions, payload=None):
        data = payload if payload is not None else self.script_payload(actions)
        self.atomic_write_json(path, data)
        return data

    def script_path(self, script_id):
        if not SCRIPT_ID_PATTERN.fullmatch(str(script_id)):
            raise ValueError("脚本编号无效")
        root = SCRIPTS_DIR.resolve()
        path = (SCRIPTS_DIR / f"{script_id}.json").resolve()
        if path.parent != root:
            raise ValueError("脚本路径无效")
        return path

    def read_script_actions(self, path):
        path = Path(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("脚本文件根节点必须是对象")
        actions = data.get("actions")
        if not isinstance(actions, list):
            raise ValueError("脚本中的 actions 必须是列表")
        valid_actions = []
        for item in actions:
            if isinstance(item, dict) and isinstance(item.get("type"), str):
                valid_actions.append(item)
        return valid_actions

    def current_script_record(self):
        return next(
            (
                record
                for record in self.script_records
                if record["id"] == self.current_script_id
            ),
            None,
        )

    def persist_script_library(self):
        data = {
            "version": SCRIPT_LIBRARY_VERSION,
            "current_script_id": self.current_script_id,
            "legacy_imported": True,
            "scripts": self.script_records,
        }
        self.atomic_write_json(SCRIPT_LIBRARY_FILE, data)

    def read_script_library(self):
        data = json.loads(SCRIPT_LIBRARY_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("脚本库状态根节点必须是对象")
        if data.get("version") != SCRIPT_LIBRARY_VERSION:
            raise ValueError("脚本库版本不受支持")

        records = []
        seen_ids = set()
        seen_names = set()
        raw_scripts = data.get("scripts", [])
        if not isinstance(raw_scripts, list):
            raise ValueError("脚本库 scripts 必须是列表")
        for raw_record in raw_scripts:
            if not isinstance(raw_record, dict):
                continue
            script_id = str(raw_record.get("id", ""))
            if not SCRIPT_ID_PATTERN.fullmatch(script_id) or script_id in seen_ids:
                continue
            try:
                name = normalize_script_name(raw_record.get("name"))
            except ValueError:
                continue
            folded_name = name.casefold()
            if folded_name in seen_names:
                continue
            try:
                path = self.script_path(script_id)
            except ValueError:
                continue
            if not path.is_file():
                continue
            now = time.strftime("%Y-%m-%d %H:%M:%S")
            records.append(
                {
                    "id": script_id,
                    "name": name,
                    "created_at": str(raw_record.get("created_at") or now),
                    "updated_at": str(raw_record.get("updated_at") or now),
                }
            )
            seen_ids.add(script_id)
            seen_names.add(folded_name)

        if not records:
            raise ValueError("脚本库中没有可用脚本")
        current_script_id = str(data.get("current_script_id", ""))
        if current_script_id not in seen_ids:
            current_script_id = records[0]["id"]
        return records, current_script_id

    def backup_corrupt_script_library(self):
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        backup_path = SCRIPT_LIBRARY_FILE.with_name(
            f"script_library.corrupt-{timestamp}.json"
        )
        suffix = 2
        while backup_path.exists():
            backup_path = SCRIPT_LIBRARY_FILE.with_name(
                f"script_library.corrupt-{timestamp}-{suffix}.json"
            )
            suffix += 1
        shutil.copy2(SCRIPT_LIBRARY_FILE, backup_path)
        return backup_path

    def unique_library_name(self, records, preferred_name):
        used_names = {record["name"].casefold() for record in records}
        if preferred_name.casefold() not in used_names:
            return preferred_name
        number = 2
        while True:
            suffix = f" {number}"
            base = preferred_name[: max(1, SCRIPT_NAME_MAX_LENGTH - len(suffix))].rstrip()
            candidate = f"{base}{suffix}"
            if candidate.casefold() not in used_names:
                return candidate
            number += 1

    def preserve_legacy_actions(self, records, actions_by_id, legacy_actions):
        matching_record = next(
            (
                record
                for record in records
                if actions_by_id.get(record["id"]) == legacy_actions
            ),
            None,
        )
        if matching_record is not None:
            return matching_record["id"], False

        now = time.strftime("%Y-%m-%d %H:%M:%S")
        script_id = uuid.uuid4().hex
        record = {
            "id": script_id,
            "name": self.unique_library_name(records, "上次脚本（恢复）"),
            "created_at": now,
            "updated_at": now,
        }
        self.write_actions_file(self.script_path(script_id), legacy_actions)
        records.append(record)
        actions_by_id[script_id] = legacy_actions
        return script_id, True

    def recover_script_library(self):
        raw_state = {}
        try:
            parsed_state = json.loads(SCRIPT_LIBRARY_FILE.read_text(encoding="utf-8"))
            if isinstance(parsed_state, dict):
                raw_state = parsed_state
        except (OSError, json.JSONDecodeError):
            pass

        raw_records = {}
        raw_scripts = raw_state.get("scripts", [])
        if not isinstance(raw_scripts, list):
            raw_scripts = []
        for raw_record in raw_scripts:
            if not isinstance(raw_record, dict):
                continue
            script_id = str(raw_record.get("id", ""))
            if SCRIPT_ID_PATTERN.fullmatch(script_id) and script_id not in raw_records:
                raw_records[script_id] = raw_record

        records = []
        actions_by_id = {}
        used_names = set()
        if SCRIPTS_DIR.is_dir():
            candidate_paths = sorted(
                SCRIPTS_DIR.iterdir(),
                key=lambda path: path.name.casefold(),
            )
        else:
            candidate_paths = []

        recovery_number = 1
        for path in candidate_paths:
            script_id = path.stem
            if (
                not path.is_file()
                or path.suffix.casefold() != ".json"
                or not SCRIPT_ID_PATTERN.fullmatch(script_id)
            ):
                continue
            try:
                actions = self.read_script_actions(self.script_path(script_id))
            except (OSError, ValueError, json.JSONDecodeError):
                continue

            raw_record = raw_records.get(script_id, {})
            try:
                name = normalize_script_name(raw_record.get("name"))
            except ValueError:
                name = ""
            if not name or name.casefold() in used_names:
                while True:
                    name = f"恢复脚本 {recovery_number}"
                    recovery_number += 1
                    if name.casefold() not in used_names:
                        break
            now = time.strftime("%Y-%m-%d %H:%M:%S")
            records.append(
                {
                    "id": script_id,
                    "name": name,
                    "created_at": str(raw_record.get("created_at") or now),
                    "updated_at": str(raw_record.get("updated_at") or now),
                }
            )
            actions_by_id[script_id] = actions
            used_names.add(name.casefold())

        try:
            legacy_actions = self.read_script_actions(SCRIPT_FILE)
        except (OSError, ValueError, json.JSONDecodeError):
            legacy_actions = None

        preferred_id = str(raw_state.get("current_script_id", ""))
        current_script_id = preferred_id if preferred_id in actions_by_id else None
        if legacy_actions is not None:
            legacy_script_id, _created = self.preserve_legacy_actions(
                records,
                actions_by_id,
                legacy_actions,
            )
            if current_script_id is None:
                current_script_id = legacy_script_id

        if not records:
            actions = []
            now = time.strftime("%Y-%m-%d %H:%M:%S")
            current_script_id = uuid.uuid4().hex
            records = [
                {
                    "id": current_script_id,
                    "name": "默认脚本",
                    "created_at": now,
                    "updated_at": now,
                }
            ]
            self.write_actions_file(self.script_path(current_script_id), actions)
            actions_by_id[current_script_id] = actions
        elif current_script_id is None:
            current_script_id = records[0]["id"]

        return records, current_script_id, actions_by_id[current_script_id]

    def initialize_script_library(self):
        restored_from_library = False
        recovered_library = False
        if SCRIPT_LIBRARY_FILE.exists():
            try:
                records, preferred_id = self.read_script_library()
                actions_by_id = {}
                for record in records:
                    try:
                        actions_by_id[record["id"]] = self.read_script_actions(
                            self.script_path(record["id"])
                        )
                    except (OSError, ValueError, json.JSONDecodeError):
                        continue

                try:
                    legacy_actions = self.read_script_actions(SCRIPT_FILE)
                except (OSError, ValueError, json.JSONDecodeError):
                    legacy_actions = None
                legacy_script_id = None
                legacy_created = False
                if legacy_actions is not None:
                    legacy_script_id, legacy_created = self.preserve_legacy_actions(
                        records,
                        actions_by_id,
                        legacy_actions,
                    )

                if not actions_by_id:
                    raise ValueError("脚本库文件均无法读取")
                if preferred_id in actions_by_id:
                    current_script_id = preferred_id
                elif legacy_script_id is not None:
                    current_script_id = legacy_script_id
                else:
                    current_script_id = next(iter(actions_by_id))
                actions = actions_by_id[current_script_id]
                self.script_records = records
                self.current_script_id = current_script_id
                restored_from_library = True
                if legacy_created or self.current_script_id != preferred_id:
                    self.persist_script_library()
                if self.current_script_id != preferred_id:
                    self.write_actions_file(SCRIPT_FILE, actions)
            except (OSError, ValueError, json.JSONDecodeError, AttributeError):
                self.backup_corrupt_script_library()
                records, current_script_id, actions = self.recover_script_library()
                self.script_records = records
                self.current_script_id = current_script_id
                self.persist_script_library()
                self.write_actions_file(SCRIPT_FILE, actions)
                recovered_library = True
        else:
            try:
                actions = self.read_script_actions(SCRIPT_FILE)
            except (OSError, ValueError, json.JSONDecodeError):
                actions = []
            now = time.strftime("%Y-%m-%d %H:%M:%S")
            script_id = uuid.uuid4().hex
            self.script_records = [
                {
                    "id": script_id,
                    "name": "默认脚本",
                    "created_at": now,
                    "updated_at": now,
                }
            ]
            self.current_script_id = script_id
            self.write_actions_file(self.script_path(script_id), actions)
            self.persist_script_library()

        self.actions = actions
        self.clear_undo_history()
        self.refresh_tree()
        self.update_record_count()
        self.refresh_script_selector()
        current_record = self.current_script_record()
        if recovered_library:
            self.set_status(
                f"脚本库已恢复：{current_record['name']}，共 {len(actions)} 个动作"
            )
        elif restored_from_library:
            self.set_status(
                f"已恢复脚本：{current_record['name']}，共 {len(actions)} 个动作"
            )
        else:
            self.set_status(f"已建立脚本库，共恢复 {len(actions)} 个动作")

    def refresh_script_selector(self):
        if not hasattr(self, "script_selector"):
            return
        self._updating_script_selector = True
        try:
            names = [record["name"] for record in self.script_records]
            self.script_selector.configure(values=names)
            current_index = next(
                (
                    index
                    for index, record in enumerate(self.script_records)
                    if record["id"] == self.current_script_id
                ),
                -1,
            )
            if current_index >= 0:
                self.script_selector.current(current_index)
                self.script_name_var.set(names[current_index])
        finally:
            self._updating_script_selector = False

    def save_current_script(self, quiet=False):
        record = self.current_script_record()
        if record is None:
            self.write_actions_file(SCRIPT_FILE, self.actions)
            if not quiet:
                self.set_status("当前脚本已保存")
            return

        now = time.strftime("%Y-%m-%d %H:%M:%S")
        payload = {
            "version": 1,
            "saved_at": now,
            "actions": self.actions,
        }
        self.write_actions_file(self.script_path(record["id"]), self.actions, payload)
        self.write_actions_file(SCRIPT_FILE, self.actions, payload)
        previous_updated_at = record["updated_at"]
        record["updated_at"] = now
        try:
            self.persist_script_library()
        except OSError:
            record["updated_at"] = previous_updated_at
            raise
        if not quiet:
            self.set_status(f"已保存脚本：{record['name']}")

    def script_name_exists(self, name, exclude_script_id=None):
        folded_name = name.casefold()
        return any(
            record["id"] != exclude_script_id
            and record["name"].casefold() == folded_name
            for record in self.script_records
        )

    def prompt_script_name(self, title, prompt, initial_value=""):
        raw_name = simpledialog.askstring(
            title,
            prompt,
            initialvalue=initial_value,
            parent=self,
        )
        if raw_name is None:
            return None
        try:
            name = normalize_script_name(raw_name)
        except ValueError as exc:
            messagebox.showwarning("名称不可用", str(exc), parent=self)
            return None
        if self.script_name_exists(name):
            messagebox.showwarning("名称已存在", "请换一个脚本名称", parent=self)
            return None
        return name

    def can_change_script(self):
        if self.is_busy():
            self.set_status("录制、播放或拾取期间不能切换脚本")
            self.refresh_script_selector()
            return False
        return True

    def activate_new_script(self, name, actions):
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        script_id = uuid.uuid4().hex
        record = {
            "id": script_id,
            "name": name,
            "created_at": now,
            "updated_at": now,
        }
        copied_actions = json.loads(json.dumps(actions, ensure_ascii=False))
        path = self.script_path(script_id)
        previous_id = self.current_script_id
        previous_actions = self.actions
        try:
            payload = self.write_actions_file(path, copied_actions)
            self.write_actions_file(SCRIPT_FILE, copied_actions, payload)
            self.script_records.append(record)
            self.current_script_id = script_id
            self.persist_script_library()
        except OSError:
            self.current_script_id = previous_id
            if self.script_records and self.script_records[-1] is record:
                self.script_records.pop()
            try:
                self.write_actions_file(SCRIPT_FILE, previous_actions)
            except OSError:
                pass
            if path.exists():
                try:
                    path.unlink()
                except OSError:
                    pass
            raise

        self.actions = copied_actions
        self.clear_undo_history()
        self.refresh_tree()
        self.update_record_count()
        self.refresh_script_selector()

    def create_script(self):
        if not self.can_change_script():
            return
        name = self.prompt_script_name("新建脚本", "请输入新脚本名称：")
        if name is None:
            return
        try:
            self.save_current_script(quiet=True)
            self.activate_new_script(name, [])
        except OSError as exc:
            messagebox.showerror("新建失败", str(exc), parent=self)
            return
        self.set_status(f"已新建空白脚本：{name}")

    def save_as_named_script(self):
        if not self.can_change_script():
            return
        name = self.prompt_script_name("另存并命名", "请输入新脚本名称：")
        if name is None:
            return
        try:
            self.save_current_script(quiet=True)
            self.activate_new_script(name, self.actions)
        except OSError as exc:
            messagebox.showerror("另存失败", str(exc), parent=self)
            return
        self.set_status(f"已另存并切换到：{name}")

    def import_script_file(self):
        if not self.can_change_script():
            return
        file_path = filedialog.askopenfilename(
            title="导入脚本 JSON",
            filetypes=[("JSON 脚本", "*.json"), ("所有文件", "*.*")],
            parent=self,
        )
        if not file_path:
            return
        try:
            actions = self.read_script_actions(file_path)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            messagebox.showerror("导入失败", f"脚本文件无法读取：\n{exc}", parent=self)
            return

        try:
            suggested_base = normalize_script_name(Path(file_path).stem)
        except ValueError:
            suggested_base = "导入脚本"
        suggested_name = self.unique_library_name(self.script_records, suggested_base)
        name = self.prompt_script_name(
            "导入脚本", "请为导入的脚本命名：", initial_value=suggested_name
        )
        if name is None:
            return
        try:
            self.save_current_script(quiet=True)
            self.activate_new_script(name, actions)
        except OSError as exc:
            messagebox.showerror("导入失败", str(exc), parent=self)
            return
        self.set_status(f"已导入脚本：{name}（共 {len(actions)} 个动作）")

    def export_script_file(self):
        if self.is_busy():
            return
        record = self.current_script_record()
        default_name = f"{record['name']}.json" if record else "script.json"
        file_path = filedialog.asksaveasfilename(
            title="导出当前脚本",
            initialfile=default_name,
            defaultextension=".json",
            filetypes=[("JSON 脚本", "*.json"), ("所有文件", "*.*")],
            parent=self,
        )
        if not file_path:
            return
        try:
            self.write_actions_file(file_path, self.actions)
        except OSError as exc:
            messagebox.showerror("导出失败", str(exc), parent=self)
            return
        self.set_status(f"已导出脚本到：{file_path}")

    def rename_current_script(self):
        if not self.can_change_script():
            return
        record = self.current_script_record()
        if record is None:
            return
        raw_name = simpledialog.askstring(
            "重命名脚本",
            "请输入新的脚本名称：",
            initialvalue=record["name"],
            parent=self,
        )
        if raw_name is None:
            return
        try:
            name = normalize_script_name(raw_name)
        except ValueError as exc:
            messagebox.showwarning("名称不可用", str(exc), parent=self)
            return
        if self.script_name_exists(name, exclude_script_id=record["id"]):
            messagebox.showwarning("名称已存在", "请换一个脚本名称", parent=self)
            return
        old_name = record["name"]
        if name == old_name:
            return
        try:
            self.save_current_script(quiet=True)
            record["name"] = name
            self.persist_script_library()
        except OSError as exc:
            record["name"] = old_name
            messagebox.showerror("重命名失败", str(exc), parent=self)
            return
        self.refresh_script_selector()
        self.set_status(f"已将“{old_name}”重命名为“{name}”")

    def delete_current_script(self):
        if not self.can_change_script():
            return
        current_record = self.current_script_record()
        if current_record is None:
            messagebox.showerror("删除失败", "当前脚本不存在", parent=self)
            return

        try:
            current_index = next(
                index
                for index, record in enumerate(self.script_records)
                if record["id"] == current_record["id"]
            )
            current_path = self.script_path(current_record["id"])
        except (StopIteration, ValueError) as exc:
            messagebox.showerror("删除失败", str(exc), parent=self)
            return

        remaining_records = [
            record
            for record in self.script_records
            if record["id"] != current_record["id"]
        ]
        replacement_created = not remaining_records
        if replacement_created:
            now = time.strftime("%Y-%m-%d %H:%M:%S")
            target_record = {
                "id": uuid.uuid4().hex,
                "name": "默认脚本",
                "created_at": now,
                "updated_at": now,
            }
            target_actions = []
            remaining_records = [target_record]
            confirmation_detail = "删除后会自动建立一个新的空白“默认脚本”。"
        else:
            preferred_index = min(current_index, len(remaining_records) - 1)
            ordered_candidates = (
                remaining_records[preferred_index:]
                + remaining_records[:preferred_index]
            )
            target_record = None
            target_actions = None
            for candidate in ordered_candidates:
                try:
                    candidate_actions = self.read_script_actions(
                        self.script_path(candidate["id"])
                    )
                except (OSError, ValueError, json.JSONDecodeError):
                    continue
                target_record = candidate
                target_actions = candidate_actions
                break
            if target_record is None:
                messagebox.showerror(
                    "删除失败",
                    "其他脚本都无法读取，为避免丢失数据，本次没有删除。",
                    parent=self,
                )
                return
            confirmation_detail = f"删除后将切换到“{target_record['name']}”。"

        confirmed = messagebox.askyesno(
            "删除当前脚本",
            f"确定删除“{current_record['name']}”吗？\n\n"
            f"{confirmation_detail}\n此操作不可撤销。",
            icon=messagebox.WARNING,
            default=messagebox.NO,
            parent=self,
        )
        if not confirmed:
            return

        try:
            self.save_current_script(quiet=True)
        except OSError as exc:
            messagebox.showerror(
                "删除失败",
                f"当前脚本保存失败，本次没有删除：\n{exc}",
                parent=self,
            )
            return

        previous_records = [dict(record) for record in self.script_records]
        previous_id = self.current_script_id
        previous_actions = self.actions
        quarantine_path = current_path.with_name(
            f".{current_path.name}.{uuid.uuid4().hex}.delete"
        )
        replacement_path = None
        quarantined = False
        try:
            if replacement_created:
                replacement_path = self.script_path(target_record["id"])
                self.write_actions_file(replacement_path, target_actions)
            current_path.replace(quarantine_path)
            quarantined = True
            self.script_records = remaining_records
            self.current_script_id = target_record["id"]
            target_payload = self.script_payload(target_actions)
            self.write_actions_file(SCRIPT_FILE, target_actions, target_payload)
            self.persist_script_library()
        except (OSError, ValueError) as exc:
            self.script_records = previous_records
            self.current_script_id = previous_id
            self.actions = previous_actions
            rollback_errors = []
            if quarantined and quarantine_path.exists() and not current_path.exists():
                try:
                    quarantine_path.replace(current_path)
                except OSError as rollback_exc:
                    rollback_errors.append(str(rollback_exc))
            if replacement_path is not None and replacement_path.exists():
                try:
                    replacement_path.unlink()
                except OSError as rollback_exc:
                    rollback_errors.append(str(rollback_exc))
            try:
                self.write_actions_file(SCRIPT_FILE, previous_actions)
            except OSError as rollback_exc:
                rollback_errors.append(str(rollback_exc))
            try:
                self.persist_script_library()
            except OSError as rollback_exc:
                rollback_errors.append(str(rollback_exc))
            self.refresh_script_selector()
            detail = f"删除操作已取消并尝试恢复原脚本：\n{exc}"
            if rollback_errors:
                detail += "\n\n部分恢复操作失败：\n" + "\n".join(rollback_errors)
            messagebox.showerror("删除失败", detail, parent=self)
            return

        self.actions = target_actions
        self.clear_undo_history()
        self.refresh_tree()
        self.update_record_count()
        self.refresh_script_selector()
        cleanup_failed = False
        try:
            quarantine_path.unlink()
        except OSError:
            cleanup_failed = True
        status = (
            f"已删除“{current_record['name']}”，并切换到“{target_record['name']}”"
        )
        if cleanup_failed:
            status += "；旧文件已安全隔离，稍后可清理"
        self.set_status(status)

    def on_script_selected(self, _event=None):
        if self._updating_script_selector:
            return
        selected_index = self.script_selector.current()
        if not 0 <= selected_index < len(self.script_records):
            self.refresh_script_selector()
            return
        target_record = self.script_records[selected_index]
        if target_record["id"] == self.current_script_id:
            return
        if not self.can_change_script():
            return

        try:
            target_actions = self.read_script_actions(
                self.script_path(target_record["id"])
            )
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            self.refresh_script_selector()
            messagebox.showerror("切换失败", f"脚本无法读取：{exc}", parent=self)
            return

        try:
            self.save_current_script(quiet=True)
            previous_id = self.current_script_id
            previous_actions = self.actions
            target_payload = self.script_payload(target_actions)
            self.write_actions_file(SCRIPT_FILE, target_actions, target_payload)
            self.current_script_id = target_record["id"]
            try:
                self.persist_script_library()
            except OSError:
                self.current_script_id = previous_id
                try:
                    self.write_actions_file(SCRIPT_FILE, previous_actions)
                except OSError:
                    pass
                raise
            self.actions = target_actions
        except OSError as exc:
            self.refresh_script_selector()
            messagebox.showerror("切换失败", str(exc), parent=self)
            return

        self.clear_undo_history()
        self.refresh_tree()
        self.update_record_count()
        self.refresh_script_selector()
        self.set_status(
            f"已切换到：{target_record['name']}，共 {len(target_actions)} 个动作"
        )

    def on_close(self):
        self.stop_requested = True
        self.save_settings()
        if self.recording:
            self.stop_recording()
        else:
            self.safe_auto_save()
        self.hide_overlay_window()
        self.destroy()


def main():
    sys.excepthook = log_and_show_fatal_error
    app = AutoFairyStyleTool()
    app.report_callback_exception = log_and_show_fatal_error
    app.mainloop()


if __name__ == "__main__":
    main()
