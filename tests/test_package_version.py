"""Check the version users see when they import the installed wheel."""

from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
import unittest

import elablink


class PackageVersionTests(unittest.TestCase):
    def test_imported_version_matches_installed_wheel(self):
        try:
            wheel = distribution("elablink")
        except PackageNotFoundError:
            self.skipTest("Requires an installed eLabLink wheel")
        installed_init = Path(wheel.locate_file("elablink/__init__.py")).resolve()
        if installed_init != Path(elablink.__file__).resolve():
            self.skipTest("The imported source checkout is separate from the installed wheel")
        self.assertEqual(elablink.__version__, wheel.version)
