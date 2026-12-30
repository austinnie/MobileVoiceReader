#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
female_reader.py — 用本地 GPT-SoVITS female 声音朗读任意文字

用法:
  双击 female_reader.bat 打开窗口(或 python female_reader.py)
  - 窗口里粘贴文字,点「朗读输入框」
  - 在任何窗口(桌面文件、浏览器、Muse 聊天窗口等)选中文字,按 Ctrl+Alt+R 直接朗读选中内容
  - 复制好文字后按 Ctrl+Alt+T 朗读剪贴板
  - Ctrl+Alt+S 停止朗读
  - 每次朗读结束(或中途停止)后,已朗读的各段自动合并成一个 mp3,
    保存到程序目录 output/ 下(带时间戳),窗口里可点「打开」查看
  - 窗口里「语气」下拉可切换正常/撒娇/生气/开心/温柔/严肃/难过,
    选择会保存,下次打开自动恢复
  - 窗口里「音色」下拉可切换多个人声音:在程序目录 voices.json 里
    每个音色填 name/ref_audio/ref_text,训练了单独权重再填
    gpt_weights/sovits_weights(可选),切换时自动调 api_v2 换权重
  - 长文本点「拆分预览」显示段落列表,选中一段后点「从选中段朗读」
    (或双击该段),就从那一段开始读到结尾
  命令行: python female_reader.py --text "要读的文字"
          python female_reader.py --clipboard --tone 撒娇
          python female_reader.py --list-voices
          python female_reader.py 长文.txt --voice 音色名 --start-segment 5
          python female_reader.py 某个文本文件.txt
          python female_reader.py --check

前置: 本地 GPT-SoVITS api_v2(127.0.0.1:9881,CPUFast)。没启动时本程序会自动无窗口拉起,
      首次加载模型约 1-2 分钟。权重用整合包 tts_infer.yaml 里配置的 female 权重。
只用 Python 标准库,不需要 pip install 任何东西。
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import wave
from datetime import datetime
from pathlib import Path

# ============================================================
# 配置(与 ArtForge/scripts/novel_podcast.py 保持一致)
# ============================================================
API_BASE = "http://127.0.0.1:9881"
REF_AUDIO = r"E:\SD_OpenVINO\GPT-SoVITS\female-voice-dataset\wavs\f_0063.wav"
REF_TEXT = "是好像都用谷歌的,只有第五那种好像是自己去定制的"
GPT_SOVITS_DIR = Path(r"E:\SD_OpenVINO\GPT-SoVITS-CPUFast")
TEMPERATURE = 0.8
TOP_P = 0.9
TOP_K = 15
MAX_CHARS = 120  # 单次合成最大字数,太长易崩

TMP_DIR = Path(tempfile.gettempdir()) / "female_reader"
TMP_DIR.mkdir(exist_ok=True)
# Muse 把回复的朗读稿写到这个文件,工具检测到新内容自动朗读
INBOX = Path(r"E:\SD_OpenVINO\FemaleReader\female_reader_inbox.txt")
# 合并音频输出目录:打包成 exe 时用 exe 所在目录,直接跑脚本时用脚本目录
APP_DIR = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
           else Path(__file__).resolve().parent)
OUTPUT_DIR = APP_DIR / "output"
MERGE_GAP_MS = 250  # 合并时段与段之间留的停顿
SETTINGS_FILE = APP_DIR / "female_reader_settings.json"
VOICES_FILE = APP_DIR / "voices.json"

# 多音色配置 voices.json(程序目录,UTF-8)。格式:
# {"voices": [
#   {"name": "默认女声", "ref_audio": "E:\\...\\f_0063.wav",
#    "ref_text": "参考音频对应的文字", "ref_lang": "zh"},
#   {"name": "第二个人", "ref_audio": "E:\\...\\ref.wav",
#    "ref_text": "参考文字", "ref_lang": "zh",
#    "gpt_weights": "E:\\...\\xxx.ckpt",      // 可选,单独训练的 GPT 权重
#    "sovits_weights": "E:\\...\\xxx.pth",    // 可选,单独训练的 SoVITS 权重
#    "enabled": true}                            // 可选,false 时不在下拉里显示
# ]}
# ref_audio/gpt_weights/sovits_weights 相对路径按程序目录解析。
# 只换参考音频不填权重 = 用当前模型克隆;填了权重 = 切换音色时
# 调 api_v2 的 /set_gpt_weights、/set_sovits_weights 换成该人的模型。
# voices.json 不存在或为空时,只有下面这个内置默认音色。
DEFAULT_VOICE = "默认女声"
_BUILTIN_VOICE = {"name": DEFAULT_VOICE, "ref_audio": REF_AUDIO,
                  "ref_text": REF_TEXT, "ref_lang": "zh"}


def _resolve_path(value: str) -> str:
    value = os.path.expandvars(str(value or "")).strip()
    if not value:
        return ""
    path = Path(value)
    return str(path if path.is_absolute() else APP_DIR / path)


