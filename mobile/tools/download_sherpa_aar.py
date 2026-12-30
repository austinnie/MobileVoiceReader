#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""下载 Sherpa-ONNX v2.0.4 Android AAR 到 android/app/libs/ 并校验 SHA-256。

官方 release 资产（2026-12-09，v2.0.4）：
  sherpa-onnx-static-link-onnxruntime-2.0.4.aar
  42,076,452 bytes
  sha256 0a8a733aeec4da28f0a22375606ee1c7d8b9c7125babd707a9a0d4e3a3975087
static-link 版自带 onnxruntime，arm64-v8a 原生库在包内；
build.gradle 已限制 abiFilters arm64-v8a（POCO M4 Pro）。
AAR 不提交 git。
"""
import hashlib
import shutil
import sys
import urllib.request
from pathlib import Path

NAME = "sherpa-onnx-static-link-onnxruntime-2.0.4.aar"
URL = "https://github.com/k2-fsa/sherpa-onnx/releases/download/v2.0.4/" + NAME
SIZE = 42076452
SHA256 = "0a8a733aeec4da28f0a22375606ee1c7d8b9c7125babd707a9a0d4e3a3975087"
DEST = (Path(__file__).resolve().parent.parent
        / "android" / "app" / "libs" / NAME)


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    force = "--force" in sys.argv
    if DEST.exists() and not force and sha256_of(DEST) == SHA256:
        print(f"AAR 已就绪且校验通过: {DEST} {DEST.stat().st_size}")
        return 0
    DEST.parent.mkdir(parents=True, exist_ok=True)
    tmp = DEST.with_suffix(".aar.part")
    print(f"download {URL}\n      -> {DEST}")
    req = urllib.request.Request(URL, headers={"User-Agent": "MobileVoiceReader"})
    with urllib.request.urlopen(req) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f, length=1024 * 1024)
    size, digest = tmp.stat().st_size, sha256_of(tmp)
    print(f"downloaded {size} bytes sha256={digest}")
    if size != SIZE or digest != SHA256:
        print(f"校验失败：期望 {SIZE} / {SHA256}，保留 {tmp} 排查", file=sys.stderr)
        return 1
    tmp.replace(DEST)
    print("AAR 就绪，下一步 cd android && gradlew.bat assembleDebug")
    return 0


if __name__ == "__main__":
    sys.exit(main())
