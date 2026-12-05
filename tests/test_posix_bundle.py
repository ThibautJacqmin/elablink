"""Verify the shipped macOS/Linux browser setup archive and shell entry point."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest


INSTALLER = Path(__file__).resolve().parents[1] / "tools" / "windows_installer"
FOLDER = "eLabLink-Attachment-Browser-Setup"
STARTER = "Install-eLabLink-Attachment-Browser.command"


@unittest.skipUnless((INSTALLER / "build_zip.py").is_file(), "Installer sources are unavailable")
class PosixBundleTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="browser setup ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.wheel = self.root / "elablink-1.0.0rc2-py3-none-any.whl"
        self.wheel.write_bytes(b"wheel bytes including CRLF\r\n")
        subprocess.run([sys.executable, "-I", str(INSTALLER / "build_zip.py"),
                        str(self.wheel), str(self.root), "--platform", "posix"],
                       check=True, capture_output=True)
        self.archive = self.root / "eLabLink-Attachment-Browser-Setup-1.0.0rc2-macOS-Linux.tar.gz"

    def test_bundle_contains_original_wheel_and_portable_installers(self):
        scripts = (STARTER, "install_browser.py", "browser_env.py", "posix_launcher.py")
        with tarfile.open(self.archive, "r:gz") as archive:
            self.assertEqual(set(archive.getnames()), {
                FOLDER, *(f"{FOLDER}/{name}" for name in (*scripts, self.wheel.name)),
            })
            self.assertTrue(archive.getmember(FOLDER).isdir())
            for name in scripts:
                member = archive.getmember(f"{FOLDER}/{name}")
                self.assertTrue(member.isfile())
                self.assertEqual(member.mode, 0o755 if name == STARTER else 0o644)
                self.assertEqual(archive.extractfile(member).read(),
                                 (INSTALLER / name).read_bytes().replace(b"\r\n", b"\n"))
            self.assertEqual(archive.extractfile(f"{FOLDER}/{self.wheel.name}").read(), self.wheel.read_bytes())

    @unittest.skipUnless(os.name == "posix", "The .command entry point requires a POSIX host")
    def test_extracted_command_finds_its_bundle_and_preserves_arguments(self):
        with tarfile.open(self.archive, "r:gz") as archive:
            # The archive is generated above from this checkout.
            archive.extractall(self.root)
        bundle = self.root / FOLDER
        (bundle / "install_browser.py").write_text(
            "import json, sys\nprint(json.dumps([sys.flags.isolated, *sys.argv[1:]]))\n", encoding="utf-8")
        args = ["--config-path", str(self.root / "lab's config & notes.conf")]
        for starter in ([str(bundle / STARTER)], ["/bin/sh", str(bundle / STARTER)]):
            with self.subTest(starter=starter):
                result = subprocess.run([*starter, *args], cwd=self.root, text=True, capture_output=True, check=True)
                self.assertEqual(json.loads(result.stdout), [1, *args])
