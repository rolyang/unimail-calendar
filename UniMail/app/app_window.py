"""Coordinate tray and launcher requests for one desktop UI per running host."""
import ctypes
import threading
import time
from ctypes import wintypes
from urllib.parse import urlsplit


user32 = ctypes.WinDLL("user32")
WindowCallback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [WindowCallback, wintypes.LPARAM]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.IsWindow.argtypes = user32.IsIconic.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]


def find_window(title):
    found = None
    caption = ctypes.create_unicode_buffer(512)

    @WindowCallback
    def visit(hwnd, _):
        nonlocal found
        if user32.GetWindowTextW(hwnd, caption, len(caption)) and caption.value.startswith(title):
            found = hwnd
            return False
        return True

    user32.EnumWindows(visit, 0)
    return found


class AppWindow:
    def __init__(self, url, launch):
        self.url = url
        self.launch = launch
        self.title = f"UniMail Calendar [{urlsplit(url).port}]"
        self.condition = threading.Condition()
        self.hwnd = None
        self.client = None
        self.generation = 0
        self.expires = 0
        self.requested = False
        self.mail = None
        self.stopping = False

    def activate(self, mail=None):
        with self.condition:
            if self.stopping:
                return
            hwnd = find_window(self.title)
            if hwnd:
                self.hwnd = hwnd
                if user32.IsIconic(hwnd):
                    user32.ShowWindowAsync(hwnd, 9)  # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
            else:
                # The native window can disappear before its pagehide arrives.
                destroyed = self.hwnd and not user32.IsWindow(self.hwnd)
                if destroyed or time.monotonic() >= self.expires:
                    self.generation += 1
                    base, fragment = self.url.split("#", 1)
                    self.launch(f"{base}?desktop={self.generation}#{fragment}")
                    self.hwnd = self.client = None
                    # Cover rapid clicks during startup, but allow a failed launch to be retried.
                    self.expires = time.monotonic() + 30
            if mail is not None:
                self.mail = mail
            self.requested = True
            self.condition.notify_all()

    def pulse(self, client, generation):
        with self.condition:
            if generation != self.generation:
                # Manually opened pages still receive shutdown, but don't claim a newer launch.
                self.condition.wait_for(lambda: self.stopping, 18)
                return {"quitting": self.stopping}
            if client != self.client:
                self.client = client
                self.hwnd = find_window(self.title)
            self.expires = time.monotonic() + 45
            self.condition.wait_for(lambda: self.requested or self.stopping or self.client != client, 18)
            result = {"quitting": self.stopping}
            if self.requested and self.client == client:
                result.update(activate=True, mail=self.mail)
                self.requested = False
                self.mail = None
            return result

    def closed(self, client, generation):
        with self.condition:
            if generation == self.generation and self.client in (None, client):
                self.client = self.hwnd = None
                self.expires = 0
                self.condition.notify_all()

    def stop(self):
        with self.condition:
            self.stopping = True
            self.condition.notify_all()
