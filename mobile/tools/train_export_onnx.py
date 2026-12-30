#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MobileVoiceReader 手机离线克隆音色流水线（女声 female + 男声 male）。

路线（已按官方文档核对，2026-12-30）：
  Piper medium 中文 checkpoint 微调（phoneme_type=pinyin / g2pW）
    female <- zh_CN-xiao_ya-medium checkpoint
    male   <- zh_CN-chaowen-medium checkpoint
  -> Piper export_onnx
  -> Sherpa-ONNX v2 配套文件：tokens.txt + lexicon.txt + phone/date/number.fst
     + ONNX metadata（model_type=vits, comment=piper, has_espeak=0, has_g2pw=1 ...）
  -> package 到 android/app/src/main/assets/model/<voice>/

注意：
- 本地 PC 无独显、torch CPU，训练不在本地硬跑；train 生成可直接运行的
  Colab notebook 与 Linux shell。环境满足（Linux + CUDA + piper_tts）时 train
  也可直接执行。
- 数据集只有约 11 / 14 分钟，远低于 Piper 官方小规模微调参考的 0.9-4 小时，
  音色接近程度不保证；先听导出样本，再决定是否补数据/加 epoch。
- 英文/数字行不静默删改：prepare 保留原文本并在 report 里标出。
  中文 g2pW 对英文缩写、数字读法不稳定，训练前建议人工抽查这些行。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tarfile
import urllib.request
import wave
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # mobile/
PROJECT = ROOT.parent                                  # MobileVoiceReader/
SD_ROOT = PROJECT.parent                               # E:\SD_OpenVINO
ASSETS_MODEL = ROOT / "android" / "app" / "src" / "main" / "assets" / "model"
LIBS_DIR = ROOT / "android" / "app" / "libs"
WORK = ROOT / "work"

# 验证与 checkpoint 都每 100 epochs 一次。Piper 默认 last.ckpt 每 epoch
# 重写约 800MB，免费 Colab 上写盘开销远大于纯训练（约 4 秒/epoch）。
CHECKPOINT_EVERY_N_EPOCHS = 100

# Sherpa-ONNX v2 中文 Piper 包必需文件（官方 chaowen/xiao_ya 包同构）。
REQUIRED_MODEL_FILES = [
    "model.onnx", "tokens.txt", "lexicon.txt",
    "phone.fst", "date.fst", "number.fst",
]
OPTIONAL_MODEL_FILES = ["model.onnx.json", "new_heteronym.fst"]
OPTIONAL_MODEL_DIRS = ["dict", "espeak-ng-data"]  # v2 已不用，仅兼容旧包时复制

AAR_NAME = "sherpa-onnx-static-link-onnxruntime-2.0.4.aar"
AAR_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/"
           "v2.0.4/" + AAR_NAME)
AAR_SIZE = 42076452
AAR_SHA256 = "0a8a733aeec4da28f0a22375606ee1c7d8b9c7125babd707a9a0d4e3a3975087"

VOICES = {
    "female": {
        "label": "女声",
        "dataset": SD_ROOT / "GPT-SoVITS" / "female-voice-dataset",
        "list_name": "female.list",
        "base_name": "zh_CN-xiao_ya-medium",
        "checkpoint_file": "epoch=2803-step=437424.ckpt",
        "checkpoint_url": (
            "https://huggingface.co/datasets/rhasspy/piper-checkpoints/resolve/main/"
            "zh/zh_CN/xiao_ya/medium/epoch%3D2803-step%3D437424.ckpt"),
        "base_config_url": (
            "https://huggingface.co/datasets/rhasspy/piper-checkpoints/resolve/main/"
            "zh/zh_CN/xiao_ya/medium/config.json"),
        "support_url": (
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
            "vits-piper-zh_CN-xiao_ya-medium.tar.bz2"),
    },
    "male": {
        "label": "男声",
        "dataset": SD_ROOT / "GPT-SoVITS" / "male-voice-dataset",
        "list_name": "male.list",
        "base_name": "zh_CN-chaowen-medium",
        "checkpoint_file": "epoch=1999-step=88000.ckpt",
        "checkpoint_url": (
            "https://huggingface.co/datasets/rhasspy/piper-checkpoints/resolve/main/"
            "zh/zh_CN/chaowen/medium/epoch%3D1999-step%3D88000.ckpt"),
        "base_config_url": (
            "https://huggingface.co/datasets/rhasspy/piper-checkpoints/resolve/main/"
            "zh/zh_CN/chaowen/medium/config.json"),
        "support_url": (
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/"
            "vits-piper-zh_CN-chaowen-medium.tar.bz2"),
    },
}

LATIN_OR_DIGIT = re.compile(r"[A-Za-z0-9]")


def voices_from(value: str) -> list[str]:
    return ["female", "male"] if value == "all" else [value]


def dataset_dir(voice: str, override: str | None) -> Path:
    return Path(override) if override else VOICES[voice]["dataset"]


