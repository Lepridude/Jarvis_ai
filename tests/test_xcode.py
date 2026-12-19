import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

import install


class XcodeInstaller(unittest.TestCase):
    def setUp(self):
        checkout = tempfile.TemporaryDirectory(prefix="Jarvis AI ")
        self.addCleanup(checkout.cleanup)
        self.root = Path(checkout.name)
        self.project = self.root / "JarvisAI.xcodeproj"
        self.project.mkdir()
        (self.project / "project.pbxproj").touch()
        self.python = self.root / ".venv/bin/python"
        self.python.parent.mkdir(parents=True)
        self.python.touch()

    def run_installer(self, *args, platform="darwin"):
        with (
            patch.object(sys, "argv", ["install.py", *args]),
            patch.object(sys, "platform", platform),
            patch.object(install, "ROOT", self.root),
            patch("install.os.chdir"),
            patch("install.subprocess.run") as run,
            patch("install.venv.create") as create,
            patch("install.shortcut") as shortcut,
        ):
            install.main()
            create.assert_not_called()
            return run, shortcut

    def test_prepare_and_open_checkout_with_spaces(self):
        run, shortcut = self.run_installer("--xcode")
        shortcut.assert_not_called()
        self.assertEqual(
            run.call_args_list,
            [
                call(
                    [
                        str(self.python),
                        "-m",
                        "pip",
                        "install",
                        "-r",
                        "requirements.txt",
                    ],
                    check=True,
                ),
                call([str(self.python), "-m", "jarvis.voice"], check=True),
                call([str(self.python), "-m", "jarvis.speech"], check=True),
                call(["/usr/bin/open", "-a", "Xcode", str(self.project)], check=True),
            ],
        )

    def test_normal_install_keeps_shortcut(self):
        run, shortcut = self.run_installer("--no-start")
        shortcut.assert_called_once_with(self.python)
        self.assertEqual(run.call_count, 3)

    def test_reject_unsupported_environment_before_setup(self):
        with patch("sys.stderr"), self.assertRaises(SystemExit):
            self.run_installer("--xcode", platform="linux")
