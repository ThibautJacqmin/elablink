from pathlib import Path
from runpy import run_path

from setuptools import find_packages, setup

BASE_DIR = Path(__file__).resolve().parent
README = (BASE_DIR / "README.md").read_text(encoding="utf-8")

setup(
    name="elablink",
    version=run_path(str(BASE_DIR / "elablink" / "_version.py"))["__version__"],
    description="Python helpers for eLabFTW, Labmate acquisition uploads, and a desktop attachment browser",
    long_description=README,
    long_description_content_type="text/markdown",
    author="Thibaut Jacqmin",
    maintainer="Thibaut Jacqmin",
    url="https://github.com/ThibautJacqmin/eLabLink",
    project_urls={
        "Source": "https://github.com/ThibautJacqmin/eLabLink",
        "Issues": "https://github.com/ThibautJacqmin/eLabLink/issues",
    },
    license_expression="MIT",
    packages=find_packages(include=("elablink", "elablink.*")),
    python_requires=">=3.10",
    install_requires=[
        "elabapi-python>=6.0.1,<7",
        "markdown-it-py>=3,<5",
        "urllib3",
        "tomli; python_version < '3.11'",
    ],
    entry_points={"gui_scripts": ["elablink-attachments=elablink.attachment_browser:main"]},
    extras_require={
        "browser": ["PyQt6>=6.5,<7", "pypdfium2>=4,<6"],
        "labmate": ["labmate>=0.10.10", "matplotlib"],
        "docs": ["Sphinx>=8.2,<9", "sphinx-rtd-theme>=3.1,<4"],
    },
)