def load_voices() -> list[dict]:
    """读 voices.json,返回可用音色列表(至少含内置默认音色)。"""
    voices: list[dict] = []
    try:
        data = json.loads(VOICES_FILE.read_text(encoding="utf-8"))
        items = data.get("voices", []) if isinstance(data, dict) else data
    except Exception:
        items = []
    seen = set()
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or item.get("enabled") is False:
            continue
        name = str(item.get("name") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        voices.append({
            "name": name,
            "ref_audio": _resolve_path(item.get("ref_audio") or REF_AUDIO),
            "ref_text": str(item.get("ref_text") or REF_TEXT),
            "ref_lang": str(item.get("ref_lang") or "zh"),
            "gpt_weights": _resolve_path(item.get("gpt_weights") or ""),
            "sovits_weights": _resolve_path(item.get("sovits_weights") or ""),
        })
    if not voices:
        voices = [dict(_BUILTIN_VOICE, gpt_weights="", sovits_weights="")]
    return voices


def voice_names() -> list[str]:
    return [v["name"] for v in load_voices()]


def get_voice(name: str | None) -> dict:
    voices = load_voices()
    for v in voices:
        if v["name"] == name:
            return v
    return voices[0]


_active_weights: tuple[str, str] | None = None
_weights_lock = threading.Lock()


def ensure_voice_weights(voice: dict, status=lambda msg: None) -> bool:
    """音色带单独权重时调 api_v2 换权重;同一组权重不重复换。

    权重文件不存在或接口失败返回 False(不静默用错音色继续)。
    没填权重的音色不换模型,只换参考音频。
    """
    global _active_weights
    gpt, sovits = voice.get("gpt_weights", ""), voice.get("sovits_weights", "")
    if not gpt and not sovits:
        return True
    with _weights_lock:
        if _active_weights == (gpt, sovits):
            return True
        for label, path, endpoint in (
                ("GPT", gpt, "/set_gpt_weights"),
                ("SoVITS", sovits, "/set_sovits_weights")):
            if not path:
                continue
            if not Path(path).exists():
                status(f"音色「{voice['name']}」的 {label} 权重不存在: {path}")
                log_line(f"voice weights missing {label}: {path}")
                return False
            url = API_BASE + endpoint + "?weights_path=" + \
                urllib.parse.quote(path)
            try:
                with urllib.request.urlopen(url, timeout=120) as r:
                    body = r.read().decode("utf-8", "replace")
                    if r.status >= 400:
                        raise RuntimeError(body[:300])
            except Exception as e:
                status(f"切换音色「{voice['name']}」{label} 权重失败: {e}")
                log_line(f"set weights failed {endpoint} {path}: {e}")
                return False
        _active_weights = (gpt, sovits)
        status(f"已切换到音色「{voice['name']}」的模型权重")
        return True

# 语气档位:GPT-SoVITS 本身只有语速/温度等参数,没有情绪参数,
# 这里用 语速倍率 + 采样温度 + ffmpeg 变调(半音)/音量 + 标点风格 组合出听感差异。
# pitch 为半音数(正=更尖细,负=更低沉),变调同时用 atempo 拉回原时长,不改变语速。
TONES = {
    "正常": dict(speed=1.00, temperature=TEMPERATURE, top_p=TOP_P,
                 pitch=0.0, volume_db=0.0, style=""),
    "撒娇": dict(speed=0.92, temperature=0.95, top_p=0.95,
                 pitch=2.0, volume_db=-1.0, style="sweet"),
    "生气": dict(speed=1.08, temperature=0.65, top_p=0.85,
                 pitch=-1.0, volume_db=3.0, style="angry"),
    "开心": dict(speed=1.05, temperature=0.95, top_p=0.95,
                 pitch=1.0, volume_db=1.0, style="happy"),
    "温柔": dict(speed=0.90, temperature=0.85, top_p=0.92,
                 pitch=0.5, volume_db=-2.0, style="soft"),
    "严肃": dict(speed=0.95, temperature=0.55, top_p=0.80,
                 pitch=-1.5, volume_db=1.0, style=""),
    "难过": dict(speed=0.85, temperature=0.70, top_p=0.88,
                 pitch=-1.0, volume_db=-3.0, style="sad"),
}
DEFAULT_TONE = "正常"


def load_settings() -> dict:
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_settings(**kw) -> None:
    data = load_settings()
    data.update(kw)
    try:
        SETTINGS_FILE.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def tone_profile(tone: str) -> dict:
    return TONES.get(tone) or TONES[DEFAULT_TONE]


def apply_tone_style(text: str, tone: str) -> str:
    """只动句末标点营造语气,不改文字内容本身。"""
    style = tone_profile(tone)["style"]
    t = text.strip()
    if not t or not style:
        return t
    if style == "sweet":      # 句末加波浪,拖长撒娇感
        return re.sub(r"([。！？!?])$", r"～\1", t) if re.search(r"[。！？!?]$", t) else t + "～"
    if style == "angry":      # 句号变感叹,加重语气
        return re.sub(r"。$", "！", t) if t.endswith("。") else t
    if style == "happy":
        return re.sub(r"。$", "！", t) if t.endswith("。") else t
    if style == "soft":       # 句末省略号,放缓收尾
        return re.sub(r"。$", "……", t) if t.endswith("。") else t
    if style == "sad":
        return re.sub(r"[。！？!?]$", "……", t) if re.search(r"[。！？!?]$", t) else t + "……"
    return t


def clean_for_speech(text: str) -> str:
    """去掉代码块/链接/markdown 符号,只留适合朗读的文字。"""
    text = re.sub(r"```.*?```", "。", text, flags=re.S)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"[*#>|]", "", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF☀-➿]", "", text)
    return re.sub(r"\n{2,}", "。", text).strip()


# ============================================================
# api_v2 检查 / 自动拉起
# ============================================================
def api_ready(timeout: float = 3) -> bool:
    try:
        with urllib.request.urlopen(API_BASE + "/docs", timeout=timeout) as r:
            return r.status < 500
    except Exception:
        return False


def ensure_api(status=lambda msg: None) -> bool:
    if api_ready():
        return True
    py = GPT_SOVITS_DIR / ".venv" / "Scripts" / "python.exe"
    if not py.exists():
        status(f"找不到 {py},检查 GPT_SOVITS_DIR 配置")
        return False
    status("api_v2 没启动,自动拉起中(加载模型约 1-2 分钟)…")
    log = open(TMP_DIR / "api_v2.log", "ab")
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    subprocess.Popen(
        [str(py), "api_v2.py", "-a", "127.0.0.1", "-p", "9881"],
        cwd=str(GPT_SOVITS_DIR), stdout=log, stderr=log,
        stdin=subprocess.DEVNULL, creationflags=flags,
    )
    deadline = time.time() + 240
    while time.time() < deadline:
        if api_ready():
            status("api_v2 就绪")
            return True
        time.sleep(5)
    status("api_v2 等了 240 秒还没就绪,看临时目录 female_reader/api_v2.log")
    return False


# ============================================================
# 分句 + 合成 + 播放
# ============================================================
SENT_SPLIT = re.compile(r"(?<=[。！？!?…])\s*|\n+")


