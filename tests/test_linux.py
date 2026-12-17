import os
import unittest
from unittest.mock import patch

from jarvis import linux, windows


class LinuxTests(unittest.TestCase):
    @patch("platform.freedesktop_os_release")
    def test_distro(self, release):
        for key, name in [
            ("fedora", "Fedora"),
            ("cachyos", "CachyOS"),
            ("arch", "Arch Linux"),
            ("endeavouros", "EndeavourOS"),
            ("other", "Linux"),
        ]:
            release.return_value = {"ID": key}
            self.assertEqual(linux.distribution(), name)
        release.return_value = {"ID": "fedora", "VARIANT_ID": "kinoite"}
        self.assertEqual(linux.distribution(), "Fedora Kinoite")
        release.side_effect = OSError
        self.assertEqual(linux.distribution(), "Linux")

    @patch("sys.platform", "linux")
    @patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": ""})
    def test_wayland(self):
        self.assertTrue(linux.wayland())
        with self.assertRaisesRegex(ValueError, "Wayland"):
            windows.adapter()
        os.environ["XDG_SESSION_TYPE"] = "x11"
        self.assertFalse(linux.wayland())
        os.environ["WAYLAND_DISPLAY"] = "wayland-0"
        self.assertTrue(linux.wayland())

    @patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "KDE"})
    @patch("jarvis.linux.shutil.which", return_value="/usr/bin/test")
    @patch("jarvis.linux.subprocess.Popen")
    def test_plasma(self, popen, which):
        linux.desktop("открой редактор")
        self.assertEqual(popen.call_args.args[0], ["kate"])
        linux.desktop("открой калькулятор")
        self.assertEqual(popen.call_args.args[0], ["kcalc"])
        which.side_effect = lambda name: name == "kwrite"
        linux.desktop("открой редактор")
        self.assertEqual(popen.call_args.args[0], ["kwrite"])
