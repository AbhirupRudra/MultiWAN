#!/usr/bin/env python3
"""Build a standalone single-file executable (no Python needed) for the current OS."""

import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCRIPT = ROOT / "multiwan_downloader.py"


def main() -> None:
    os_tag = platform.system().lower()
    if os_tag == "windows":
        name = "multiwan-windows"
    elif os_tag == "darwin":
        name = "multiwan-macos"
    else:
        name = f"multiwan-{os_tag}"

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile",
        "--console",
        "--clean",
        "--name", name,
        "--distpath", str(ROOT / "dist"),
        str(SCRIPT),
    ]
    print("Running:", " ".join(cmd))
    subprocess.check_call(cmd)
    ext = ".exe" if os_tag == "windows" else ""
    print(f"\nBuilt standalone executable: {ROOT / 'dist' / (name + ext)}")


if __name__ == "__main__":
    main()
