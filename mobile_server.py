#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mobile_server.py — FemaleReader 手机壳的电脑端服务（边合成边播放）

手机连局域网 9882，它再调用本机 GPT-SoVITS api_v2(127.0.0.1:9881)，
保留原女声音色。长文不再等全部合成：POST /tts/start 建任务，后台逐段
合成，手机轮询 /tts/status、逐段取 /tts/seg 播放并预取下一段；
全部段完成后自动合并完整 mp3，GET /tts/full 下载保存。
旧 POST /tts（等全部合成返回整包）保留兼容。

用法: python mobile_server.py [--port 9882]
仅局域网使用，不要把 9882 映射到公网。只用标准库。
"""
from __future__ import annotations

import argparse
import json
import secrets
import socket
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import female_reader as fr

APP_DIR = Path(__file__).resolve().parent
WEB_HTML = APP_DIR / "mobile_web.html"
_synth_lock = threading.Lock()  # CPU 合成一次只跑一个任务，后面的排队
_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()
JOB_TTL = 3600  # 任务保留 1 小时供下载完整 mp3


def _cleanup_jobs():
    now = time.time()
    with _jobs_lock:
        for jid in [k for k, v in _jobs.items() if now - v["created"] > JOB_TTL]:
            _jobs.pop(jid, None)


def _run_job(job: dict):
    """后台逐段合成；每段一好手机就能播，全部好后合并完整 mp3。"""
    pieces, tone, speed = job["pieces"], job["tone"], job["speed"]
    voice = fr.get_voice(job.get("voice"))
    try:
        if not fr.ensure_api(print):
            raise RuntimeError("api_v2 没启动，看电脑端日志")
        if not fr.ensure_voice_weights(voice, print):
            raise RuntimeError(f"音色「{voice['name']}」权重切换失败，看电脑端日志")
        with _synth_lock:
            if job["cancelled"]:
                job["state"] = "cancelled"; return
            job["state"] = "running"
            segs: list[Path] = []
            for i, piece in enumerate(pieces):
                if job["cancelled"]:
                    job["state"] = "cancelled"; break
                seg = job["dir"] / f"seg_{i:03d}.wav"
                if fr.synth_one(piece, speed, seg, tone=tone, voice=voice):
                    segs.append(seg)
                    job["ready"].append(i)  # 手机可取这一段了
                else:
                    job["failed"].append(i)
                    print(f"段 {i + 1}/{len(pieces)} 合成失败，跳过: {piece[:40]!r}")
            if job["state"] == "cancelled":
                return
            if not segs:
                raise RuntimeError("全部段落合成失败，看电脑端 female_reader.log")
            merged = fr.merge_segments_to_mp3(segs)
            if merged is None:
                raise RuntimeError("合并音频失败，看电脑端日志")
            job["full"] = merged
            job["state"] = "done"
    except Exception as e:
        job["state"] = "error"; job["error"] = str(e)
        print(f"任务失败: {e}")


def start_job(text: str, tone: str, speed: float, voice: str | None = None,
              start_segment: int = 1) -> dict:
    if tone not in fr.TONES:
        tone = fr.DEFAULT_TONE
    speed = max(0.5, min(1.6, float(speed or 1.0)))
    all_pieces = fr.segment_text(text or "")
    if not all_pieces:
        raise ValueError("没有可朗读的文字")
    start = min(max(1, int(start_segment or 1)), len(all_pieces))
    pieces = all_pieces[start - 1:]
    _cleanup_jobs()
    job = {"id": secrets.token_hex(8), "pieces": pieces, "tone": tone,
           "voice": fr.get_voice(voice)["name"], "start_segment": start,
           "total_all": len(all_pieces),
           "speed": speed, "ready": [], "failed": [], "state": "queued",
           "error": "", "full": None, "cancelled": False,
           "created": time.time(),
           "dir": Path(tempfile.mkdtemp(prefix="fr_mobile_"))}
    with _jobs_lock:
        _jobs[job["id"]] = job
    threading.Thread(target=_run_job, args=(job,), daemon=True).start()
    return job


def synthesize_mp3(text: str, tone: str, speed: float,
                   voice: str | None = None, start_segment: int = 1) -> Path:
    """旧接口：等全部合成后返回完整 mp3。"""
    job = start_job(text, tone, speed, voice, start_segment)
    while job["state"] in ("queued", "running"):
        time.sleep(0.5)
    if job["state"] != "done":
        raise RuntimeError(job["error"] or job["state"])
    return job["full"]


class Handler(BaseHTTPRequestHandler):
    server_version = "FemaleReaderMobile/1.1"

    def log_message(self, fmt, *args):
        print(f"{self.client_address[0]} {fmt % args}")

    def _send(self, code, body, ctype, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Expose-Headers", "Content-Disposition")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _job(self, q):
        with _jobs_lock:
            return _jobs.get((q.get("job") or [""])[0])

    def do_OPTIONS(self):
        self._send(204, b"", "text/plain")

    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            if WEB_HTML.exists():
                self._send(200, WEB_HTML.read_bytes(), "text/html; charset=utf-8")
            else:
                self._send(200, b"FemaleReader mobile server OK", "text/plain")
        elif u.path == "/health":
            self._json(200, {"ok": True, "api_ready": fr.api_ready(timeout=2),
                             "tones": list(fr.TONES), "voices": fr.voice_names(),
                             "streaming": True})
        elif u.path == "/tts/status":
            job = self._job(q)
            if not job:
                return self._json(404, {"ok": False, "error": "任务不存在或已过期"})
            self._json(200, {"ok": True, "state": job["state"],
                             "total": len(job["pieces"]),
                             "total_all": job.get("total_all", len(job["pieces"])),
                             "start_segment": job.get("start_segment", 1),
                             "voice": job.get("voice", ""),
                             "ready": job["ready"], "failed": job["failed"],
                             "error": job["error"],
                             "full_ready": job["full"] is not None})
        elif u.path == "/tts/seg":
            job = self._job(q)
            try:
                i = int((q.get("i") or ["-1"])[0])
            except ValueError:
                i = -1
            if not job or i not in job["ready"]:
                return self._json(404, {"ok": False, "error": "该段还没合成好"})
            seg = job["dir"] / f"seg_{i:03d}.wav"
            self._send(200, seg.read_bytes(), "audio/wav")
        elif u.path == "/tts/full":
            job = self._job(q)
            if not job or not job["full"]:
                return self._json(404, {"ok": False, "error": "完整 mp3 还没合并好"})
            out = job["full"]
            ctype = "audio/mpeg" if out.suffix.lower() == ".mp3" else "audio/wav"
            self._send(200, out.read_bytes(), ctype,
                       {"Content-Disposition": f'attachment; filename="{out.name}"'})
        else:
            self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            data = json.loads(self.rfile.read(length) or b"{}") if length else {}
        except Exception:
            data = {}
        try:
            if u.path == "/tts/segments":
                pieces = fr.segment_text(data.get("text", ""))
                self._json(200, {"ok": True, "total": len(pieces),
                                 "segments": pieces})
            elif u.path == "/tts/start":
                job = start_job(data.get("text", ""), data.get("tone", "正常"),
                                data.get("speed", 1.0), data.get("voice"),
                                data.get("start_segment", 1))
                self._json(200, {"ok": True, "job": job["id"],
                                 "total": len(job["pieces"]),
                                 "total_all": job["total_all"],
                                 "start_segment": job["start_segment"],
                                 "voice": job["voice"]})
            elif u.path == "/tts/cancel":
                job = self._job(q) or _jobs.get(data.get("job", ""))
                if job:
                    job["cancelled"] = True
                self._json(200, {"ok": True})
            elif u.path == "/tts":  # 旧整包接口
                out = synthesize_mp3(data.get("text", ""), data.get("tone", "正常"),
                                     data.get("speed", 1.0), data.get("voice"),
                                     data.get("start_segment", 1))
                ctype = "audio/mpeg" if out.suffix.lower() == ".mp3" else "audio/wav"
                self._send(200, out.read_bytes(), ctype,
                           {"Content-Disposition": f'attachment; filename="{out.name}"'})
            else:
                self._json(404, {"ok": False, "error": "not found"})
        except Exception as e:
            print(f"{u.path} 失败: {e}")
            self._json(500, {"ok": False, "error": str(e)})


def lan_ips() -> list[str]:
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127."))


def main() -> int:
    ap = argparse.ArgumentParser(description="FemaleReader 手机端服务（局域网，边合成边播放）")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=9882)
    args = ap.parse_args()
    threading.Thread(target=lambda: fr.ensure_api(print), daemon=True).start()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"FemaleReader 手机服务已启动: http://{args.host}:{args.port}")
    for ip in lan_ips():
        print(f"  手机浏览器打开 http://{ip}:{args.port}  /  APK 里填 IP {ip}")
    print("Ctrl+C 停止。仅局域网使用，不要映射到公网。")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