def split_text(text: str, max_chars: int = MAX_CHARS) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    pieces: list[str] = []
    for sent in SENT_SPLIT.split(text):
        sent = sent.strip()
        while len(sent) > max_chars:
            cut = max(sent.rfind(c, 0, max_chars) for c in "，,；;、")
            if cut < max_chars // 3:
                cut = max_chars
            pieces.append(sent[:cut + 1].strip())
            sent = sent[cut + 1:].strip()
        if sent:
            pieces.append(sent)
    return [p for p in pieces if re.search(r"[\w\u4e00-\u9fff]", p)]


def segment_text(text: str) -> list[str]:
    """长文本拆成朗读段落(与实际朗读完全一致的拆法)。

    第一小句单独成段尽快出声,其余按句分段、每段 <=MAX_CHARS。
    GUI/手机端段落列表和选段朗读都用这个,编号不会对不上。
    """
    raw_segs = split_text(clean_for_speech(text or ""))
    if not raw_segs:
        return []
    first = raw_segs[0]
    clause = re.split(r"(?<=[，,、])", first)[0]
    rest_pieces: list[str] = []
    if 4 <= len(clause) < len(first):
        rest_pieces.append(first[len(clause):].strip(" ，,"))
        first = clause
    rest_pieces += raw_segs[1:]
    segs = [first]
    for piece in rest_pieces:
        segs += split_text(piece)
    return [x for x in segs if x.strip()]


def _apply_tone_audio(wav_path: Path, tone: str) -> None:
    """用 ffmpeg 变调/调音量(原地替换);没 ffmpeg 或失败则保留原音频。"""
    prof = tone_profile(tone)
    pitch, volume_db = prof["pitch"], prof["volume_db"]
    if not pitch and not volume_db:
        return
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return
    try:
        with wave.open(str(wav_path), "rb") as w:
            rate = w.getframerate()
    except Exception:
        return
    filters = []
    if pitch:
        ratio = 2 ** (pitch / 12)
        filters += [f"asetrate={rate}*{ratio:.6f}", f"aresample={rate}",
                    f"atempo={1 / ratio:.6f}"]
    if volume_db:
        filters.append(f"volume={volume_db}dB")
    tmp = wav_path.with_suffix(".tone.wav")
    if _run_ffmpeg([ffmpeg, "-y", "-v", "error", "-i", str(wav_path),
                    "-af", ",".join(filters), str(tmp)]) and tmp.exists() \
            and tmp.stat().st_size > 1000:
        tmp.replace(wav_path)
    else:
        tmp.unlink(missing_ok=True)


def _sanitize_tts_text(text: str) -> str:
    """去掉 api_v2 Bert/G2P 易 400 的字符:控制符/emoji/markdown/波浪号/省略号。"""
    t = clean_for_speech(text or "")
    t = t.replace("～", "，").replace("~", "，")
    t = t.replace("……", "。").replace("…", "。")
    t = re.sub(r"[\x00-\x1f\x7f]", "", t)
    t = re.sub(r"\s+", " ", t).strip(" ，,")
    return t


def _tts_request(payload: dict) -> bytes:
    req = urllib.request.Request(
        API_BASE + "/tts",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            data = r.read()
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:1000]
        msg = f"tts HTTP {e.code}: {body} | text={payload.get('text','')[:80]!r}"
        print(msg)
        log_line(msg)
        raise
    if len(data) < 1000 or not data.startswith(b"RIFF"):
        msg = f"tts 返回非 wav({len(data)}B): {data[:300]!r}"
        print(msg)
        log_line(msg)
        raise ValueError(msg)
    return data


def synth_one(text: str, speed: float, out_wav: Path, batch: bool = False,
              tone: str = DEFAULT_TONE, voice: dict | str | None = None) -> bool:
    if not isinstance(voice, dict):
        voice = get_voice(voice if isinstance(voice, str) else None)
    if not ensure_voice_weights(voice):
        return False
    prof = tone_profile(tone)
    styled = _sanitize_tts_text(apply_tone_style(text, tone))
    plain = _sanitize_tts_text(text)
    if not styled:
        return False
    eff_speed = max(0.5, min(1.6, speed * prof["speed"]))
    base = {
        "text_lang": "zh",
        "ref_audio_path": voice["ref_audio"],
        "prompt_text": voice["ref_text"],
        "prompt_lang": voice.get("ref_lang") or "zh",
        "media_type": "wav",
        "streaming_mode": False,
    }
    # 参数合法化:温度/top_p 夹到 (0,1],batch_size=1、关并行推理(CPU 上易崩),
    # 长段用 cut5 让服务端再分句,短段 cut0。
    attempts = [
        dict(base, text=styled, speed_factor=eff_speed,
             temperature=max(0.1, min(1.0, prof["temperature"])),
             top_p=max(0.01, min(1.0, prof["top_p"])), top_k=int(TOP_K),
             text_split_method="cut5" if len(styled) > 80 else "cut0",
             batch_size=1, parallel_infer=False),
        # 400 降级重试:去语气标点、默认采样参数、语速收窄、cut5 分句
        dict(base, text=plain, speed_factor=max(0.8, min(1.2, eff_speed)),
             temperature=TEMPERATURE, top_p=TOP_P, top_k=int(TOP_K),
             text_split_method="cut5", batch_size=1, parallel_infer=False),
    ]
    cache_dir = TMP_DIR / "cache"
    cache_dir.mkdir(exist_ok=True)
    key = hashlib.sha1(
        f"{voice['name']}|{voice['ref_audio']}|{voice.get('gpt_weights','')}|"
        f"{voice.get('sovits_weights','')}|{eff_speed:.3f}|{batch}|{tone}|{styled}|v3"
        .encode()).hexdigest()
    cached = cache_dir / f"{key}.wav"
    if cached.exists() and cached.stat().st_size > 1000:
        shutil.copyfile(cached, out_wav)
        return True
    data = None
    for payload in attempts:
        try:
            data = _tts_request(payload)
            break
        except Exception as e:
            print(f"合成请求失败,降级重试: {e}")
    if data is None:
        # 仍失败且文本较长:对半拆分递归合成再拼接,别整段丢弃
        if len(plain) > 40:
            mid = len(plain) // 2
            cut = max(plain.rfind(c, 0, mid + 20) for c in "。！？，,；;、")
            if cut < 10:
                cut = mid
            parts = [plain[:cut + 1].strip(), plain[cut + 1:].strip()]
            tmp_parts = []
            for idx, part in enumerate(parts):
                if not part:
                    continue
                tmp = out_wav.with_suffix(f".part{idx}.wav")
                if synth_one(part, speed, tmp, batch=False, tone=DEFAULT_TONE,
                             voice=voice):
                    tmp_parts.append(tmp)
            if tmp_parts:
                try:
                    if len(tmp_parts) == 1:
                        shutil.copyfile(tmp_parts[0], out_wav)
                    else:
                        _concat_wavs(tmp_parts, out_wav)
                    for tmp in tmp_parts:
                        tmp.unlink(missing_ok=True)
                    shutil.copyfile(out_wav, cached)
                    return True
                except Exception as e:
                    log_line(f"split synth concat failed: {e}")
        return False
    out_wav.write_bytes(data)
    _apply_tone_audio(out_wav, tone)  # 变调后的版本进缓存,重复朗读不用再处理
    shutil.copyfile(out_wav, cached)
    return True



