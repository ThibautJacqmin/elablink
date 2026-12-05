"""Build a desktop browser setup archive from one eLabLink release wheel."""

import argparse
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile


def _windows_zip(staged: Path, source: Path, wheel: Path):
    with ZipFile(staged, "w", ZIP_DEFLATED) as bundle:
        for name in ("Install-eLabLink-Attachment-Browser.cmd", "install_browser.py", "browser_env.py"):
            data = (source / name).read_bytes()
            if name.endswith(".cmd"):
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            bundle.writestr(name, data)
        bundle.write(wheel, wheel.name)


def _posix_archive(staged: Path, source: Path, wheel: Path):
    folder = "eLabLink-Attachment-Browser-Setup"
    starter = "Install-eLabLink-Attachment-Browser.command"
    with tarfile.open(staged, "w:gz") as bundle:
        directory = tarfile.TarInfo(folder)
        directory.type = tarfile.DIRTYPE
        directory.mode = 0o755
        bundle.addfile(directory)
        for name in (starter, "install_browser.py", "browser_env.py", "posix_launcher.py", wheel.name):
            data = wheel.read_bytes() if name == wheel.name else (source / name).read_bytes().replace(b"\r\n", b"\n")
            member = tarfile.TarInfo(f"{folder}/{name}")
            member.mode = 0o755 if name == starter else 0o644
            member.size = len(data)
            bundle.addfile(member, BytesIO(data))


def build(wheel: Path, destination: Path, *, platform: str = "windows") -> Path:
    if not wheel.is_file() or not wheel.match("elablink-*-py3-none-any.whl"):
        raise ValueError("Choose the released elablink-<version>-py3-none-any.whl file.")
    source = Path(__file__).resolve().parent
    destination.mkdir(parents=True, exist_ok=True)
    version = wheel.name.split("-")[1]
    if platform not in ("windows", "posix"):
        raise ValueError(f"Unknown setup platform: {platform}")
    suffix = "Windows-x64.zip" if platform == "windows" else "macOS-Linux.tar.gz"
    target = destination / f"eLabLink-Attachment-Browser-Setup-{version}-{suffix}"
    with NamedTemporaryFile(dir=destination, delete=False) as temporary:
        staged = Path(temporary.name)
    try:
        # Ship only installer code and the supplied wheel. A checkout can contain private configs.
        if platform == "windows":
            _windows_zip(staged, source, wheel)
        else:
            _posix_archive(staged, source, wheel)
        staged.replace(target)
    finally:
        staged.unlink(missing_ok=True)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--platform", choices=("windows", "posix"), default="windows")
    args = parser.parse_args()
    print(build(args.wheel, args.destination, platform=args.platform))
