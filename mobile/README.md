# mobile/ — 手机离线 APK（完整项目的手机端）

本目录是 MobileVoiceReader 完整项目的手机离线端，与根目录电脑端分工：

- **根目录电脑端**：GPT-SoVITS 克隆音色，合成质量最好，依赖电脑。
- **mobile/（手机离线）**：Sherpa-ONNX / VITS 轻量模型打包进 APK，
  手机本地合成，不连电脑。音色是重新训练导出的轻量模型，接近但不等于 GPT-SoVITS。
  参考 wav 不进 APK，音色在训练时学进 `model.onnx`。

## 当前状态

- Android 工程骨架完整，可直接打包 APK（原生 Java，无 AndroidX）。
- 无模型/AAR 时自动用系统 TTS 兜底（通用中文女声，需手机装中文离线语音包）。
- 克隆音色需两步：放入 Sherpa AAR + 放入训练导出的 ONNX 模型，再接入 OfflineTts 调用。

## 打包 APK

```bat
cd /d E:\SD_OpenVINO\MobileVoiceReader\mobile\android
gradlew.bat assembleDebug
```

产物：`app\build\outputs\apk\debug\app-debug.apk`，传到手机安装，
或 `adb install -r app\build\outputs\apk\debug\app-debug.apk`。

环境：JDK 17+、Android SDK（local.properties 指向 E:\\Android\\Sdk）、
compileSdk 35 / minSdk 26，Gradle wrapper 已就位。

## 目录

```
mobile/
  android/                 Android 工程
    app/libs/              放 Sherpa-ONNX AAR（见其中 README）
    app/src/main/assets/model/  放 model.onnx + tokens.txt（见其中 README）
    app/src/main/java/...  MainActivity / SherpaTtsEngine / SystemTtsEngine
  tools/train_export_onnx.py  训练导出流水线骨架
  docs/training.md         训练导出步骤说明
```

## 模型与 AAR 放置

- AAR：sherpa-onnx GitHub Releases 下载 Android 预编译 AAR → `android/app/libs/`
- 模型：`model.onnx` + `tokens.txt`（+ lexicon.txt 等）→ `android/app/src/main/assets/model/`
- 两者都不提交公开仓库（.gitignore 已忽略）。

## 训练导出

见 `docs/training.md`。简版：已有数据集（wavs + *.list）→ VITS 训练（云端 GPU）
→ 导出 ONNX → `python tools\train_export_onnx.py package --model-dir <导出目录>`
→ 重新打包 APK。