# ============================================================
# 已朗读段落合并成一个 mp3
# ============================================================
def find_ffmpeg() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    for cand in [APP_DIR / "ffmpeg.exe",
                 *Path(r"C:\Program Files").glob("ffmpeg*/bin/ffmpeg.exe")]:
        if cand.exists():
            return str(cand)
    return None


def _wav_duration(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as w:
            return w.getnframes() / float(w.getframerate() or 1)
    except Exception:
        return 0.0


def _trim_wav(src: Path, dst: Path, seconds: float) -> Path:
    """把 wav 截到前 seconds 秒(中途停止时只保留已听到的部分)。"""
    with wave.open(str(src), "rb") as r:
        params = r.getparams()
        frames = r.readframes(int(seconds * r.getframerate()))
    with wave.open(str(dst), "wb") as w:
        w.setparams(params)
        w.writeframes(frames)
    return dst


def _concat_wavs(segment_paths: list[Path], out_wav: Path) -> None:
    """流式拼接同参数 wav,段间加 MERGE_GAP_MS 静音;参数不一致抛 ValueError。"""
    with wave.open(str(segment_paths[0]), "rb") as first:
        params = first.getparams()
    if params.comptype != "NONE":
        raise ValueError(f"不支持压缩 wav: {params.comptype}")
    silence = b"\x00" * int(params.framerate * MERGE_GAP_MS / 1000) \
        * params.nchannels * params.sampwidth
    with wave.open(str(out_wav), "wb") as out:
        out.setparams(params)
        for idx, seg in enumerate(segment_paths):
            with wave.open(str(seg), "rb") as r:
                if (r.getnchannels(), r.getsampwidth(), r.getframerate()) != \
                        (params.nchannels, params.sampwidth, params.framerate):
                    raise ValueError("各段 wav 参数不一致")
                while True:
                    frames = r.readframes(65536)
                    if not frames:
                        break
                    out.writeframes(frames)
            if idx < len(segment_paths) - 1:
                out.writeframes(silence)


def _run_ffmpeg(args: list[str]) -> bool:
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        r = subprocess.run(args, capture_output=True, timeout=1800,
                           creationflags=flags)
    except Exception as e:
        log_line(f"ffmpeg run failed: {e}")
        return False
    if r.returncode != 0:
        log_line("ffmpeg failed: " + r.stderr.decode("utf-8", "replace")[-500:])
        return False
    return True


def merge_segments_to_mp3(segment_paths: list[Path]) -> Path | None:
    """把已朗读的各段 wav 合并成 output/ 下一个带时间戳的 mp3。

    没找到 ffmpeg 或转码失败时退而保存合并好的 wav;连拼接都失败返回 None
    (调用方保留分段文件)。返回最终文件路径。
    """
    segs = [p for p in segment_paths if p.exists() and p.stat().st_size > 1000]
    if not segs:
        return None
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    base = OUTPUT_DIR / f"female_reader_{stamp}"
    mp3_path = base.with_suffix(".mp3")
    ffmpeg = find_ffmpeg()
    merged_wav = OUTPUT_DIR / f".female_reader_{stamp}_merged.wav"
    try:
        _concat_wavs(segs, merged_wav)
    except Exception as e:
        log_line(f"wav concat failed: {e}")
        merged_wav.unlink(missing_ok=True)
        if not ffmpeg:
            return None
        # 参数不一致等情况:交给 ffmpeg concat demuxer 重编码合并
        list_file = OUTPUT_DIR / f".female_reader_{stamp}_list.txt"
        list_file.write_text(
            "".join(f"file '{p.resolve()}'\n" for p in segs), encoding="utf-8")
        try:
            ok = _run_ffmpeg([ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                              "-f", "concat", "-safe", "0", "-i", str(list_file),
                              "-codec:a", "libmp3lame", "-q:a", "2", str(mp3_path)])
        finally:
            list_file.unlink(missing_ok=True)
        return mp3_path if ok and mp3_path.exists() \
            and mp3_path.stat().st_size > 1000 else None
    if ffmpeg and _run_ffmpeg([ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                                "-i", str(merged_wav), "-codec:a", "libmp3lame",
                                "-q:a", "2", str(mp3_path)]) \
            and mp3_path.exists() and mp3_path.stat().st_size > 1000:
        merged_wav.unlink(missing_ok=True)
        return mp3_path
    # 无 ffmpeg / 转码失败:保留合并 wav,不让朗读成果丢掉
    wav_path = base.with_suffix(".wav")
    merged_wav.replace(wav_path)
    return wav_path


class Reader:
    """后台线程逐句合成+播放;新请求排队,stop 清空队列并打断当前。"""

    def __init__(self, status=lambda msg: None, on_saved=None):
        self.status = status
        self.on_saved = on_saved  # 合并音频保存后回调(Path),GUI 用来显示路径
        self.last_output: Path | None = None
        self.jobs: "queue.Queue[tuple]" = queue.Queue()
        self.generation = 0
        self.thread: threading.Thread | None = None
        self.lock = threading.Lock()

    def read(self, text: str, speed: float = 1.0, interrupt: bool = False,
             tone: str = DEFAULT_TONE, voice: str | None = None,
             start_segment: int = 1) -> None:
        """start_segment 为 1 起的段号,从该段读到结尾(段号按 segment_text)。"""
        text = (text or "").strip()
        if not text:
            self.status("没有文字可读")
            return
        if interrupt:
            self.stop()
        with self.lock:
            gen = self.generation
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._worker, daemon=True)
                self.thread.start()
        self.jobs.put((text, speed, gen, tone if tone in TONES else DEFAULT_TONE,
                       voice, max(1, int(start_segment or 1))))
        if self.jobs.qsize() > 1:
            self.status(f"已排队,前面还有 {self.jobs.qsize() - 1} 条")

    def stop(self) -> None:
        with self.lock:
            self.generation += 1
        while True:
            try:
                self.jobs.get_nowait()
            except queue.Empty:
                break
        if sys.platform == "win32":
            import winsound
            winsound.PlaySound(None, winsound.SND_PURGE)

    def _worker(self) -> None:
        while True:
            text, speed, gen, tone, voice, start_segment = self.jobs.get()
            try:
                if gen == self.generation:
                    self._run(text, speed, _GenFlag(self, gen), tone,
                              voice=voice, start_segment=start_segment)
            except Exception:
                import traceback
                log_line("worker error:\n" + traceback.format_exc())
                self.status("合成出错,看日志 female_reader.log")
            finally:
                self.jobs.task_done()

    def join(self) -> None:
        if self.thread:
            self.jobs.join()


    def _run(self, text: str, speed: float, stop_flag: threading.Event,
             tone: str = DEFAULT_TONE, voice: str | None = None,
             start_segment: int = 1) -> None:
        if not ensure_api(self.status):
            return
        voice_obj = get_voice(voice)
        if not ensure_voice_weights(voice_obj, self.status):
            return
        all_segs = segment_text(text)
        if not all_segs:
            self.status("没有可读的文字")
            return
        start = min(max(1, int(start_segment or 1)), len(all_segs))
        segs = all_segs[start - 1:]
        batch_flags = [False] * len(segs)
        # 本次朗读的分段单独存一个 session 目录,结束时合并,避免被下一条覆盖
        session_dir = TMP_DIR / (
            "session_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3])
        session_dir.mkdir(parents=True, exist_ok=True)
        played: list[Path] = []  # 已朗读(或已开始朗读)的段,结束时合并
        merged: Path | None = None
        merge_failed = False
        self.status(f"共 {len(all_segs)} 段,从第 {start} 段开始合成…"
                    f"(音色:{voice_obj['name']}"
                    + (f",语气:{tone}" if tone != DEFAULT_TONE else "") + ")")
        try:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=1) as pool:
                futures = {}
                def submit(i):
                    wav = session_dir / f"seg_{i:03d}.wav"
                    futures[i] = (pool.submit(
                        synth_one, segs[i - 1], speed, wav,
                        batch_flags[i - 1], tone, voice_obj), wav)
                submit(1)
                for i in range(1, len(segs) + 1):
                    if stop_flag.is_set():
                        break
                    self.status(f"合成第 {start + i - 1}/{len(all_segs)} 段…")
                    fut, wav = futures.pop(i)
                    ok = fut.result()
                    if i < len(segs):
                        submit(i + 1)  # 播放当前段时预合成下一段
                    if not ok:
                        self.status(f"第 {start + i - 1} 段合成失败,跳过")
                        continue
                    if stop_flag.is_set():
                        break
                    self.status(f"朗读第 {start + i - 1}/{len(all_segs)} 段")
                    started = time.monotonic()
                    if sys.platform == "win32":
                        import winsound
                        winsound.PlaySound(str(wav), winsound.SND_FILENAME)
                    else:
                        subprocess.run(["afplay" if sys.platform == "darwin" else "aplay", str(wav)])
                    elapsed = time.monotonic() - started
                    duration = _wav_duration(wav)
                    if stop_flag.is_set() and 0.2 < elapsed < duration - 0.5:
                        # 中途停止:当前段只保留已听到的部分再合并
                        try:
                            played.append(_trim_wav(
                                wav, session_dir / f"seg_{i:03d}_played.wav", elapsed))
                        except Exception:
                            played.append(wav)
                    elif elapsed > 0.2 or not stop_flag.is_set():
                        played.append(wav)
                    if stop_flag.is_set():
                        break
        finally:
            if played:
                self.status("正在合并已朗读内容…")
                try:
                    merged = merge_segments_to_mp3(played)
                except Exception:
                    import traceback
                    log_line("merge error:\n" + traceback.format_exc())
                    merged = None
                if merged is not None:
                    self.last_output = merged
                    if self.on_saved:
                        try:
                            self.on_saved(merged)
                        except Exception:
                            pass
                    shutil.rmtree(session_dir, ignore_errors=True)
                else:
                    merge_failed = True  # 分段保留在 session_dir,不删
            else:
                shutil.rmtree(session_dir, ignore_errors=True)
        stopped = stop_flag.is_set()
        if merged is not None:
            note = "" if merged.suffix == ".mp3" else "(没找到 ffmpeg,先存 wav)"
            self.status(f"{'已停止,已合并已朗读部分' if stopped else '朗读完成,已合并'}"
                        f"{note}: {merged}")
        elif merge_failed:
            self.status(f"合并失败,分段音频保留在 {session_dir}")
        elif stopped:
            self.status("已停止")
        else:
            self.status("朗读完成")

