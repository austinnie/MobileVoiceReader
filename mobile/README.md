# mobile/ — 手机离线 APK（完整项目的手机端）

本目录是 MobileVoiceReader 完整项目的手机离线端，与根目录电脑端分工：

- **根目录电脑端**：GPT-SoVITS 克隆音色，合成质量最好，依赖电脑。
- **mobile/（手机离线）**：Piper medium 中文 checkpoint 微调出女声/男声
  轻量模型，Sherpa-ONNX 打包进 APK，手机本地合成，不连电脑。
  音色接近但不等于 GPT-SoVITS。参考 wav 不进 APK，音色学进 `model.onnx`。

## 当前状态（2026-12-30）

- Android 双音色：女声克隆 / 男声克隆 / 系统 TTS 可切换；
  Sherpa 引擎已接 `OfflineTts.generate + AudioTrack`（反射调用，
  无 AAR 时仍可编译运行、系统 TTS 兜底）。
- Sherpa AAR：官方 v2.0.4 static-link 版已下载校验并放入
  `android/app/libs/`（42,076,452 字节，不提交 git）。
- 模型未训练：female 约 10.86 分钟、male 约 13.8 分钟数据，
  远低于 Piper 官方小规模微调参考（0.9–4 小时），音色接近程度不保证。
  训练走 Colab/云端 GPU，本地无独显不硬跑。

## 一条龙命令

```bat
cd /d E:\SD_OpenVINO\MobileVoiceReader\mobile
python tools\train_export_onnx.py check --voice all
python tools\train_export_onnx.py prepare --voice all
python tools\train_export_onnx.py train --voice all --emit-only
```

然后 Colab 分别打开 `work\female\train_colab.ipynb`、
`work\male\train_colab.ipynb`（GPU 运行时），上传对应
`work\<voice>\<voice>-dataset.zip`，逐格运行，下载
`<voice>-export.zip` 回 PC 解压到 `work\<voice>\export\`。

```bat
python tools\train_export_onnx.py export --voice female --download-support
python tools\train_export_onnx.py export --voice male --download-support
python tools\train_export_onnx.py package --voice female --model-dir work\female\export
python tools\train_export_onnx.py package --voice male --model-dir work\male\export
python tools\download_sherpa_aar.py
cd android
gradlew.bat assembleDebug
E:\Android\Sdk\platform-tools\adb.exe install -r app\build\outputs\apk\debug\app-debug.apk
```

`export` 需要 `pip install onnx`（写 tokens/metadata 用；本地无 onnx
时会明确报错）。`--download-support` 从官方同 base 模型包只抽
`lexicon.txt + phone/date/number.fst`，音色模型本身是自己训练的。

## 离线测试

1. 手机开飞行模式，关电脑或断开同一 WiFi。
2. 打开 App，顶部应显示 AAR 已打包、女声/男声模型齐全。
3. 分别选女声克隆、男声克隆，输入一句话朗读；再切系统 TTS 对比。
4. 测语速滑杆、停止按钮、长文分句朗读。

## 目录

```
mobile/
  android/                         Android 工程（arm64-v8a，POCO M4 Pro）
    app/libs/                      Sherpa-ONNX AAR（见其中 README）
    app/src/main/assets/model/
      female/                      女声模型包
      male/                        男声模型包
    app/src/main/java/...          MainActivity / SherpaTtsEngine / SystemTtsEngine
  tools/train_export_onnx.py       check/prepare/train/export/package/download-aar
  tools/download_sherpa_aar.py     AAR 下载+SHA-256 校验
  docs/training.md                 训练导出详细步骤
  work/<voice>/                    prepare/train 产物（不提交 git）
```

## 模型包（每音色一份，Sherpa v2 中文 Piper）

`model.onnx`、`tokens.txt`、`lexicon.txt`、`phone.fst`、`date.fst`、
`number.fst`（必需）；`model.onnx.json` 可选。
Sherpa v2 已移除 espeak-ng，中文靠 lexicon + rule FST，
`espeak-ng-data/`、`dict/` 不需要。

AAR、模型、work/ 都不提交公开仓库（.gitignore 已忽略）。
