# MobileVoiceReader — 本地多音色朗读工具（电脑 + 手机完整项目）

用本地 [GPT-SoVITS](https://github.com/RVC-Boss/GPT-SoVITS) 训练好的声音（女声 / 男声 / 更多人）朗读任意文字。
一个完整项目，三种用法：电脑端选中文字按快捷键朗读；手机浏览器 / 壳 APK 连电脑合成、边合成边播；
`mobile/` 手机离线 APK（Sherpa-ONNX / VITS 轻量模型打包进 APK，不连电脑）。读完自动合并成一个 mp3 保存（电脑合成时）。

> 本项目是完整项目目录 `E:\SD_OpenVINO\MobileVoiceReader`，电脑端功能源自 FemaleReader 并在此继续；
> 原 `E:\SD_OpenVINO\FemaleReader` 目录保持不变，两边互不影响。

## 项目结构

```
MobileVoiceReader/
  female_reader.py                      电脑端朗读（多音色、快捷键、合并 mp3）
  voices.json                           多音色配置（女声 / 男声 / 更多人）
  mobile_server.py / mobile_web.html    手机 WebUI（电脑跑 9882，手机浏览器访问）
  android/                              壳 APK（连电脑合成 + 系统离线 TTS）
  mobile/                               手机离线 APK（Sherpa-ONNX / VITS，不连电脑）
    android/                            离线 APK 工程
    tools/train_export_onnx.py          轻量模型训练导出流水线骨架
    docs/training.md                    训练导出说明
  make_voice_dataset.py                 数据集切分 + ASR 标注流水线
  train_voice.py                        GPT-SoVITS 训练流水线
  build_exe.py                          打包电脑端 exe
```

> ⚠️ 本仓库只含工具本身，**不含语音模型权重、参考音频和训练数据**。
> 声音模型需要你自己用 GPT-SoVITS 训练/准备，见下方「训练流水线」。请只使用你有权使用的声音。

## 功能

### 电脑端（female_reader.py）

- **多音色切换**：`voices.json` 配置多个音色（默认女声、male 男声等），窗口下拉切换，保存设置；切换时自动调用 api_v2 加载对应 GPT / SoVITS 权重
- **选中即读**：任何窗口选中文字，按快捷键直接朗读
- **剪贴板朗读**：复制好的文字一键朗读
- **输入框朗读**：粘贴长文朗读，自动按句分段（每段 ≤120 字）、边播边预合成下一段
- **选段朗读**：长文「拆分预览」显示编号段落，可选从任意一段开始读到结尾
- **语气切换**：正常 / 撒娇 / 生气 / 开心 / 温柔 / 严肃 / 难过（语速 + 采样温度 + ffmpeg 变调/音量 + 标点风格组合）
- **语速调节**：滑杆调整，音色 / 语气 / 语速都会保存
- **自动合并 mp3**：朗读结束或中途停止后，已朗读各段自动合并成 mp3（段间 250ms 停顿）保存到 `output/`
- **失败自愈**：合成 400 时自动降级重试、拆分重试，一段失败不影响后面
- **inbox 自动朗读**（可选）：外部程序写入 `female_reader_inbox.txt` 自动朗读
- **引擎自动拉起**：GPT-SoVITS api_v2（CPUFast，`127.0.0.1:9881`）没启动时自动无窗口启动

### 手机 WebUI（mobile_server.py + mobile_web.html）

电脑跑局域网服务，手机浏览器打开即可用，不用装 App：

```bat
cd /d E:\SD_OpenVINO\MobileVoiceReader
python mobile_server.py
```

- 手机与电脑同一 WiFi，浏览器打开启动日志里的 `http://电脑IP:9882`
- **音色选择**（从电脑拉取 voices.json）、语气、语速、段落预览与选段朗读
- **边合成边播**：逐段合成、逐段播放并预取下一段，长文不用等全部合成完；可停止
- 合成完成后可**保存完整 mp3** 到手机
- ⚠️ 9882 无鉴权，只限局域网，不要映射到公网

### 壳 APK（android/）

原生 WebView 壳，体积很小（几十 KB），两种模式：

- **电脑合成模式**：连电脑 9882 服务，用克隆音色（女声/男声）朗读，可保存 mp3
- **手机离线 TTS 模式**：Android 系统中文女声，不连电脑、不耗流量（通用音色，不是克隆音色，不能保存 mp3；需手机已装中文离线语音包）

打包：

```bat
cd /d E:\SD_OpenVINO\MobileVoiceReader\android
gradlew.bat assembleDebug
```

产物 `app\build\outputs\apk\debug\app-debug.apk`，传到手机安装或 `adb install -r`。细节见 [README-mobile.md](README-mobile.md)。

### 手机离线 APK（mobile/）

补齐手机端能力：Sherpa-ONNX / VITS 轻量模型打包进 APK，手机本地合成，不连电脑、不耗流量。
音色是重新训练导出的轻量模型，接近但不等于 GPT-SoVITS；参考 wav 不进 APK，音色在训练时学进 `model.onnx`。
无模型/AAR 时自动用系统 TTS 兜底（通用中文女声）。

打包：

```bat
cd /d E:\SD_OpenVINO\MobileVoiceReader\mobile\android
gradlew.bat assembleDebug
```

产物 `app\build\outputs\apk\debug\app-debug.apk`。模型与 AAR 放置、训练导出见 [mobile/README.md](mobile/README.md) 与 [mobile/docs/training.md](mobile/docs/training.md)。

## 多音色配置 voices.json

```json
{
  "voices": [
    {
      "name": "默认女声",
      "ref_audio": "E:\\...\\female-voice-dataset\\wavs\\f_0063.wav",
      "ref_text": "参考音频对应的文字",
      "ref_lang": "zh"
    },
    {
      "name": "male",
      "ref_audio": "E:\\...\\male-voice-dataset\\wavs\\m_0017.wav",
      "ref_text": "参考音频对应的文字",
      "ref_lang": "zh",
      "gpt_weights": "E:\\...\\GPT_weights_v2Pro\\male-e12.ckpt",
      "sovits_weights": "E:\\...\\SoVITS_weights_v2Pro\\male_e8_s984.pth",
      "enabled": true
    }
  ]
}
```

- 默认音色可不写权重（api_v2 启动时已加载）；其他音色写 `gpt_weights` / `sovits_weights`，切换时自动加载
- `enabled: false` 的条目不显示；相对路径按程序目录解析
- 参考音频选 3–10 秒干净人声，文本与音频严格对应，否则开头可能串出参考内容
- `voices.json` 须与 exe 同目录；含本地绝对路径，公开提交前注意

## 训练流水线（新声音）

从一段长录音到可切换的新音色，两条 py 流水线，都在 MobileVoiceReader 目录执行：

```bat
cd /d E:\SD_OpenVINO\MobileVoiceReader
:: 1. 切分 + ASR 标注 + 生成数据集（wavs/ + .list）
python make_voice_dataset.py --input "某人完整版.wav" --out "E:\SD_OpenVINO\GPT-SoVITS\someone-voice-dataset" --speaker someone --prefix s
:: 2. 数据集格式化 + SoVITS / GPT 训练（断点续跑）
python train_voice.py check
python train_voice.py all --dry-run
python train_voice.py all
```

- 目录分工：脚本在 `MobileVoiceReader`；数据与训练在 `GPT-SoVITS`（完整包训练）；`GPT-SoVITS-CPUFast` 只推理（9881），不放数据集、不训练
- 训练产物权重 + 一段参考 wav + 对应文本，填进 `voices.json` 新条目并 `enabled: true`，重启即可切换
- 本地 CPU 训练较慢（数小时级）；数据越短越快，5 分钟左右通常够用。云端 GPU 更快
- 细节见 [README-voice-dataset.md](README-voice-dataset.md)；手机端说明见 [README-mobile.md](README-mobile.md)

## 快捷键（全局，窗口开着时有效）

| 快捷键 | 作用 |
|---|---|
| `Ctrl+Alt+R` 或 `F9` | 朗读当前选中的文字 |
| `Ctrl+Alt+T` 或 `F10` | 朗读剪贴板内容 |
| `Ctrl+Alt+S` 或 `F8` | 停止朗读 |

## 环境与依赖

| 项目 | 要求 |
|---|---|
| 操作系统 | Windows 10 / 11（winsound、ctypes 全局热键、tkinter） |
| Python | 3.10 及以上（作者 3.14；exe 无需 Python） |
| pip 包 | 朗读工具**无**（只用标准库）；数据集脚本需 `faster-whisper`；打包 exe 需 PyInstaller |
| ffmpeg | 推荐加入 PATH（语气变调、合并 mp3；没有也能跑，合并为 wav） |
| GPT-SoVITS | CPUFast 版 api_v2 监听 `127.0.0.1:9881`（推理）；训练用完整包 |
| Android 打包 | JDK 21 + Android SDK（壳 APK / 离线 APK 时） |

依赖清单见 [requirements.txt](requirements.txt)。ffmpeg 从 [ffmpeg.org](https://ffmpeg.org/download.html) 下载加入 PATH，或把 `ffmpeg.exe` 放程序目录。

## 运行

```bat
cd /d E:\SD_OpenVINO\MobileVoiceReader
python female_reader.py --check   :: 检查 api_v2 / 参考音频 / ffmpeg / 音色
python female_reader.py           :: 打开窗口
python mobile_server.py           :: 手机 WebUI 服务（9882）
```

命令行：

```bat
python female_reader.py --text "要读的文字" --voice male
python female_reader.py --clipboard --tone 撒娇
python female_reader.py --list-voices
python female_reader.py 某个文本文件.txt --start-segment 3
python female_reader.py --check
```

## 打包成 exe

```bat
cd /d E:\SD_OpenVINO\MobileVoiceReader
python build_exe.py
```

产物 `dist\FemaleReader.exe` 并复制到根目录，双击运行（仍需本地 GPT-SoVITS 引擎、ffmpeg 和同目录 `voices.json`）。

## 输出与文件说明

| 文件 / 目录 | 说明 |
|---|---|
| `output/female_reader_YYYYMMDD_HHMMSS_mmm.mp3` | 每次朗读合并后的完整音频 |
| `voices.json` | 多音色配置 |
| `female_reader_settings.json` | 保存的音色 / 语气 / 语速 |
| `female_reader_inbox.txt` | inbox 自动朗读输入 |
| `female_reader.log` | 运行日志 |
| `mobile_server.py` / `mobile_web.html` | 手机 WebUI 服务与页面 |
| `android/` | 壳 APK 工程（电脑合成 + 系统离线 TTS） |
| `mobile/` | 手机离线 APK 工程（Sherpa-ONNX / VITS）+ 训练导出工具 |
| `make_voice_dataset.py` / `train_voice.py` | 数据集与训练流水线 |

## 注意事项

- 模型权重、参考音频、克隆 mp3 不要提交公开仓库；exe / APK 建议走 GitHub Release 而非 git
- 配置路径为作者本机路径，克隆后改成自己的
- 合成速度取决于本机 CPU；长文分段流水线合成
- 中途停止时合并 mp3 只包含已听到的部分
