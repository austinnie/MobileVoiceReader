# 模型放置（assets/model/female 与 assets/model/male）

每音色一个目录，Sherpa-ONNX v2 中文 Piper 模型包：

| 文件 | 必需 | 说明 |
|---|---|---|
| `model.onnx` | 是 | 自己微调导出的 VITS ONNX（已写 Sherpa metadata） |
| `tokens.txt` | 是 | 由 Piper config 的 phoneme_id_map 生成 |
| `lexicon.txt` | 是 | 中文 g2pW lexicon（Sherpa v2 靠它查发音） |
| `phone.fst` / `date.fst` / `number.fst` | 是 | 数字/日期/电话文本规范化 rule FST |
| `model.onnx.json` | 否 | Piper config，留作排查 |

Sherpa v2 已移除 espeak-ng/piper-phonemize，`espeak-ng-data/`、
`dict/` 不需要（package 遇到会兼容复制，App 不传）。

不要手动摆文件，用流水线：

```bat
cd /d E:\SD_OpenVINO\MobileVoiceReader\mobile
python tools\train_export_onnx.py package --voice female --model-dir work\female\export
python tools\train_export_onnx.py package --voice male --model-dir work\male\export
```

模型与克隆音频不要提交公开仓库。参考 wav 不进 APK：
音色在训练时已学进 model.onnx。
