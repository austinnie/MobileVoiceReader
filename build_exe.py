#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 female_reader.py 打包成双击运行的 FemaleReader.exe(PyInstaller)。
用法: python build_exe.py
产物: dist/FemaleReader.exe,同时复制一份到本目录根下。
"""
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("安装 PyInstaller…")
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "pyinstaller"])
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile", "--noconsole",
        "--name", "FemaleReader",
        "--distpath", str(HERE / "dist"),
        "--workpath", str(HERE / "build"),
        "--specpath", str(HERE),
        str(HERE / "female_reader.py"),
    ]
    print("打包中…")
    subprocess.check_call(cmd, cwd=str(HERE))
    exe = HERE / "dist" / "FemaleReader.exe"
    shutil.copy2(exe, HERE / "FemaleReader.exe")
    print(f"完成: {HERE / 'FemaleReader.exe'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
