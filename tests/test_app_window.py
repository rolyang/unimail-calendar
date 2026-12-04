import io
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "UniMail/app"))
from app_window import AppWindow
from tray import Tray


class TrayWindowTests(unittest.TestCase):
    def setUp(self):
        self.launch = Mock()
        self.window = AppWindow("http://127.0.0.1:12345/#test", self.launch)
        self.find = self.enterContext(patch("app_window.find_window", return_value=None))
        self.native = self.enterContext(patch("app_window.user32"))

    def tray(self, *commands):
        tray = Tray(self.window.activate, Mock(), Mock())
        tray.proc = SimpleNamespace(stdout=io.StringIO("\n".join(commands)))
        tray.read()

    def test_repeated_tray_clicks_focus_then_reopen_once_after_close(self):
        self.tray("open", "open", "open")
        self.launch.assert_called_once()
        self.find.return_value = 123
        self.window.pulse("first", 1)
        self.native.IsIconic.return_value = True
        self.tray("open", "open")
        self.native.SetForegroundWindow.assert_called_with(123)
        self.native.ShowWindowAsync.assert_called_with(123, 9)
        self.window.closed("first", 1)
        self.find.return_value = None
        self.tray("open")
        self.window.closed("first", 1)  # Delayed close from the old UI.
        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(lambda _: self.window.activate(), range(10)))
        self.assertEqual(self.launch.call_count, 2)

    def test_notification_targets_survive_clicks_and_use_existing_window(self):
        self.tray("open", "mail 42", "open")
        self.assertEqual(self.window.pulse("page", 1)["mail"], 42)
        self.tray("mail 0")
        self.assertEqual(self.window.pulse("page", 1)["mail"], 0)
        self.launch.assert_called_once()

    def test_retry_after_startup_failure_or_destroyed_native_window(self):
        with patch("app_window.time.monotonic", return_value=100):
            self.window.activate()
        with patch("app_window.time.monotonic", return_value=131):
            self.window.activate()
        self.find.return_value = 123
        self.window.pulse("page", 2)
        self.find.return_value = None
        self.native.IsWindow.return_value = False
        self.tray("open", "open")
        self.assertEqual(self.launch.call_count, 3)
