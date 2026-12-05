"""Find a Windows browser app by its shell identity, independently of its caption."""
import ctypes
from ctypes import wintypes
from uuid import UUID


user32 = ctypes.WinDLL("user32")
shell32 = ctypes.WinDLL("shell32")
ole32 = ctypes.WinDLL("ole32")
WindowCallback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [WindowCallback, wintypes.LPARAM]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindow.argtypes = user32.IsIconic.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]

GUID = ctypes.c_ubyte * 16


class PropertyKey(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]


class PropVariant(ctypes.Structure):
    # Space for PROPVARIANT's largest union member on 32- and 64-bit Windows.
    _fields_ = [("vt", wintypes.WORD), ("reserved", wintypes.WORD * 3),
                ("data", ctypes.c_void_p * 2)]


IID_PROPERTY_STORE = GUID.from_buffer_copy(UUID("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99").bytes_le)
APP_USER_MODEL_ID = PropertyKey(GUID.from_buffer_copy(UUID("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3").bytes_le), 5)
shell32.SHGetPropertyStoreForWindow.argtypes = [wintypes.HWND, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
ole32.PropVariantClear.argtypes = [ctypes.POINTER(PropVariant)]
get_value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.POINTER(PropertyKey), ctypes.POINTER(PropVariant))(5, "GetValue")
release = ctypes.WINFUNCTYPE(wintypes.ULONG)(2, "Release")


def window_app_id(hwnd):
    store = ctypes.c_void_p()
    if shell32.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(IID_PROPERTY_STORE), ctypes.byref(store)) < 0:
        return ""
    value = PropVariant()
    try:
        if get_value(store, ctypes.byref(APP_USER_MODEL_ID), ctypes.byref(value)) >= 0 and value.vt == 31:  # VT_LPWSTR
            return ctypes.wstring_at(value.data[0]) if value.data[0] else ""
        return ""
    finally:
        ole32.PropVariantClear(ctypes.byref(value))
        release(store)


def find_window(desktop_path):
    # Edge includes the app URL's host and path as a component of its AppUserModelID.
    component = ".127.0.0.1_" + desktop_path + "."
    found = None
    window_class = ctypes.create_unicode_buffer(64)

    @WindowCallback
    def visit(hwnd, _):
        nonlocal found
        if user32.IsWindowVisible(hwnd):
            user32.GetClassNameW(hwnd, window_class, len(window_class))
            if window_class.value == "Chrome_WidgetWin_1" and component in "." + window_app_id(hwnd) + ".":
                found = hwnd
                return False
        return True

    # A caller already initialized in a different apartment can use that apartment.
    initialized = ole32.CoInitializeEx(None, 2)
    try:
        user32.EnumWindows(visit, 0)
    finally:
        if initialized >= 0:
            ole32.CoUninitialize()
    return found


def is_calendar_tab(hwnd):
    caption = ctypes.create_unicode_buffer(256)
    if not hwnd or not user32.GetWindowTextW(hwnd, caption, len(caption)):
        return False
    return caption.value == "UniMail Calendar" or caption.value.startswith(("UniMail Calendar - ", "UniMail Calendar — "))
