"""Offline checks for the macOS and Linux attachment browser launchers."""

import json
import os
from pathlib import Path
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch


INSTALLER = Path(__file__).resolve().parents[1] / "tools/windows_installer"
if not (INSTALLER / "posix_launcher.py").is_file():
    raise unittest.SkipTest("The browser installer sources are unavailable")
with patch.object(sys, "path", [str(INSTALLER), *sys.path]):
    import posix_launcher as launch


class PosixLauncherTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.environment = self.root / "private env"
        self.python = self.environment / "bin/python"
        self.config = self.root / "my lab's 100% sample.conf"
        self.config.write_text("API_KEY=not-in-launcher\n", encoding="utf-8")

    def test_application_locations(self):
        with patch.object(Path, "home", return_value=self.root):
            with patch.object(sys, "platform", "darwin"):
                self.assertEqual(launch.launcher_directory(), self.root / "Applications")
            with patch.object(sys, "platform", "linux"):
                for value in ("", "relative/path", str(self.root / "XDG data")):
                    with self.subTest(value=value), patch.dict(os.environ, XDG_DATA_HOME=value):
                        expected = Path(value) if value and Path(value).is_absolute() else self.root / ".local/share"
                        self.assertEqual(launch.launcher_directory(), expected / "applications")

    def test_reuse_upgrade_and_conflicting_applications(self):
        for system in ("darwin", "linux"):
            with self.subTest(system=system), patch.object(sys, "platform", system):
                directory = self.root / system
                directory.mkdir()
                original, previous = launch.shortcut_slot(directory)
                self.assertIsNone(previous)
                if system == "darwin":
                    original.mkdir()
                else:
                    original.touch()
                target, _ = launch.shortcut_slot(directory)
                self.assertNotEqual(target, original)
                with self.assertRaises(FileExistsError):
                    launch.publish_shortcut(original, self.python, self.environment, self.config)
                launch.publish_shortcut(target, self.python, self.environment, self.config)
                if system == "linux":
                    self.assertIn("Name=eLabLink Attachment Browser (2)", target.read_text().splitlines())
                if system == "darwin":
                    original.rmdir()
                else:
                    original.unlink()
                self.assertEqual(launch.shortcut_slot(directory), (target, self.config))
                second = self.root / "another config.conf"
                second.touch()
                launch.publish_shortcut(target, self.python, self.environment, second)
                self.assertEqual(launch.shortcut_slot(directory), (target, second))

    def test_mac_bundle_contents_and_argument_roundtrip(self):
        with patch.object(sys, "platform", "darwin"):
            target, _ = launch.shortcut_slot(self.root)
        launch.publish_shortcut(target, self.python, self.environment, self.config)
        info = plistlib.loads((target / "Contents/Info.plist").read_bytes())
        program = target / "Contents/MacOS" / info["CFBundleExecutable"]
        content = program.read_text(encoding="utf-8")
        self.assertNotIn("not-in-launcher", content)
        self.assertEqual(info["CFBundlePackageType"], "APPL")
        self.assertEqual(shlex.split(content.splitlines()[-1]),
                         ["exec", str(self.python), *launch.browser_env.launcher_args(self.environment, self.config)])
        if os.name == "posix":
            self.assertTrue(os.access(program, os.X_OK))

    def test_linux_desktop_argument_escaping(self):
        quote = launch._desktop_argument
        self.assertEqual(quote('100% "data"'), r'"100%% \\"data\\""')
        self.assertEqual(quote(r"a\b$c`"), r'"a\\\\b\\$c\\`"')
        with self.assertRaises(ValueError):
            quote("/a\nb")

    @unittest.skipUnless(os.name == "posix", "requires POSIX process launching")
    def test_launch_real_process_with_unusual_config_path(self):
        output = self.root / "result"
        config = self.root / 'tests %f 100% "quoted" $cash `jobs` \\ experiment.conf'
        config.touch()
        recorder = self.root / "test entry.py"
        interpreter = self.root / 'private 20% "$env" `version` python'
        interpreter.symlink_to(sys.executable)
        recorder.write_text("import json, sys\nfrom pathlib import Path\n"
                            f"output = Path({str(output)!r})\n"
                            "stage = output.with_suffix('.tmp')\n"
                            "stage.write_text(json.dumps(sys.argv[1:]))\n"
                            "stage.replace(output)\n", encoding="utf-8")
        args = ["-I", str(recorder), "--config-path", str(config)]
        native_mac = sys.platform == "darwin"
        systems = ["darwin"]
        if sys.platform.startswith("linux") and shutil.which("gio"):
            systems.append("linux")
        for system in systems:
            with self.subTest(system=system), patch.object(sys, "platform", system), \
                    patch.object(launch.browser_env, "launcher_args", return_value=args):
                target, _ = launch.shortcut_slot(self.root)
                launch.publish_shortcut(target, interpreter, self.environment, config)
                if system == "darwin" and native_mac:
                    subprocess.run(["/usr/bin/open", "-n", "-W", str(target)], check=True, timeout=30)
                elif system == "darwin":
                    subprocess.run([str(target / launch._MAC_EXEC)], check=True, timeout=15)
                else:
                    subprocess.run(["gio", "launch", str(target)], check=True, timeout=15)
                deadline = time.monotonic() + 10
                while not output.exists() and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertEqual(json.loads(output.read_text()), args[-2:])
                output.unlink()
