# 模型放置（assets/model/）

训练导出的 Sherpa-ONNX / VITS 模型文件放这里，打包时进 APK：

| 文件 | 必需 | 说明 |
|---|---|---|
| `model.onnx` | 是 | VITS ONNX 模型（中文约 60–120MB，量化后更小） |
| `tokens.txt` | 是 | token 表，与模型配套 |
| `lexicon.txt` | 视模型 | 中文 VITS 常用 |
| `dict/` | 视模型 | jieba 词典目录（部分中文模型需要） |
| `espeak-ng-data/` | 视模型 | Piper 类模型需要 |

注意：
- 文件名必须与上表一致，App 启动时会检查并显示缺什么。
- 模型与克隆音频不要提交公开仓库（.gitignore 已忽略 *.onnx）。
- 参考 wav 本身不进 APK：音色在训练时已学进 model.onnx。
