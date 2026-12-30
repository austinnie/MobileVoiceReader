#!/usr/bin/env python3
"""把一段长录音切分+标注成 GPT-SoVITS 训练数据集（可复用流水线）。

流程: ffmpeg 转 16k 单声道 -> faster-whisper 转写(带时间戳)
      -> 按停顿合并成 3~10 秒片段 -> ffmpeg 切 32k 单声道 wav
      -> 生成 <speaker>.list (格式: wavs/x_0001.wav|speaker|ZH|文本)

用法(脚本在 FemaleReader, 在那里执行; 数据默认放 GPT-SoVITS, 不放 CPUFast):
    pip install faster-whisper
    cd /d E:\\SD_OpenVINO\\FemaleReader
    python make_voice_dataset.py
    # 等价于 --input E:\\SD_OpenVINO\\GPT-SoVITS\\男声完整版 14.1分钟
    #          --out E:\\SD_OpenVINO\\GPT-SoVITS\\male-voice-dataset
    # 已有转写结果时复用, 不重复转写:
    python make_voice_dataset.py --input xxx.m4a --out male-voice-dataset ^
        --speaker male --prefix m --segments-json segments.json

依赖: Python 3.10+, ffmpeg 在 PATH, faster-whisper。
模型默认 base(CPU int8); 质量优先用 --model small / medium。
"""
import argparse, json, re, subprocess, sys, wave
from pathlib import Path


def run(cmd):
    print("+", " ".join(map(str, cmd)))
    subprocess.run(cmd, check=True)


def to_wav16k(src: Path, dst: Path):
    run(["ffmpeg", "-y", "-v", "error", "-i", str(src),
         "-ar", "16000", "-ac", "1", str(dst)])


def transcribe(wav16k: Path, model_name: str, language: str):
    import numpy as np
    from faster_whisper import WhisperModel
    w = wave.open(str(wav16k))
    audio = (np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
             .astype(np.float32) / 32768.0)
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segs, _ = model.transcribe(audio, language=language,
                               vad_filter=True, beam_size=5)
    out = [{"start": s.start, "end": s.end, "text": s.text.strip()}
           for s in segs if s.text.strip()]
    print(f"转写片段: {len(out)}")
    return out


def merge_segments(segs, min_dur=3.0, max_dur=10.0, max_gap=1.2):
    """把 ASR 小片段合并成训练片段: 太短的并入下一段, 太长/停顿大就断开。"""
    merged, cur = [], None
    for s in segs:
        if cur is None:
            cur = dict(s); continue
        gap = s["start"] - cur["end"]
        dur = s["end"] - cur["start"]
        if gap <= max_gap and dur <= max_dur and (cur["end"] - cur["start"]) < min_dur:
            cur["end"] = s["end"]; cur["text"] += s["text"]
        elif gap <= max_gap and (cur["end"] - cur["start"]) < min_dur:
            cur["end"] = s["end"]; cur["text"] += s["text"]
        else:
            merged.append(cur); cur = dict(s)
    if cur:
        merged.append(cur)
    # 过滤: 太短 / 文本太短 / 纯重复词(ASR 幻觉)
    kept = []
    for m in merged:
        text = re.sub(r"\s+", "", m["text"])
        if m["end"] - m["start"] < 1.5 or len(text) < 4:
            continue
        if len(set(re.findall(r".{2}", text))) <= 2 and len(text) > 8:
            continue
        m["text"] = text
        kept.append(m)
    return kept


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    _base = Path(__file__).resolve().parent.parent / "GPT-SoVITS"
    ap.add_argument("--input", default=str(_base / "男声完整版 14.1分钟"),
                    help="源音频, 默认 GPT-SoVITS/男声完整版 14.1分钟")
    ap.add_argument("--out", default=str(_base / "male-voice-dataset"),
                    help="输出数据集目录, 默认 GPT-SoVITS/male-voice-dataset")
    ap.add_argument("--speaker", default="male")
    ap.add_argument("--prefix", default="m", help="wav 文件名前缀")
    ap.add_argument("--model", default="base", help="whisper 模型 base/small/medium")
    ap.add_argument("--language", default="zh")
    ap.add_argument("--min-dur", type=float, default=3.0)
    ap.add_argument("--max-dur", type=float, default=10.0)
    ap.add_argument("--segments-json", help="复用已有转写 json, 跳过转写")
    args = ap.parse_args()

    src, out = Path(args.input), Path(args.out)
    wavs = out / "wavs"
    wavs.mkdir(parents=True, exist_ok=True)

    wav16k = out / "_16k.wav"
    to_wav16k(src, wav16k)

    if args.segments_json:
        segs = json.loads(Path(args.segments_json).read_text(encoding="utf-8"))
    else:
        segs = transcribe(wav16k, args.model, args.language)
        (out / "segments.json").write_text(
            json.dumps(segs, ensure_ascii=False, indent=1), encoding="utf-8")

    merged = merge_segments(segs, args.min_dur, args.max_dur)
    lines, total = [], 0.0
    for i, m in enumerate(merged, 1):
        name = f"{args.prefix}_{i:04d}.wav"
        run(["ffmpeg", "-y", "-v", "error", "-ss", f"{m['start']:.2f}",
             "-to", f"{m['end']:.2f}", "-i", str(src),
             "-ar", "32000", "-ac", "1", str(wavs / name)])
        lines.append(f"wavs/{name}|{args.speaker}|{args.language.upper()}|{m['text']}")
        total += m["end"] - m["start"]
    (out / f"{args.speaker}.list").write_text("\n".join(lines) + "\n", encoding="utf-8")
    wav16k.unlink(missing_ok=True)
    print(f"完成: {len(lines)} 段, 总时长 {total/60:.1f} 分钟 -> {out}")
    print("下一步: 检查 .list 标注, 然后用 GPT-SoVITS 训练(见 README-voice-dataset.md)")


if __name__ == "__main__":
    sys.exit(main())