def parse_list(ds: Path, voice: str) -> tuple[list[dict], list[str]]:
    """解析 GPT-SoVITS *.list：wavs/x.wav|speaker|ZH|text（text 可含 |）。"""
    errors: list[str] = []
    list_path = ds / VOICES[voice]["list_name"]
    if not list_path.exists():
        found = sorted(ds.glob("*.list")) if ds.exists() else []
        if len(found) == 1:
            list_path = found[0]
        else:
            return [], [f"找不到标注文件 {list_path}（目录内 .list: {[p.name for p in found]}）"]
    rows = []
    for lineno, raw in enumerate(
            list_path.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        parts = line.split("|", 3)
        if len(parts) != 4:
            errors.append(f"{list_path.name}:{lineno} 格式错误（应为 wav|speaker|ZH|text）: {line[:80]}")
            continue
        rel, speaker, lang, text = (p.strip() for p in parts)
        rows.append({"lineno": lineno, "rel": rel, "speaker": speaker,
                     "lang": lang, "text": text})
    return rows, errors


def wav_info(path: Path) -> dict:
    with wave.open(str(path), "rb") as w:
        frames = w.getnframes()
        rate = w.getframerate()
        return {
            "duration": frames / rate if rate else 0.0,
            "sample_rate": rate,
            "channels": w.getnchannels(),
            "sample_width": w.getsampwidth(),
            "frames": frames,
        }


def inspect_dataset(voice: str, ds: Path) -> dict:
    rows, errors = parse_list(ds, voice)
    wavs_dir = ds / "wavs"
    all_wavs = sorted(wavs_dir.glob("*.wav")) if wavs_dir.exists() else []
    if not ds.exists():
        errors.append(f"数据集目录不存在: {ds}")
    if not wavs_dir.exists():
        errors.append(f"wavs 目录不存在: {wavs_dir}")

    refs = [r["rel"].replace("\\", "/") for r in rows]
    dup_refs = [r for r, c in Counter(refs).items() if c > 1]
    if dup_refs:
        errors.append(f"标注重复引用 {len(dup_refs)} 个 wav: {dup_refs[:5]}")

    missing, bad_wav, durations = [], [], []
    rates, channels, widths = Counter(), Counter(), Counter()
    for r in rows:
        p = ds / r["rel"]
        if not p.exists():
            # 标注写 wavs/x.wav，个别数据集也可能只写文件名
            alt = wavs_dir / Path(r["rel"]).name
            if alt.exists():
                p = alt
            else:
                missing.append(r["rel"])
                continue
        r["path"] = str(p)
        r["filename"] = p.name
        try:
            info = wav_info(p)
        except Exception as e:  # wave.Error / EOFError 等
            bad_wav.append(f"{p.name}: {e}")
            continue
        r.update(info)
        durations.append(info["duration"])
        rates[info["sample_rate"]] += 1
        channels[info["channels"]] += 1
        widths[info["sample_width"]] += 1
    if missing:
        errors.append(f"标注引用的 wav 缺失 {len(missing)} 个: {missing[:5]}")
    if bad_wav:
        errors.append(f"wav 无法解析 {len(bad_wav)} 个: {bad_wav[:5]}")
    if len(rates) > 1:
        errors.append(f"采样率不一致: {dict(rates)}（训练前统一重采样到 22050）")
    if len(channels) > 1:
        errors.append(f"声道数不一致: {dict(channels)}")

    texts = [r["text"] for r in rows]
    latin_rows = [r for r in rows if LATIN_OR_DIGIT.search(r["text"])]
    empty_rows = [r["lineno"] for r in rows if not r["text"]]
    if empty_rows:
        errors.append(f"空文本行: {empty_rows[:10]}")
    short = [r["filename"] for r in rows if r.get("duration", 99) < 0.5]
    long_ = [r["filename"] for r in rows if r.get("duration", 0) > 20]

    return {
        "voice": voice,
        "label": VOICES[voice]["label"],
        "dataset": str(ds),
        "rows": rows,
        "errors": errors,
        "wav_files": len(all_wavs),
        "list_rows": len(rows),
        "total_seconds": round(sum(durations), 2),
        "total_minutes": round(sum(durations) / 60, 2),
        "duration_min": round(min(durations), 2) if durations else 0,
        "duration_max": round(max(durations), 2) if durations else 0,
        "duration_mean": round(statistics.mean(durations), 2) if durations else 0,
        "sample_rates": {str(k): v for k, v in rates.items()},
        "channels": {str(k): v for k, v in channels.items()},
        "sample_widths": {str(k): v for k, v in widths.items()},
        "text_chars": sum(len(t) for t in texts),
        "text_len_mean": round(statistics.mean([len(t) for t in texts]), 1) if texts else 0,
        "text_len_min": min((len(t) for t in texts), default=0),
        "text_len_max": max((len(t) for t in texts), default=0),
        "latin_digit_rows": len(latin_rows),
        "latin_digit_examples": [
            {"file": r.get("filename", r["rel"]), "text": r["text"][:80]}
            for r in latin_rows[:10]],
        "short_wavs": short,
        "long_wavs": long_,
        "unreferenced_wavs": sorted(
            {p.name for p in all_wavs} - {Path(r).name for r in refs}),
    }


def print_inspection(info: dict) -> None:
    print(f"[{info['voice']} {info['label']}] dataset: {info['dataset']}")
    print(f"  wavs: {info['wav_files']}  list rows: {info['list_rows']}  "
          f"total: {info['total_minutes']} min ({info['total_seconds']}s)")
    print(f"  duration min/mean/max: {info['duration_min']}/"
          f"{info['duration_mean']}/{info['duration_max']}s")
    print(f"  sample_rates: {info['sample_rates']}  channels: {info['channels']}  "
          f"sample_widths: {info['sample_widths']}")
    print(f"  text chars: {info['text_chars']}  len min/mean/max: "
          f"{info['text_len_min']}/{info['text_len_mean']}/{info['text_len_max']}")
    print(f"  latin/digit rows: {info['latin_digit_rows']} "
          f"（英文/数字读法需人工抽查，prepare 不删改）")
    if info["short_wavs"]:
        print(f"  WARNING <0.5s wav: {info['short_wavs'][:10]}")
    if info["long_wavs"]:
        print(f"  WARNING >20s wav: {info['long_wavs'][:10]}")
    if info["unreferenced_wavs"]:
        print(f"  WARNING 未被标注引用的 wav: {info['unreferenced_wavs'][:10]}")
    for e in info["errors"]:
        print(f"  ERROR: {e}", file=sys.stderr)


def model_status(voice: str) -> dict:
    d = ASSETS_MODEL / voice
    present = sorted(p.name for p in d.glob("*")) if d.exists() else []
    missing = [f for f in REQUIRED_MODEL_FILES if f not in present]
    return {"dir": str(d), "present": present, "missing": missing}


def cmd_check(args) -> int:
    ok = True
    for voice in voices_from(args.voice):
        ds = dataset_dir(voice, args.dataset if args.voice != "all" else None)
        info = inspect_dataset(voice, ds)
        print_inspection(info)
        if info["errors"]:
            ok = False
        st = model_status(voice)
        print(f"  assets/model/{voice}: present={st['present']}")
        print(f"  assets/model/{voice}: missing required={st['missing'] or 'none'}")
        if args.strict_model and st["missing"]:
            ok = False
    aar = LIBS_DIR / AAR_NAME
    print(f"AAR: {aar} {'present ' + str(aar.stat().st_size) if aar.exists() else 'missing'}")
    if args.strict_model and not aar.exists():
        ok = False
    try:
        import torch
        print(f"torch {torch.__version__} cuda {torch.cuda.is_available()}")
        if not torch.cuda.is_available():
            print("  本地无 CUDA：训练走 Colab/云端 GPU（train 生成 notebook）")
    except ImportError:
        print("torch: not installed（本地只做 check/prepare/package 没问题）")
    return 0 if ok else 1


def cmd_prepare(args) -> int:
    rc = 0
    for voice in voices_from(args.voice):
        ds = dataset_dir(voice, args.dataset if args.voice != "all" else None)
        info = inspect_dataset(voice, ds)
        print_inspection(info)
        if info["errors"]:
            print(f"[{voice}] 数据集有错误，先修再 prepare", file=sys.stderr)
            rc = 1
            continue
        out = WORK / voice
        out.mkdir(parents=True, exist_ok=True)
        pipe_fixed = 0
        lines = []
        for r in info["rows"]:
            text = r["text"].replace("\r", " ").replace("\n", " ").strip()
            if "|" in text:  # Piper CSV 分隔符，不能保留；计数报告，不静默
                pipe_fixed += 1
                text = text.replace("|", " ")
            lines.append(f"{r['filename']}|{text}")
        (out / "metadata.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")

        report = {k: v for k, v in info.items() if k != "rows"}
        report["pipe_in_text_fixed"] = pipe_fixed
        report["base_checkpoint"] = VOICES[voice]["base_name"]
        report["risk"] = [
            "数据集远小于 Piper 官方小规模微调参考（0.9-4 小时），音色接近程度不保证",
            "标注来自 ASR，可能有错字；英文/数字行读法不稳定，训练前抽查",
            "训练时统一重采样到 22050Hz mono（medium checkpoint 采样率）",
        ]
        (out / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        md = [
            f"# {voice}（{info['label']}）prepare report", "",
            f"- dataset: `{info['dataset']}`",
            f"- wav / list: {info['wav_files']} / {info['list_rows']}",
            f"- total: {info['total_minutes']} min",
            f"- sample_rates: {info['sample_rates']} channels: {info['channels']}",
            f"- text chars: {info['text_chars']}，英文/数字行: {info['latin_digit_rows']}",
            f"- 文本含 | 已替换为空格: {pipe_fixed} 行",
            f"- base checkpoint: {VOICES[voice]['base_name']}", "",
            "## 风险", *[f"- {x}" for x in report["risk"]], "",
            "## 英文/数字行示例",
            *[f"- {e['file']}: {e['text']}" for e in info["latin_digit_examples"]],
        ]
        (out / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
        print(f"[{voice}] wrote {out / 'metadata.csv'} ({len(lines)} rows), report.json/md")

        if args.zip:
            zpath = out / f"{voice}-dataset.zip"
            with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
                z.write(out / "metadata.csv", "metadata.csv")
                z.write(out / "report.md", "report.md")
                for r in info["rows"]:
                    z.write(r["path"], f"wavs/{r['filename']}")
            print(f"[{voice}] wrote {zpath} ({zpath.stat().st_size} bytes) "
                  f"-> 上传 Colab 用")
    return rc


# ---------------------------------------------------------------- train ----

def piper_checkpoint_patch_code() -> str:
    """克隆 piper1-gpl 后执行的幂等补丁（notebook 与 Linux shell 共用）。

    Piper 在 train/__main__.py 的 trainer_defaults 里塞了三个
    ModelCheckpoint：val_mel top-5、val_mos top-5、last.ckpt
    （every_n_epochs=1）。LightningCLI 的 --trainer.callbacks+= 只追加
    回调、不替换 trainer_defaults，靠命令行关不掉默认回调，故直接补丁
    源码：三个回调全部改 every_n_epochs=100；last.ckpt 的 dirpath 改读
    环境变量 MOBILE_VOICE_CHECKPOINT_DIR（Colab 指向 Google Drive，
    断开后可续训；未设置时保持 Lightning 默认目录）。top-k 仍写本地，
    避免 Drive 被十几个约 800MB 的 checkpoint 占满。
    找不到目标时明确报错退出，绝不静默继续每 epoch 写盘。
    """
    return '''# MobileVoiceReader 补丁：checkpoint 每 100 epochs 保存一次（原 last.ckpt 每 epoch 写约 800MB）
import pathlib
_p = pathlib.Path("src/piper_tts/train/__main__.py")
_s = _p.read_text(encoding="utf-8")
if _s.count("every_n_epochs=100") == 3 and "MOBILE_VOICE_CHECKPOINT_DIR" in _s:
    print("piper checkpoint patch already applied")
else:
    if "def _default_callbacks()" not in _s:
        raise SystemExit("补丁失败：找不到 _default_callbacks，Piper 源码结构已变，停止训练")
    if _s.count("save_top_k=5,") != 2:
        raise SystemExit("补丁失败：save_top_k=5 出现次数不是 2，Piper 源码结构已变，停止训练")
    if _s.count("every_n_epochs=1,") != 1:
        raise SystemExit("补丁失败：every_n_epochs=1 出现次数不是 1，Piper 源码结构已变，停止训练")
    if 'filename="last",' not in _s:
        raise SystemExit('补丁失败：找不到 filename="last"，Piper 源码结构已变，停止训练')
    if "import os\\n" not in _s:
        if "import inspect\\n" not in _s:
            raise SystemExit("补丁失败：找不到 import inspect，Piper 源码结构已变，停止训练")
        _s = _s.replace("import inspect\\n", "import inspect\\nimport os\\n", 1)
    _s = _s.replace("save_top_k=5,", "save_top_k=5,\\n            every_n_epochs=100,")
    _s = _s.replace("every_n_epochs=1,", "every_n_epochs=100,")
    _s = _s.replace(
        '            filename="last",',
        '            filename="last",\\n'
        '            dirpath=os.environ.get("MOBILE_VOICE_CHECKPOINT_DIR") or None,',
        1)
    if _s.count("every_n_epochs=100") != 3 or "MOBILE_VOICE_CHECKPOINT_DIR" not in _s:
        raise SystemExit("补丁失败：改后校验未通过，未写文件，停止训练")
    _p.write_text(_s, encoding="utf-8")
    print("piper checkpoint patch applied: every 100 epochs")
'''


def train_command(voice: str, epochs: int, batch_size: int,
                  resume: str | None = None) -> list[str]:
    """Linux/Colab 上的 Piper 微调命令（路径为相对 work 目录的约定）。"""
    cmd = [
        sys.executable, "-m", "piper_tts.train", "fit",
        "--data.voice_name", f"mobile-{voice}",
        "--data.csv_path", f"work/{voice}/metadata.csv",
        "--data.audio_dir", f"work/{voice}/wavs22050",
        "--model.sample_rate", "22050",
        "--data.espeak_voice", "zh",
        "--data.phoneme_type", "pinyin",
        "--data.cache_dir", f"work/{voice}/cache",
        "--data.config_path", f"work/{voice}/config.json",
        "--data.batch_size", str(batch_size),
        "--trainer.max_epochs", str(epochs),
        "--trainer.check_val_every_n_epoch", str(CHECKPOINT_EVERY_N_EPOCHS),
        "--trainer.default_root_dir", f"work/{voice}/lightning",
        "--trainer.accelerator", "gpu",
        "--trainer.devices", "1",
        "--trainer.precision", "16-mixed",
    ]
    if resume:
        # 续训自己的 run：恢复 epoch/optimizer，max_epochs 须含已训 epoch
        cmd += ["--ckpt_path", resume]
    else:
        cmd += ["--model.warmstart_ckpt",
                f"work/{voice}/{VOICES[voice]['checkpoint_file']}"]
    return cmd


def notebook_cells(voice: str, epochs: int, batch_size: int) -> list[dict]:
    v = VOICES[voice]
    md = lambda s: {"cell_type": "markdown", "metadata": {},
                    "source": s.splitlines(keepends=True)}
    code = lambda s: {"cell_type": "code", "execution_count": None,
                      "metadata": {}, "outputs": [],
                      "source": s.splitlines(keepends=True)}
    return [
        md(f"# MobileVoiceReader {voice}（{v['label']}）Piper 微调\n"
           f"base: {v['base_name']}，epochs={epochs}，batch={batch_size}，"
           f"全部样本不删减。\n"
           "先在 Colab 菜单选 GPU 运行时（T4 即可），再从上到下运行；"
           "中途会要求授权挂载 Google Drive。\n"
           f"需要上传 PC 上 `mobile/work/{voice}/{voice}-dataset.zip`"
           "（prepare 生成）。\n"
           f"验证与 checkpoint 每 {CHECKPOINT_EVERY_N_EPOCHS} epochs 一次，"
           f"`last.ckpt` 写到 Drive 的 `MobileVoiceReader/{voice}/checkpoints/`；"
           "免费 GPU 断开后，重新打开本 notebook 从上到下运行，训练格会自动"
           "从 Drive 的 last.ckpt 续训，不用改命令。\n"
           "数据集只有十几分钟，音色接近程度不保证；训完先听样本。"),
        code("!nvidia-smi -L\nimport torch; print(torch.__version__, torch.cuda.is_available())"),
        code("!apt-get -qq install -y build-essential cmake ninja-build espeak-ng\n"
             "!test -d piper1-gpl || git clone --depth 1 https://github.com/OHF-voice/piper1-gpl.git\n"
             "%cd piper1-gpl\n"
             + piper_checkpoint_patch_code()
             + "!pip install -q -e '.[train,zh]' onnx soundfile\n"
             "!./build_monotonic_align.sh\n"
             "!python3 setup.py build_ext --inplace"),
        code("# 挂载 Google Drive：last.ckpt / config / base checkpoint 都放这里，断开不丢\n"
             "from google.colab import drive\n"
             "drive.mount('/content/drive')\n"
             "import pathlib\n"
             f"DRIVE_DIR = pathlib.Path('/content/drive/MyDrive/MobileVoiceReader/{voice}')\n"
             "(DRIVE_DIR / 'checkpoints').mkdir(parents=True, exist_ok=True)\n"
             "print('Drive dir:', DRIVE_DIR)\n"
             "print('resume last.ckpt exists:', (DRIVE_DIR / 'checkpoints' / 'last.ckpt').exists())"),
        code("from google.colab import files\n"
             f"up = files.upload()  # 选择 {voice}-dataset.zip\n"
             "import zipfile, pathlib\n"
             f"pathlib.Path('work/{voice}').mkdir(parents=True, exist_ok=True)\n"
             f"zipfile.ZipFile('{voice}-dataset.zip').extractall('work/{voice}')\n"
             f"print(open('work/{voice}/metadata.csv', encoding='utf-8').read()[:500])"),
        code("# 统一重采样到 22050Hz mono（medium checkpoint 采样率）\n"
             "import librosa, soundfile as sf, pathlib\n"
             f"src = pathlib.Path('work/{voice}/wavs')\n"
             f"dst = pathlib.Path('work/{voice}/wavs22050'); dst.mkdir(exist_ok=True)\n"
             "for p in sorted(src.glob('*.wav')):\n"
             "    y, _ = librosa.load(p, sr=22050, mono=True)\n"
             "    sf.write(dst / p.name, y, 22050, subtype='PCM_16')\n"
             "print('resampled', len(list(dst.glob('*.wav'))))"),
        code("# base checkpoint 缓存到 Drive，下次断开重跑不用再下约 800MB\n"
             "import pathlib, subprocess\n"
             f"BASE_CKPT = DRIVE_DIR / '{v['checkpoint_file']}'\n"
             "if BASE_CKPT.exists() and BASE_CKPT.stat().st_size > 100_000_000:\n"
             "    print('base checkpoint cached in Drive:', BASE_CKPT)\n"
             "else:\n"
             f"    subprocess.run(['wget', '-q', '-O', str(BASE_CKPT), '{v['checkpoint_url']}'], check=True)\n"
             "    print('base checkpoint downloaded to Drive:', BASE_CKPT)\n"
             "!ls -lh {DRIVE_DIR}"),
        code("# 训练：验证/checkpoint 每 100 epochs；Drive 有 last.ckpt 就自动续训\n"
             "import os, pathlib, subprocess, sys\n"
             "resume_ckpt = DRIVE_DIR / 'checkpoints' / 'last.ckpt'\n"
             "cmd = [sys.executable, '-m', 'piper_tts.train', 'fit',\n"
             f"       '--data.voice_name', 'mobile-{voice}',\n"
             f"       '--data.csv_path', 'work/{voice}/metadata.csv',\n"
             f"       '--data.audio_dir', 'work/{voice}/wavs22050',\n"
             "       '--model.sample_rate', '22050',\n"
             "       '--data.espeak_voice', 'zh',\n"
             "       '--data.phoneme_type', 'pinyin',\n"
             f"       '--data.cache_dir', 'work/{voice}/cache',\n"
             "       '--data.config_path', str(DRIVE_DIR / 'config.json'),\n"
             f"       '--data.batch_size', '{batch_size}',\n"
             f"       '--trainer.max_epochs', '{epochs}',\n"
             f"       '--trainer.check_val_every_n_epoch', '{CHECKPOINT_EVERY_N_EPOCHS}',\n"
             f"       '--trainer.default_root_dir', 'work/{voice}/lightning',\n"
             "       '--trainer.accelerator', 'gpu', '--trainer.devices', '1',\n"
             "       '--trainer.precision', '16-mixed']\n"
             "if resume_ckpt.exists():\n"
             "    print('续训 Drive checkpoint:', resume_ckpt)\n"
             "    cmd += ['--ckpt_path', str(resume_ckpt)]\n"
             "else:\n"
             "    print('首次训练 warmstart:', BASE_CKPT)\n"
             "    cmd += ['--model.warmstart_ckpt', str(BASE_CKPT)]\n"
             "env = dict(os.environ)\n"
             "env['MOBILE_VOICE_CHECKPOINT_DIR'] = str(DRIVE_DIR / 'checkpoints')\n"
             "subprocess.run(cmd, check=True, env=env)"),
        md("中断续训不用改命令：重新打开 notebook、选 GPU、从上到下运行即可，"
           "训练格发现 Drive 里有 `checkpoints/last.ckpt` 会自动 `--ckpt_path` 续训"
           f"（max_epochs={epochs} 已包含已训 epoch）。最多丢最近 "
           f"{CHECKPOINT_EVERY_N_EPOCHS} epochs 以内的进度。"),
        code("# 导出 ONNX：checkpoint 从 Drive/本地取最新，导出结果也备份一份到 Drive\n"
             "import glob, pathlib, shutil, subprocess, sys\n"
             "candidates = [p for p in [DRIVE_DIR / 'checkpoints' / 'last.ckpt'] if p.exists()]\n"
             f"candidates += [pathlib.Path(p) for p in glob.glob('work/{voice}/lightning/lightning_logs/version_*/checkpoints/last.ckpt')]\n"
             "print('checkpoint candidates:', candidates)\n"
             "assert candidates, '没找到 last.ckpt（Drive 和本地都没有），训练没完成'\n"
             "ckpt = max(candidates, key=lambda p: p.stat().st_mtime)\n"
             "config = DRIVE_DIR / 'config.json'\n"
             "if not config.exists():\n"
             f"    config = pathlib.Path('work/{voice}/config.json')\n"
             "assert config.exists(), '没找到 config.json，先跑完训练格'\n"
             f"export_dir = pathlib.Path('work/{voice}/export'); export_dir.mkdir(parents=True, exist_ok=True)\n"
             "subprocess.run([sys.executable, '-m', 'piper_tts.train.export_onnx',\n"
             "                '--checkpoint', str(ckpt),\n"
             "                '--output-file', str(export_dir / 'model.onnx')], check=True)\n"
             "shutil.copy(config, export_dir / 'model.onnx.json')\n"
             "drive_export = DRIVE_DIR / 'export'; drive_export.mkdir(parents=True, exist_ok=True)\n"
             "shutil.copy(export_dir / 'model.onnx', drive_export / 'model.onnx')\n"
             "shutil.copy(export_dir / 'model.onnx.json', drive_export / 'model.onnx.json')\n"
             "print('exported from', ckpt)\n"
             "!ls -lh {export_dir}"),
        code("# 下载 export 目录回 PC（model.onnx + model.onnx.json）\n"
             "import shutil\n"
             f"shutil.make_archive('{voice}-export', 'zip', 'work/{voice}/export')\n"
             "from google.colab import files\n"
             f"files.download('{voice}-export.zip')"),
    ]


def write_train_artifacts(voice: str, epochs: int, batch_size: int) -> tuple[Path, Path]:
    out = WORK / voice
    out.mkdir(parents=True, exist_ok=True)
    nb = {"cells": notebook_cells(voice, epochs, batch_size),
          "metadata": {"kernelspec": {"display_name": "Python 3",
                                      "language": "python", "name": "python3"},
                       "accelerator": "GPU"},
          "nbformat": 4, "nbformat_minor": 5}
    nb_path = out / "train_colab.ipynb"
    nb_path.write_text(json.dumps(nb, ensure_ascii=False, indent=1), encoding="utf-8")

    v = VOICES[voice]
    sh = f"""#!/usr/bin/env bash
# MobileVoiceReader {voice}（{v['label']}）Linux GPU 训练
# 前置：已 prepare，{voice}-dataset.zip 已解压到 work/{voice}/（含 metadata.csv + wavs/）
set -euo pipefail
apt-get update && apt-get install -y build-essential cmake ninja-build espeak-ng
[ -d piper1-gpl ] || git clone --depth 1 https://github.com/OHF-voice/piper1-gpl.git
cd piper1-gpl
python3 - <<'PY'
{piper_checkpoint_patch_code()}PY
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[train,zh]' onnx soundfile
./build_monotonic_align.sh
python3 setup.py build_ext --inplace
python3 - <<'PY'
import librosa, soundfile as sf, pathlib
src = pathlib.Path("work/{voice}/wavs")
dst = pathlib.Path("work/{voice}/wavs22050"); dst.mkdir(parents=True, exist_ok=True)
for p in sorted(src.glob("*.wav")):
    y, _ = librosa.load(p, sr=22050, mono=True)
    sf.write(dst / p.name, y, 22050, subtype="PCM_16")
print("resampled", len(list(dst.glob("*.wav"))))
PY
[ -f work/{voice}/{v['checkpoint_file']} ] || wget -O work/{voice}/{v['checkpoint_file']} '{v['checkpoint_url']}'
# last.ckpt 单独落 work/{voice}/checkpoints（每 {CHECKPOINT_EVERY_N_EPOCHS} epochs 写一次）；
# 已有 last.ckpt 就自动续训，max_epochs 包含已训 epoch。
export MOBILE_VOICE_CHECKPOINT_DIR="$PWD/work/{voice}/checkpoints"
mkdir -p "$MOBILE_VOICE_CHECKPOINT_DIR"
if [ -f "$MOBILE_VOICE_CHECKPOINT_DIR/last.ckpt" ]; then
  START_ARGS=(--ckpt_path "$MOBILE_VOICE_CHECKPOINT_DIR/last.ckpt")
else
  START_ARGS=(--model.warmstart_ckpt work/{voice}/{v['checkpoint_file']})
fi
python3 -m piper_tts.train fit \\
  --data.voice_name mobile-{voice} \\
  --data.csv_path work/{voice}/metadata.csv \\
  --data.audio_dir work/{voice}/wavs22050 \\
  --model.sample_rate 22050 \\
  --data.espeak_voice zh \\
  --data.phoneme_type pinyin \\
  --data.cache_dir work/{voice}/cache \\
  --data.config_path work/{voice}/config.json \\
  --data.batch_size {batch_size} \\
  --trainer.max_epochs {epochs} \\
  --trainer.check_val_every_n_epoch {CHECKPOINT_EVERY_N_EPOCHS} \\
  --trainer.default_root_dir work/{voice}/lightning \\
  --trainer.accelerator gpu --trainer.devices 1 \\
  --trainer.precision 16-mixed \\
  "${{START_ARGS[@]}}"
mkdir -p work/{voice}/export
CKPT=$(python3 - <<'PY'
import glob, pathlib
c = [pathlib.Path(p) for p in
     glob.glob("work/{voice}/checkpoints/last.ckpt")
     + glob.glob("work/{voice}/lightning/lightning_logs/version_*/checkpoints/last.ckpt")]
assert c, "没找到 last.ckpt，训练没完成"
print(max(c, key=lambda p: p.stat().st_mtime))
PY
)
python3 -m piper_tts.train.export_onnx --checkpoint "$CKPT" \\
  --output-file work/{voice}/export/model.onnx
cp work/{voice}/config.json work/{voice}/export/model.onnx.json
echo "export done: work/{voice}/export/model.onnx"
"""
    sh_path = out / "train_linux.sh"
    sh_path.write_text(sh, encoding="utf-8", newline="\n")
    return nb_path, sh_path


def cmd_train(args) -> int:
    rc = 0
    for voice in voices_from(args.voice):
        nb, sh = write_train_artifacts(voice, args.epochs, args.batch_size)
        print(f"[{voice}] notebook: {nb}")
        print(f"[{voice}] linux shell: {sh}")
        if args.emit_only:
            continue
        # 本地直跑只在 Linux + CUDA + piper_tts 齐全时；否则 fail loud。
        problems = []
        if sys.platform.startswith("win"):
            problems.append("当前是 Windows（本地无独显），不在本地训练")
        try:
            import torch
            if not torch.cuda.is_available():
                problems.append("torch CUDA 不可用")
        except ImportError:
            problems.append("未安装 torch")
        try:
            import piper_tts  # noqa: F401
        except ImportError:
            problems.append("未安装 piper_tts（pip install -e '.[train,zh]'）")
        meta = WORK / voice / "metadata.csv"
        if not meta.exists():
            problems.append(f"缺 {meta}，先跑 prepare --voice {voice}")
        if problems:
            print(f"[{voice}] 本地不能训练：" + "；".join(problems), file=sys.stderr)
            print(f"[{voice}] 用 Colab 打开 {nb}，上传 work/{voice}/{voice}-dataset.zip 后逐格运行",
                  file=sys.stderr)
            rc = 2
            continue
        cmd = train_command(voice, args.epochs, args.batch_size, args.resume)
        print("RUN:", " ".join(cmd))
        print("注意：本地直跑前须先对 piper1-gpl 源码跑 checkpoint 补丁"
              "（notebook/shell 已内置），否则 last.ckpt 仍每 epoch 写盘")
        env = dict(os.environ)
        env.setdefault("MOBILE_VOICE_CHECKPOINT_DIR",
                       str(WORK / voice / "checkpoints"))
        rc = subprocess.call(cmd, cwd=ROOT, env=env) or rc
    return rc


# --------------------------------------------------------------- export ----

def download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"download {url} -> {dest}")
    req = urllib.request.Request(url, headers={"User-Agent": "MobileVoiceReader"})
    with urllib.request.urlopen(req) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f, length=1024 * 1024)


def ensure_support_files(voice: str, out: Path, support_dir: str | None,
                         allow_download: bool) -> list[str]:
    """lexicon.txt + phone/date/number.fst：优先本地 support 目录，
    否则从官方同 base 模型包里只抽这 4 个文件（音色模型本身不用官方的）。"""
    need = ["lexicon.txt", "phone.fst", "date.fst", "number.fst"]
    if support_dir:
        src = Path(support_dir)
        missing = [n for n in need if not (src / n).exists()]
        if missing:
            return [f"support 目录 {src} 缺 {missing}"]
        for n in need:
            shutil.copy2(src / n, out / n)
        return []
    if all((out / n).exists() for n in need):
        return []
    if not allow_download:
        return [f"缺 {need}：给 --support-dir，或加 --download-support "
                f"从官方 {VOICES[voice]['base_name']} 包抽取"]
    tar_path = WORK / voice / "support.tar.bz2"
    if not tar_path.exists():
        download(VOICES[voice]["support_url"], tar_path)
    with tarfile.open(tar_path, "r:bz2") as tar:
        members = {Path(m.name).name: m for m in tar.getmembers() if m.isfile()}
        missing = [n for n in need if n not in members]
        if missing:
            return [f"官方 support 包里缺 {missing}"]
        for n in need:
            f = tar.extractfile(members[n])
            (out / n).write_bytes(f.read())
    return []


def write_tokens_and_metadata(model_path: Path, config: dict) -> list[str]:
    errors = []
    id_map = config.get("phoneme_id_map")
    if not id_map:
        return ["config 缺 phoneme_id_map，无法生成 tokens.txt"]
    lines = []
    for sym, ids in id_map.items():
        if sym == "\n" or len(sym) > 1:
            continue  # 与官方 add_meta_data.py 一致：一 token 一 codepoint
        lines.append(f"{sym} {ids[0] if isinstance(ids, list) else ids}")
    (model_path.parent / "tokens.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    try:
        import onnx
    except ImportError:
        return ["未安装 onnx，无法写 Sherpa metadata：pip install onnx 后重跑 export"]
    model = onnx.load(str(model_path))
    while len(model.metadata_props):
        model.metadata_props.pop()
    sample_rate = config.get("audio", {}).get("sample_rate", 22050)
    if sample_rate == 22500:
        sample_rate = 22050
    voice_name = config.get("lang_code") or config.get("espeak", {}).get("voice", "zh")
    meta = {
        "model_type": "vits",
        "comment": "piper",
        "language": "Chinese",
        "voice": voice_name,
        "version": 1,
        "has_espeak": 0,
        "has_g2pw": 1,
        "n_speakers": config.get("num_speakers", 1),
        "sample_rate": sample_rate,
    }
    for k, val in meta.items():
        m = model.metadata_props.add()
        m.key = k
        m.value = str(val)
    onnx.save(model, str(model_path))
    print(f"tokens.txt {len(lines)} 行；metadata {meta}")
    return errors


def cmd_export(args) -> int:
    voice = args.voice
    out = Path(args.out_dir) if args.out_dir else WORK / voice / "export"
    out.mkdir(parents=True, exist_ok=True)
    model_path = out / "model.onnx"

    if args.checkpoint:
        ckpt = Path(args.checkpoint)
        if not ckpt.exists():
            print(f"checkpoint 不存在: {ckpt}", file=sys.stderr)
            return 1
        try:
            import piper_tts  # noqa: F401
        except ImportError:
            print("未安装 piper_tts，不能本地导出 ONNX。"
                  "在 Colab notebook 最后一格导出，或 Linux GPU 机装 "
                  "piper1-gpl '.[train,zh]' 后重跑。", file=sys.stderr)
            return 2
        cmd = [sys.executable, "-m", "piper_tts.train.export_onnx",
               "--checkpoint", str(ckpt), "--output-file", str(model_path)]
        print("RUN:", " ".join(cmd))
        if subprocess.call(cmd) != 0:
            return 1
    elif not model_path.exists():
        print(f"缺 {model_path}：给 --checkpoint 导出，或把 Colab 导出的 "
              f"model.onnx 放到 {out}", file=sys.stderr)
        return 1

    config_path = Path(args.config) if args.config else out / "model.onnx.json"
    if not config_path.exists():
        alt = WORK / voice / "config.json"
        if alt.exists():
            config_path = alt
        else:
            print(f"缺 Piper config（{config_path} 或 {alt}），"
                  "训练时 --data.config_path 写出的那个文件", file=sys.stderr)
            return 1
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if config.get("phoneme_type") != "pinyin":
        print(f"WARNING config phoneme_type={config.get('phoneme_type')}，"
              "中文应为 pinyin（g2pW），lexicon 可能对不上", file=sys.stderr)
    if config_path.resolve() != (out / "model.onnx.json").resolve():
        shutil.copy2(config_path, out / "model.onnx.json")

    errors = write_tokens_and_metadata(model_path, config)
    errors += ensure_support_files(voice, out, args.support_dir,
                                   args.download_support)
    missing = [f for f in REQUIRED_MODEL_FILES if not (out / f).exists()]
    if missing:
        errors.append(f"导出目录仍缺 {missing}")
    for e in errors:
        print(f"ERROR: {e}", file=sys.stderr)
    if errors:
        return 1
    for f in REQUIRED_MODEL_FILES + OPTIONAL_MODEL_FILES:
        p = out / f
        if p.exists():
            print(f"  {f} {p.stat().st_size}")
    print(f"[{voice}] export 就绪: {out}")
    print(f"下一步: python tools\\train_export_onnx.py package --voice {voice} "
          f"--model-dir {out}")
    return 0


# -------------------------------------------------------------- package ----

def cmd_package(args) -> int:
    voice = args.voice
    src = Path(args.model_dir)
    if not src.exists():
        print(f"model-dir 不存在: {src}", file=sys.stderr)
        return 1
    missing = [f for f in REQUIRED_MODEL_FILES
               if not (src / f).exists() or (src / f).stat().st_size == 0]
    if missing:
        print(f"缺必需文件 {missing}（Sherpa v2 中文 Piper 包需 "
              f"{REQUIRED_MODEL_FILES}），先跑 export 补齐", file=sys.stderr)
        return 1
    # tokens / lexicon 基本校验，避免把空文件打包进 APK 才发现
    for name, min_rows in (("tokens.txt", 3), ("lexicon.txt", 10)):
        text = (src / name).read_text(encoding="utf-8", errors="replace")
        rows = [ln for ln in text.splitlines() if ln.strip()]
        if len(rows) < min_rows:
            print(f"{name} 只有 {len(rows)} 行，疑似损坏", file=sys.stderr)
            return 1
        print(f"  {name}: {len(rows)} 行")
    dst = ASSETS_MODEL / voice
    dst.mkdir(parents=True, exist_ok=True)
    for name in REQUIRED_MODEL_FILES + OPTIONAL_MODEL_FILES:
        p = src / name
        if p.exists():
            shutil.copy2(p, dst / name)
            print(f"copied {name} {p.stat().st_size} -> {dst / name}")
    for name in OPTIONAL_MODEL_DIRS:
        p = src / name
        if p.is_dir():
            target = dst / name
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(p, target)
            print(f"copied dir {name}/ -> {target}")
    print(f"[{voice}] package 完成: {dst}")
    print("下一步: cd android && gradlew.bat assembleDebug")
    return 0


# ------------------------------------------------------------------ aar ----

def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def cmd_download_aar(args) -> int:
    dest = LIBS_DIR / AAR_NAME
    if dest.exists() and not args.force:
        digest = sha256_of(dest)
        print(f"AAR 已存在: {dest} {dest.stat().st_size} sha256={digest}")
        if digest == AAR_SHA256:
            print("校验通过，不重复下载（--force 可重下）")
            return 0
        print("现有 AAR 校验不通过，重新下载", file=sys.stderr)
    tmp = dest.with_suffix(".aar.part")
    download(AAR_URL, tmp)
    size, digest = tmp.stat().st_size, sha256_of(tmp)
    print(f"downloaded {size} bytes sha256={digest}")
    if size != AAR_SIZE or digest != AAR_SHA256:
        print(f"校验失败：期望 {AAR_SIZE} / {AAR_SHA256}，已保留 {tmp} 供排查",
              file=sys.stderr)
        return 1
    tmp.replace(dest)
    print(f"AAR 就绪: {dest}（不提交 git）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[2])
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("check", help="检查 female/male 数据集 + 模型/AAR 状态")
    p.add_argument("--voice", choices=["female", "male", "all"], default="all")
    p.add_argument("--dataset", help="单音色时覆盖数据集目录")
    p.add_argument("--strict-model", action="store_true",
                   help="模型/AAR 缺失也返回失败")

    p = sub.add_parser("prepare", help="生成 metadata.csv + report + 上传 zip")
    p.add_argument("--voice", choices=["female", "male", "all"], default="all")
    p.add_argument("--dataset", help="单音色时覆盖数据集目录")
    p.add_argument("--zip", action=argparse.BooleanOptionalAction, default=True,
                   help="生成 <voice>-dataset.zip（默认开）")

    p = sub.add_parser("train", help="生成 Colab notebook/Linux shell；"
                                     "Linux+CUDA 环境可直接训练")
    p.add_argument("--voice", choices=["female", "male", "all"], default="all")
    p.add_argument("--epochs", type=int, default=2000,
                   help="官方小规模微调参考 2000（数据更少，先听样本）")
    p.add_argument("--batch-size", type=int, default=16)
    p.add_argument("--emit-only", action="store_true", help="只生成 notebook/shell")
    p.add_argument("--resume", help="续训 checkpoint（last.ckpt）")

    p = sub.add_parser("export", help="导出 ONNX + tokens/metadata/lexicon/FST")
    p.add_argument("--voice", choices=["female", "male"], required=True)
    p.add_argument("--checkpoint", help="Piper 训练 checkpoint（本地有 piper_tts 时导出）")
    p.add_argument("--config", help="Piper config.json（默认 export/model.onnx.json）")
    p.add_argument("--out-dir", help="导出目录（默认 work/<voice>/export）")
    p.add_argument("--support-dir", help="含 lexicon.txt + phone/date/number.fst 的目录")
    p.add_argument("--download-support", action="store_true",
                   help="从官方同 base 模型包抽 lexicon/FST")

    p = sub.add_parser("package", help="复制模型包到 assets/model/<voice>/")
    p.add_argument("--voice", choices=["female", "male"], required=True)
    p.add_argument("--model-dir", required=True)

    p = sub.add_parser("download-aar", help="下载并校验 Sherpa-ONNX v2.0.4 AAR")
    p.add_argument("--force", action="store_true")

    args = ap.parse_args()
    return {
        "check": cmd_check,
        "prepare": cmd_prepare,
        "train": cmd_train,
        "export": cmd_export,
        "package": cmd_package,
        "download-aar": cmd_download_aar,
    }[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
