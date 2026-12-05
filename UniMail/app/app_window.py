"""Coordinate tray and launcher requests for one desktop UI per running host."""
import secrets
import threading
import time

from window_identity import find_window, is_calendar_tab, user32


class AppWindow:
    def __init__(self, url, launch):
        self.url = url
        self.launch = launch
        # A short, non-secret path keeps the session distinct in Edge's native app ID.
        self.desktop_path = "/u" + secrets.token_hex(4)
        self.browser_tab = False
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
            if self.browser_tab:
                hwnd = self.hwnd if is_calendar_tab(self.hwnd) else None
            else:
                hwnd = find_window(self.desktop_path)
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
                    target = f"{base.rstrip('/')}{self.desktop_path}?desktop={self.generation}#{fragment}"
                    self.browser_tab = self.launch(target) == "tab"
                    self.hwnd = self.client = None
                    # Cover rapid clicks during startup, but allow a failed launch to be retried.
                    self.expires = time.monotonic() + 30
            if mail is not None:
                self.mail = mail
            self.requested = True
            self.condition.notify_all()

    def pulse(self, client, generation, focused=False):
        with self.condition:
            if generation != self.generation:
                # Manually opened pages still receive shutdown, but don't claim a newer launch.
                self.condition.wait_for(lambda: self.stopping, 18)
                return {"quitting": self.stopping}
            if client != self.client:
                self.client = client
                if not self.browser_tab:
                    self.hwnd = find_window(self.desktop_path)
            if self.browser_tab and focused:
                hwnd = user32.GetForegroundWindow()
                if is_calendar_tab(hwnd):
                    self.hwnd = hwnd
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