class _GenFlag:
    """generation 变化即视为 stop_flag 已置位。"""

    def __init__(self, reader: Reader, gen: int):
        self.reader, self.gen = reader, gen

    def is_set(self) -> bool:
        return self.gen != self.reader.generation


# ============================================================
# Windows 剪贴板 / 模拟 Ctrl+C / 全局热键(纯 ctypes)
# ============================================================
def clipboard_get() -> str:
    if sys.platform != "win32":
        return ""
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    CF_UNICODETEXT = 13
    if not user32.OpenClipboard(None):
        return ""
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        kernel32.GlobalLock.restype = wintypes.LPVOID
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def clipboard_set(text: str) -> None:
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002
    data = text.encode("utf-16-le") + b"\x00\x00"
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not handle:
        return
    kernel32.GlobalLock.restype = wintypes.LPVOID
    ptr = kernel32.GlobalLock(handle)
    ctypes.memmove(ptr, data, len(data))
    kernel32.GlobalUnlock(handle)
    if user32.OpenClipboard(None):
        user32.EmptyClipboard()
        user32.SetClipboardData(CF_UNICODETEXT, handle)
        user32.CloseClipboard()


def send_ctrl_c() -> None:
    """模拟 Ctrl+C,把当前选中文字复制到剪贴板。"""
    import ctypes
    user32 = ctypes.windll.user32
    VK_CONTROL, VK_C, KEYUP = 0x11, 0x43, 0x0002
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    user32.keybd_event(VK_C, 0, 0, 0)
    user32.keybd_event(VK_C, 0, KEYUP, 0)
    user32.keybd_event(VK_CONTROL, 0, KEYUP, 0)


