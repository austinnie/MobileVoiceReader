# 训练导出 ONNX 步骤（女声 female + 男声 male）

路线：Piper medium 中文 checkpoint 微调（`phoneme_type=pinyin`，g2pW）
→ Piper `export_onnx` → Sherpa-ONNX v2 配套文件 → 打包 APK。

| 音色 | 数据集 | base checkpoint |
|---|---|---|
| female | `E:\SD_OpenVINO\GPT-SoVITS\female-voice-dataset`（99 wav，约 10.86 分钟） | zh_CN-xiao_ya-medium `epoch=2803-step=437424.ckpt` |
| male | `E:\SD_OpenVINO\GPT-SoVITS\male-voice-dataset`（248 wav，约 13.8 分钟） | zh_CN-chaowen-medium `epoch=1999-step=88000.ckpt` |

checkpoint 在 Hugging Face `rhasspy/piper-checkpoints`，
notebook/shell 里已写好准确下载 URL。

**数据量警告**：Piper 官方小规模微调参考是 0.9–4 小时、2000 epochs；
这里只有十几分钟，音色接近程度不保证。先训一版听样本，
不像再补录音/清洗标注，而不是盲目加 epoch。
标注来自 ASR，英文/数字行（female 48 行、male 58 行）读法不稳定，
prepare 的 report 里有示例，训练前抽查。

## 1. 检查 + 准备（PC 本地）

```bat
cd /d E:\SD_OpenVINO\MobileVoiceReader\mobile
python tools\train_export_onnx.py check --voice all
python tools\train_export_onnx.py prepare --voice all
python tools\train_export_onnx.py train --voice all --emit-only
```

- check：wav 数/总时长/采样率/声道、list 行数、缺失引用、文本长度、
  英文/数字行数、模型/AAR 状态；有错误明确报。
- prepare：`work\<voice>\metadata.csv`（Piper 格式 `文件名|文本`，
  原文本保留，含 `|` 的行替换为空格并计数）、`report.json/md`、
  `<voice>-dataset.zip`（上传 Colab 用）。
- train --emit-only：生成 `work\<voice>\train_colab.ipynb` 与
  `train_linux.sh`（epochs 默认 2000，batch 默认 16；
  `--epochs/--batch-size` 可改）。

## 2. 训练（Colab / Linux GPU，本地不跑）

Colab：新建笔记本上传 `train_colab.ipynb`，运行时选 GPU，
逐格运行；中途上传 `<voice>-dataset.zip`。notebook 会：
装 piper1-gpl `.[train,zh]`、重采样到 22050Hz mono、下载 base
checkpoint、微调、导出 `model.onnx + model.onnx.json` 并下载 zip。

Linux GPU 机：把 dataset zip 解压到 `work/<voice>/` 后跑
`bash work/<voice>/train_linux.sh`（脚本在 piper1-gpl 目录下工作，
路径约定见脚本注释）。

续训：`--model.warmstart_ckpt ...` 换成
`--ckpt_path .../lightning_logs/version_*/checkpoints/last.ckpt`，
且 `--trainer.max_epochs` 包含已训 epoch。

## 3. 导出 Sherpa 配套文件（PC 本地）

Colab 下载的 `<voice>-export.zip` 解压到 `work\<voice>\export\`
（含 `model.onnx`、`model.onnx.json`），然后：

```bat
pip install onnx
python tools\train_export_onnx.py export --voice female --download-support
python tools\train_export_onnx.py export --voice male --download-support
```

export 做：由 config 的 `phoneme_id_map` 生成 `tokens.txt`；
写 ONNX metadata（`model_type=vits, comment=piper, language=Chinese,
voice=zh, version=1, has_espeak=0, has_g2pw=1, n_speakers, sample_rate`，
与官方 `scripts/piper/add_meta_data.py` 一致）；
补 `lexicon.txt + phone/date/number.fst`（`--download-support`
从官方同 base 包抽，或 `--support-dir` 给本地目录）。
本地有 piper_tts 时也可 `--checkpoint <last.ckpt>` 直接导出。

## 4. 打包进 APK + 安装 + 离线测试

```bat
python tools\train_export_onnx.py package --voice female --model-dir work\female\export
python tools\train_export_onnx.py package --voice male --model-dir work\male\export
python tools\download_sherpa_aar.py
cd android
gradlew.bat assembleDebug
E:\Android\Sdk\platform-tools\adb.exe install -r app\build\outputs\apk\debug\app-debug.apk
```

package 校验必需 6 文件并复制到 `assets/model/<voice>/`。
APK 只含 arm64-v8a（POCO M4 Pro），onnx/fst 不压缩。

离线测试：飞行模式 + 关电脑，App 顶部确认 AAR/双模型齐全，
分别选女声/男声朗读，再切系统 TTS 对比；测语速、停止、长文。
