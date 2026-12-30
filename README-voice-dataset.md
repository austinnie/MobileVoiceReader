# 语音数据集流水线 + GPT-SoVITS 训练

## female-voice-dataset 当时是怎么生成的
结构: `female-voice-dataset/wavs/f_0001.wav...f_0099.wav`(99段, 32kHz单声道)
+ `female.list`(每行 `wavs/f_0001.wav|female|ZH|标注文本`)。
做法就是: 长录音(女声完整版51.6分钟)切成几秒一段 + ASR转写标注 + 生成list。
现在这套流程固化成了 `make_voice_dataset.py`, 以后任何人声都复用。

## 目录分工(重要)
- 脚本/执行目录: `E:\SD_OpenVINO\MobileVoiceReader`（make_voice_dataset.py、train_voice.py、本 README 都在这里，在这里执行）
- 数据/训练目录: `E:\SD_OpenVINO\GPT-SoVITS`（源音频、male/female-voice-dataset、完整包 GPT-SoVITS-v2pro-20250604、训练权重）
- 推理目录: `E:\SD_OpenVINO\GPT-SoVITS-CPUFast`（只跑 api_v2 9881 推理，**不放数据集、不训练**）

## make_voice_dataset.py 用法(本地)
依赖: Python 3.10+, ffmpeg 在 PATH。
```bat
pip install faster-whisper
cd /d E:\SD_OpenVINO\MobileVoiceReader
python make_voice_dataset.py
```
默认输入 `GPT-SoVITS\男声完整版 14.1分钟`、输出 `GPT-SoVITS\male-voice-dataset`，可用 --input/--out 改。
- 默认 whisper base 模型(CPU); 标注质量优先加 `--model small`(慢一些)。
- 已有转写结果可 `--segments-json segments.json` 跳过转写。
- 输出: `<out>/wavs/*.wav`(32k单声道) + `<out>/<speaker>.list` + `segments.json`。
- 训练前抽查 .list: 删掉标注明显错误/有他人声音/噪音大的行(连 wav 一起删或只删行)。

## 男声数据集(已生成)
`male-voice-dataset.zip`: 248段, 约13.8分钟, male.list 已标注(base模型, 有错字, 建议抽查)。
解压到 `E:\SD_OpenVINO\GPT-SoVITS\male-voice-dataset\`。

## 训练流水线 train_voice.py(推荐)
注意: `GPT-SoVITS-CPUFast` 是推理版, 训练入口已删; 训练用完整包
`GPT-SoVITS-v2pro-20250604`(runtime/python.exe), 产物权重给 CPUFast 推理。
```bat
cd /d E:\SD_OpenVINO\MobileVoiceReader
python train_voice.py check
python train_voice.py all --dry-run
python train_voice.py all
```
脚本在 MobileVoiceReader 执行，默认自动指向 GPT-SoVITS 的数据集和完整包训练，CPUFast 只推理。
- all = 数据集格式化(1a文本/1b HuBERT+SV/1c语义) + SoVITS(s2, 默认8 epoch)
  + GPT(s1, 默认15 epoch) + deploy 打印 voices.json 片段。
- 断点续跑: 状态 `GPT-SoVITS-v2pro-20250604/logs/male/pipeline_state.json`,
  已完成步骤自动跳过, `--force` 重跑; 日志同目录 `train_voice.log`。
- 分步: `prepare` / `sovits --sovits-epochs 8` / `gpt --gpt-epochs 15` / `deploy`。
- CPU 无独显训练很慢: batch 默认2, fp16关; 可 `--batch-size 4` 试内存。
- male-voice-dataset.zip 存在时自动解压。

## 下一步: GPT-SoVITS 训练(WebUI 备选)
本地 CPU 训练很慢, 推荐沿用女声的路线(云端GPU/Colab 或本地 WebUI):
1. 打开 GPT-SoVITS WebUI(整合包 `GPT-SoVITS-v2pro-20250604` 的启动脚本), 进「GPT-SoVITS-TTS」训练页。
2. 实验名填 `male`; 标注文件选 `male-voice-dataset\male.list`; 音频目录选 `male-voice-dataset\wavs`。
3. 先跑「1-数据集格式化」(文本/BERT/HuBERT/语义token 四步), 全部完成无报错。
4. SoVITS 训练: batch 依显存, epoch 先 8~12(女声 e8 效果可参考); GPT 训练: epoch 先 15(女声 e15)。
5. 产物: `GPT_weights_v2Pro/male-e15.ckpt` + `SoVITS_weights_v2Pro/male_e8_s*.pth`(路径以 WebUI 实际输出为准)。
6. 把权重路径 + 一段参考 wav(从 wavs 里挑清晰的, 如 m_0001.wav)+ 对应标注文本, 填进 MobileVoiceReader 的 `voices.json` 第二人条目, `enabled:true`, 重启即可切换男声。

注意: 权重和克隆音频不要提交公开仓库。