def log_line(msg: str) -> None:
    try:
        with open(TMP_DIR / "female_reader.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
    except OSError:
        pass


def hotkey_loop(events: "queue.Queue[str]", status=lambda msg: None) -> None:
    """Ctrl+Alt+R / F9 读选中,Ctrl+Alt+T / F10 读剪贴板,Ctrl+Alt+S / F8 停止。"""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    MOD_CONTROL, MOD_ALT, MOD_NOREPEAT = 0x0002, 0x0001, 0x4000
    combo = MOD_CONTROL | MOD_ALT | MOD_NOREPEAT
    # (id, 修饰键, 虚拟键码, 动作, 显示名)
    specs = [
        (1, combo, 0x52, "selection", "Ctrl+Alt+R"),
        (2, combo, 0x54, "clipboard", "Ctrl+Alt+T"),
        (3, combo, 0x53, "stop", "Ctrl+Alt+S"),
        (4, MOD_NOREPEAT, 0x78, "selection", "F9"),
        (5, MOD_NOREPEAT, 0x79, "clipboard", "F10"),
        (6, MOD_NOREPEAT, 0x77, "stop", "F8"),
    ]
    keys = {}
    ok_names, fail_names = [], []
    for hid, mods, vk, name, label in specs:
        if user32.RegisterHotKey(None, hid, mods, vk):
            keys[hid] = name
            ok_names.append(label)
            log_line(f"hotkey ok {label} -> {name}")
        else:
            fail_names.append(label)
            log_line(f"hotkey FAIL {label} -> {name} (occupied?)")
    if ok_names:
        status("热键已注册: " + " / ".join(ok_names)
               + (f";失败: {' / '.join(fail_names)}" if fail_names else ""))
    else:
        status("热键全部注册失败,用窗口按钮朗读")
        return
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if msg.message == 0x0312:  # WM_HOTKEY
            name = keys.get(msg.wParam)
            log_line(f"hotkey pressed id={msg.wParam} -> {name}")
            if name:
                events.put(name)


# ============================================================
# GUI
# ============================================================
def run_gui() -> None:
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("female 朗读")
    root.geometry("960x640")
    root.attributes("-topmost", True)

    status_var = tk.StringVar(value="就绪。选中任意文字按 Ctrl+Alt+R 朗读,Ctrl+Alt+S 停止")
    status_queue: "queue.Queue[str]" = queue.Queue()

    def status(msg: str) -> None:
        # 只入队,由主线程 poll 统一更新界面,避免跨线程碰 tkinter
        status_queue.put(msg)
        log_line(f"status: {msg}")

    saved_queue: "queue.Queue[str]" = queue.Queue()
    reader = Reader(status=status, on_saved=lambda p: saved_queue.put(str(p)))
    events: "queue.Queue[str]" = queue.Queue()

    # 先 pack 底部状态栏和按钮栏,再 pack 文本框,避免文本框把它们挤出窗口
    ttk.Label(root, textvariable=status_var, anchor="w", wraplength=840).pack(
        side="bottom", fill="x", padx=8, pady=(0, 8))
    saved_bar = ttk.Frame(root)
    saved_bar.pack(side="bottom", fill="x", padx=8, pady=(0, 4))
    ttk.Label(saved_bar, text="合并音频:").pack(side="left")
    saved_var = tk.StringVar(value="(朗读结束后自动合并到 output/)")
    ttk.Label(saved_bar, textvariable=saved_var, anchor="w").pack(
        side="left", fill="x", expand=True, padx=4)
    open_btn = ttk.Button(saved_bar, text="打开", state="disabled")
    open_btn.pack(side="left", padx=2)
    folder_btn = ttk.Button(saved_bar, text="所在文件夹", state="disabled")
    folder_btn.pack(side="left", padx=2)

    def _open_saved(folder: bool = False) -> None:
        path = Path(saved_var.get())
        target = path.parent if folder else path
        if not target.exists():
            status(f"文件不存在: {target}")
            return
        if sys.platform == "win32":
            os.startfile(str(target))  # noqa: S606 本地用户主动打开
        else:
            subprocess.run(["open" if sys.platform == "darwin" else "xdg-open",
                            str(target)])

    open_btn.config(command=lambda: _open_saved())
    folder_btn.config(command=lambda: _open_saved(folder=True))
    bar = ttk.Frame(root)
    bar.pack(side="bottom", fill="x", padx=8, pady=(0, 4))
    seg_frame = ttk.Frame(root)
    seg_frame.pack(side="bottom", fill="x", padx=8, pady=(0, 4))
    seg_head = ttk.Frame(seg_frame)
    seg_head.pack(fill="x")
    ttk.Label(seg_head, text="段落(选中一段,从那段开始读):").pack(side="left")
    seg_info_var = tk.StringVar(value="点「拆分预览」后显示")
    ttk.Label(seg_head, textvariable=seg_info_var).pack(side="left", padx=6)
    seg_list = tk.Listbox(seg_frame, height=6, font=("Microsoft YaHei UI", 10),
                          activestyle="dotbox")
    seg_scroll = ttk.Scrollbar(seg_frame, orient="vertical",
                               command=seg_list.yview)
    seg_list.config(yscrollcommand=seg_scroll.set)
    seg_scroll.pack(side="right", fill="y")
    seg_list.pack(side="left", fill="x", expand=True)
    seg_state = {"text": "", "segs": []}
    text_box = tk.Text(root, wrap="word", font=("Microsoft YaHei UI", 11), height=10)
    text_box.pack(fill="both", expand=True, padx=8, pady=8)
    text_box.insert("1.0", "在这里粘贴要朗读的文字,或者在其他窗口选中文字按 Ctrl+Alt+R / F9。")
    settings = load_settings()
    ttk.Label(bar, text="语速").pack(side="left")
    try:
        saved_speed = float(settings.get("speed", 1.0))
    except (TypeError, ValueError):
        saved_speed = 1.0
    speed_var = tk.DoubleVar(value=max(0.8, min(1.2, saved_speed)))
    ttk.Scale(bar, from_=0.8, to=1.2, variable=speed_var, length=110).pack(side="left", padx=4)
    speed_label = ttk.Label(bar, text="1.00")
    speed_label.pack(side="left")
    speed_label.config(text=f"{speed_var.get():.2f}")
    speed_var.trace_add("write", lambda *_: (
        speed_label.config(text=f"{speed_var.get():.2f}"),
        save_settings(speed=round(speed_var.get(), 2))))
    ttk.Label(bar, text="语气").pack(side="left", padx=(10, 2))
    saved_tone = settings.get("tone")
    tone_var = tk.StringVar(
        value=saved_tone if saved_tone in TONES else DEFAULT_TONE)
    tone_box = ttk.Combobox(bar, textvariable=tone_var, values=list(TONES),
                            state="readonly", width=7)
    tone_box.pack(side="left")
    tone_var.trace_add("write", lambda *_: (
        save_settings(tone=tone_var.get()),
        status(f"语气切换为:{tone_var.get()}")))
    ttk.Label(bar, text="音色").pack(side="left", padx=(10, 2))
    names = voice_names()
    saved_voice = settings.get("voice")
    voice_var = tk.StringVar(value=saved_voice if saved_voice in names else names[0])
    voice_box = ttk.Combobox(bar, textvariable=voice_var, values=names,
                             state="readonly", width=12)
    voice_box.pack(side="left")
    voice_var.trace_add("write", lambda *_: (
        save_settings(voice=voice_var.get()),
        status(f"音色切换为:{voice_var.get()}"
               "(带单独权重的音色朗读时自动换模型)")))

    def preview_segments() -> list[str]:
        text = text_box.get("1.0", "end")
        segs = segment_text(text)
        seg_state["text"] = text
        seg_state["segs"] = segs
        seg_list.delete(0, "end")
        for idx, seg in enumerate(segs, 1):
            preview = seg.replace("\n", " ")
            seg_list.insert("end", f"{idx}. {preview[:80]}"
                            + ("…" if len(preview) > 80 else ""))
        if segs:
            seg_list.selection_clear(0, "end")
            seg_list.selection_set(0)
            seg_list.activate(0)
            seg_info_var.set(f"共 {len(segs)} 段,当前选中第 1 段")
        else:
            seg_info_var.set("没有可拆分的文字")
        return segs

    def selected_start() -> int:
        # 预览与当前输入框一致时才用选中段号,否则从第 1 段
        if seg_state["text"] != text_box.get("1.0", "end"):
            return 1
        sel = seg_list.curselection()
        return int(sel[0]) + 1 if sel else 1

    def read_box(start_segment: int | None = None) -> None:
        if start_segment is None:
            start_segment = selected_start()
        reader.read(text_box.get("1.0", "end"), speed_var.get(), interrupt=True,
                    tone=tone_var.get(), voice=voice_var.get(),
                    start_segment=start_segment)

    def read_from_selected() -> None:
        if seg_state["text"] != text_box.get("1.0", "end") or not seg_state["segs"]:
            preview_segments()
        start = selected_start()
        seg_info_var.set(f"共 {len(seg_state['segs'])} 段,从第 {start} 段开始朗读")
        read_box(start_segment=start)

    def gui_clipboard_get() -> str:
        try:
            return root.clipboard_get()
        except tk.TclError:
            return ""

    def read_clipboard() -> None:
        reader.read(gui_clipboard_get(), speed_var.get(), interrupt=True,
                    tone=tone_var.get(), voice=voice_var.get())

    ttk.Button(bar, text="朗读输入框", command=lambda: read_box()).pack(side="left", padx=6)
    ttk.Button(seg_head, text="拆分预览", command=preview_segments).pack(side="right", padx=2)
    ttk.Button(seg_head, text="从选中段朗读",
               command=read_from_selected).pack(side="right", padx=2)
    seg_list.bind("<<ListboxSelect>>", lambda _e: seg_info_var.set(
        f"共 {len(seg_state['segs'])} 段,当前选中第 {selected_start()} 段")
        if seg_state["segs"] else None)
    seg_list.bind("<Double-Button-1>", lambda _e: read_from_selected())
    ttk.Button(bar, text="朗读剪贴板", command=read_clipboard).pack(side="left")
    ttk.Button(bar, text="3秒后读选中", command=lambda: _countdown(3)).pack(side="left", padx=6)
    ttk.Button(bar, text="停止", command=lambda: (reader.stop(), status("已停止"))).pack(side="left")
    inbox_var = tk.BooleanVar(value=True)
    ttk.Checkbutton(bar, text="自动读Claude回复", variable=inbox_var).pack(side="left", padx=6)

    def _countdown(n: int) -> None:
        """热键不可用时的备用:点按钮后切到目标窗口选中文字,倒计时结束自动取。"""
        if n > 0:
            status(f"{n} 秒后取选中文字,快切到目标窗口选中…")
            root.after(1000, lambda: _countdown(n - 1))
        else:
            handle_event("selection")

    def handle_event(name: str) -> None:
        if name == "stop":
            reader.stop()
            status("已停止")
        elif name == "clipboard":
            read_clipboard()
        elif name == "selection":
            old = gui_clipboard_get()
            log_line(f"selection: old clipboard {len(old)} chars, sending Ctrl+C")
            send_ctrl_c()
            root.after(400, lambda: _read_selection(old))

    def _read_selection(old: str) -> None:
        selected = gui_clipboard_get()
        log_line(f"selection read: {len(selected)} chars: {selected[:50]!r}")
        if old and selected != old:
            root.clipboard_clear()
            root.clipboard_append(old)  # 还原用户原来的剪贴板
        if selected.strip():
            text_box.delete("1.0", "end")
            text_box.insert("1.0", selected)
            reader.read(selected, speed_var.get(), interrupt=True,
                        tone=tone_var.get(), voice=voice_var.get())
        else:
            status("没取到选中文字,先选中再按 Ctrl+Alt+R")

    inbox_state = {"hash": None, "tick": 0}
    try:
        inbox_state["hash"] = hash(INBOX.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        pass

    def check_inbox() -> None:
        inbox_state["tick"] += 1
        if inbox_state["tick"] % 10:  # poll 每 100ms,每 1 秒查一次文件
            return
        try:
            content = INBOX.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        h = hash(content)
        if h == inbox_state["hash"]:
            return
        inbox_state["hash"] = h
        if not inbox_var.get() or not content.strip():
            return
        spoken = clean_for_speech(content)
        log_line(f"inbox new: {len(spoken)} chars: {spoken[:50]!r}")
        text_box.delete("1.0", "end")
        text_box.insert("1.0", spoken)
        reader.read(spoken, speed_var.get(), tone=tone_var.get(),
                    voice=voice_var.get())  # 排队读,不打断上一条

    def poll_events() -> None:
        try:
            check_inbox()
            while True:
                try:
                    status_var.set(status_queue.get_nowait())
                except queue.Empty:
                    break
            while True:
                try:
                    saved_var.set(saved_queue.get_nowait())
                    open_btn.config(state="normal")
                    folder_btn.config(state="normal")
                except queue.Empty:
                    break
            while True:
                try:
                    name = events.get_nowait()
                except queue.Empty:
                    break
                log_line(f"event: {name}")
                handle_event(name)
        except Exception:
            import traceback
            log_line("poll error:\n" + traceback.format_exc())
            status_var.set("出错了,看日志 female_reader.log")
        finally:
            root.after(100, poll_events)

    threading.Thread(target=hotkey_loop, args=(events, status), daemon=True).start()
    root.after(100, poll_events)
    # 后台预热 api_v2,第一次朗读不用等
    threading.Thread(target=lambda: ensure_api(status), daemon=True).start()
    root.mainloop()


def main() -> int:
    ap = argparse.ArgumentParser(description="female 声音朗读")
    ap.add_argument("file", nargs="?", help="要朗读的文本文件(txt/md)")
    ap.add_argument("--text", help="直接朗读这段文字")
    ap.add_argument("--clipboard", action="store_true", help="朗读剪贴板内容")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--tone", choices=list(TONES), default=None,
                    help="语气(默认用窗口里保存的选择)")
    ap.add_argument("--voice", default=None,
                    help="音色名(voices.json 里配置,默认用窗口里保存的选择)")
    ap.add_argument("--start-segment", type=int, default=1,
                    help="从第几段开始朗读(1 起,段号按拆分预览)")
    ap.add_argument("--list-voices", action="store_true", help="列出已配置音色")
    ap.add_argument("--list-segments", action="store_true",
                    help="只打印拆分后的段落编号,不朗读")
    ap.add_argument("--check", action="store_true", help="只检查 api_v2 和参考音频")
    args = ap.parse_args()

    if args.list_voices:
        for v in load_voices():
            print(f"{v['name']}\t参考={v['ref_audio']}"
                  f"{'✅' if Path(v['ref_audio']).exists() else '❌'}"
                  f"\tGPT权重={v['gpt_weights'] or '(无)'}"
                  f"\tSoVITS权重={v['sovits_weights'] or '(无)'}")
        print(f"配置文件 {VOICES_FILE}"
              f"{'(存在)' if VOICES_FILE.exists() else '(不存在,用内置默认)'}")
        return 0

    if args.check:
        print(f"{'✅' if api_ready() else '❌'} api_v2 {API_BASE}")
        for v in load_voices():
            print(f"{'✅' if Path(v['ref_audio']).exists() else '❌'} "
                  f"音色「{v['name']}」参考音频 {v['ref_audio']}")
        ffmpeg = find_ffmpeg()
        print(f"{'✅' if ffmpeg else '❌'} ffmpeg {ffmpeg or '(无则合并保存 wav)'}")
        print(f"合并音频输出目录 {OUTPUT_DIR}")
        print(f"可选语气 {'/'.join(TONES)};当前保存 "
              f"{load_settings().get('tone', DEFAULT_TONE)}")
        print(f"可选音色 {'/'.join(voice_names())};当前保存 "
              f"{load_settings().get('voice', voice_names()[0])}")
        return 0

    text = ""
    if args.text:
        text = args.text
    elif args.clipboard:
        text = clipboard_get()
    elif args.file:
        text = Path(args.file).read_text(encoding="utf-8", errors="replace")
    else:
        run_gui()
        return 0

    if args.list_segments:
        for idx, seg in enumerate(segment_text(text), 1):
            print(f"{idx}. {seg}")
        return 0

    reader = Reader(status=print)
    tone = args.tone or load_settings().get("tone") or DEFAULT_TONE
    voice = args.voice or load_settings().get("voice")
    reader.read(text, args.speed, tone=tone if tone in TONES else DEFAULT_TONE,
                voice=voice, start_segment=args.start_segment)
    reader.join()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
