# Sherpa-ONNX AAR 放置（app/libs/）

已放入官方预编译 AAR（2026-12-30 下载校验）：

- 文件：`sherpa-onnx-static-link-onnxruntime-2.0.4.aar`
- 来源：https://github.com/k2-fsa/sherpa-onnx/releases/download/v2.0.4/sherpa-onnx-static-link-onnxruntime-2.0.4.aar
- 大小：42,076,452 字节
- SHA-256：`0a8a733aeec4da28f0a22375606ee1c7d8b9c7125babd707a9a0d4e3a3975087`

static-link 版自带 onnxruntime；`app/build.gradle` 已限制
`abiFilters 'arm64-v8a'`（POCO M4 Pro），其它架构原生库不进 APK。

重新下载/校验：

```bat
cd /d E:\SD_OpenVINO\MobileVoiceReader\mobile
python tools\download_sherpa_aar.py
```

没有 AAR 时 APK 也能打包运行（Sherpa 引擎反射调用），
只是克隆音色不可用，自动系统 TTS 兜底。
AAR 不要提交公开仓库（.gitignore 已忽略 *.aar）。
