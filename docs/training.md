# 训练导出 ONNX 步骤

## 1. 数据集（已有）

FemaleReader 的 `make_voice_dataset.py` 产物即可复用：
`E:\SD_OpenVINO\GPT-SoVITS\female-voice-dataset`（wavs/ + female.list），
男声同理 `male-voice-dataset`。5–15 分钟干净单人语音够轻量 VITS。

检查：

```bat
cd /d E:\SD_OpenVINO\MobileVoiceReader
python tools\train_export_onnx.py check --dataset E:\SD_OpenVINO\GPT-SoVITS\female-voice-dataset
```

## 2. 训练 VITS（TODO 接入）

- 配方参考 sherpa-onnx / icefall 的 VITS 中文训练，或 Piper 训练流程。
- 本地无独显，CPU 训练很慢，建议云端 GPU（与女声 GPT-SoVITS 同路线）。
- `tools/train_export_onnx.py` 的 prepare/train/export 目前是占位，
  未实现会明确报错；接入时按所选配方补齐。

## 3. 导出

产物至少：`model.onnx` + `tokens.txt`，中文常加 `lexicon.txt`（及 dict/）。
可做 INT8 量化减小体积、加快手机推理。

## 4. 打包进 APK

```bat
python tools\train_export_onnx.py package --model-dir <导出目录>
cd android
gradlew.bat assembleDebug
```

同时确认 Sherpa AAR 已放 `android/app/libs/`，并把
`SherpaTtsEngine.speak()` 的 TODO 接上 OfflineTts.generate + AudioTrack。
