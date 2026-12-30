#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GPT-SoVITS api_v2 合成速度基准:对比请求方式。需要 api_v2 已启动(9881)。"""
import json
import time
import urllib.request
import urllib.error

API = "http://127.0.0.1:9881/tts"
REF_AUDIO = r"E:\SD_OpenVINO\GPT-SoVITS\female-voice-dataset\wavs\f_0063.wav"
REF_TEXT = "是好像都用谷歌的,只有第五那种好像是自己去定制的"
TEXT = "今天的天气真好，我打算去公园散步。顺便在湖边的咖啡馆坐坐，看看湖面的风景。你要是有空的话，就一起去吧。"


def call(payload, label):
    payload = {
        "text_lang": "zh", "ref_audio_path": REF_AUDIO,
        "prompt_text": REF_TEXT, "prompt_lang": "zh",
        "speed_factor": 1.0, "temperature": 0.8, "top_p": 0.9, "top_k": 15,
        "media_type": "wav", **payload,
    }
    req = urllib.request.Request(
        API, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"})
    t0 = time.time()
    first = None
    total_bytes = 0
    try:
        resp = urllib.request.urlopen(req, timeout=600)
    except urllib.error.HTTPError as e:
        print(label, "HTTP", e.code, e.read().decode("utf-8", "replace")[:2000], flush=True)
        return
    with resp as r:
        while True:
            chunk = r.read(65536)
            if not chunk:
                break
            if first is None:
                first = time.time() - t0
            total_bytes += len(chunk)
    print(f"{label}: 首包 {first:.1f}s, 总计 {time.time() - t0:.1f}s, {total_bytes // 1024}KB", flush=True)


print("文本:", TEXT, f"({len(TEXT)}字)")
# A 当前方式:逐句单独请求
import re
segs = [s for s in re.split(r"(?<=[。！？])", TEXT) if s]
t0 = time.time()
for i, seg in enumerate(segs, 1):
    call({"text": seg, "streaming_mode": False}, f"A 逐句 第{i}段")
print(f"A 逐句总计: {time.time() - t0:.1f}s\n", flush=True)
# B 整段一次请求 + 批量并行
call({"text": TEXT, "text_split_method": "cut5", "batch_size": 4,
      "parallel_infer": True, "streaming_mode": False}, "B 整段 batch4")
# C 整段流式(逐段返回,最佳质量)
call({"text": TEXT, "text_split_method": "cut5", "batch_size": 1,
      "streaming_mode": 1}, "C 流式 mode1")
print("完成。把上面几行发给 Muse。")
