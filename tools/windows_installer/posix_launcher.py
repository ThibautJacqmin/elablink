"""Per-user Finder and Linux application-menu launchers for the attachment browser."""

import itertools
import json
import os
from pathlib import Path
import plistlib
import re
import shlex
import sys
import tempfile

import browser_env


_TITLE = "eLabLink Attachment Browser"
_MAC_EXEC = Path("Contents/MacOS/elablink-browser")
_MARKER = "# eLabLink installer configuration: "


def launcher_directory():
    if sys.platform == "darwin":
        return Path.home() / "Applications"
    data = Path(os.environ.get("XDG_DATA_HOME", ""))
    return (data if data.is_absolute() else Path.home() / ".local/share") / "applications"


def _managed_config(target):
    """Recognize our launcher and recover the original configuration path."""
    file = target
    if target.is_symlink():
        return None
    if target.suffix == ".app":
        file = target / _MAC_EXEC
        if (target / "Contents").is_symlink() or file.parent.is_symlink():
            return None
    if file.is_symlink() or not file.is_file():
        return None
    try:
        with file.open(encoding="utf-8") as stream:
            # The marker follows the desktop group header or the executable's shebang.
            if stream.readline(32).rstrip("\n") not in ("[Desktop Entry]", "#!/bin/sh"):
                return None
            line = stream.readline(65536)
            if line.startswith(_MARKER):
                value = json.loads(line[len(_MARKER):])
                if isinstance(value, str) and Path(value).is_absolute():
                    return Path(value)
    except (OSError, ValueError):
        pass
    return None


def shortcut_slot(directory):
    """Reuse an installer-managed slot, even if an earlier fallback name is now free."""
    mac = sys.platform == "darwin"
    stem, suffix = (_TITLE, ".app") if mac else ("elablink-attachments", ".desktop")
    pattern = re.compile(re.escape(stem) + (r"(?: \([0-9]+\))?" if mac else r"(?:-[0-9]+)?") + re.escape(suffix))
    for path in sorted(directory.glob(stem + "*" + suffix), key=lambda p: (len(p.name), p.name)):
        if pattern.fullmatch(path.name):
            previous = _managed_config(path)
            if previous is not None:
                return path, previous
    for index in itertools.count(1):
        extra = "" if index == 1 else (f" ({index})" if mac else f"-{index}")
        path = directory / (stem + extra + suffix)
        if not os.path.lexists(path):
            return path, None


def _desktop_argument(value):
    """Apply freedesktop Exec quoting, then desktop string-value escaping."""
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("The Linux launcher needs paths without control characters.")
    quoted = "".join("\\" + c if c in '"$`\\' else c for c in value)
    return '"' + quoted.replace("\\", "\\\\").replace("%", "%%") + '"'


def publish_shortcut(target, python, env_dir, config):
    """Switch to the verified environment after staging a complete launcher."""
    args = [str(python), *browser_env.launcher_args(env_dir, config)]
    marker = _MARKER + json.dumps(str(config)) + "\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".elablink-setup-", dir=target.parent) as temp:
        staging = Path(temp)
        if target.suffix == ".app":
            staged_exec = staging / _MAC_EXEC
            staged_exec.parent.mkdir(parents=True)
            staged_exec.write_text("#!/bin/sh\n" + marker + "exec " + shlex.join(args) + "\n",
                                   encoding="utf-8", newline="\n")
            staged_exec.chmod(0o755)
            info = {"CFBundleExecutable": _MAC_EXEC.name, "CFBundleIdentifier": "org.elablink.attachment-browser",
                    "CFBundleName": _TITLE, "CFBundlePackageType": "APPL", "CFBundleVersion": "1"}
            (staging / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
            if _managed_config(target) is not None:
                # The bundle metadata stays fixed. Replace just the executable atomically.
                staged_exec.replace(target / _MAC_EXEC)
            else:
                target.mkdir()  # Never replace an unrelated file or bundle.
                try:
                    (staging / "Contents").rename(target / "Contents")
                except BaseException:
                    target.rmdir()
                    raise
        else:
            # Desktop loaders check the executable before expanding %% and some
            # prohibit '=' in its path. Keep the executable token constant and
            # pass user paths as arguments, never as part of the shell program.
            command = " ".join(_desktop_argument(a) for a in ["/bin/sh", "-c", 'exec "$0" "$@"', *args])
            index = re.search(r"-([0-9]+)$", target.stem)
            title = f"{_TITLE} ({index[1]})" if index else _TITLE
            staged_entry = staging / target.name
            staged_entry.write_text("[Desktop Entry]\n" + marker + f"Type=Application\nName={title}\n"
                                    f"Exec={command}\nTerminal=false\nCategories=Science;\n",
                                    encoding="utf-8", newline="\n")
            if _managed_config(target) is None:
                os.link(staged_entry, target)  # Atomic, and fails if another launcher took this name.
            else:
                staged_entry.replace(target)
