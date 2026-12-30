# MobileVoiceReader training/export pipeline skeleton.
# Stages: check / prepare / train / export / package
# Unimplemented stages fail loudly.
import argparse, shutil, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
ASSETS_MODEL = ROOT / "android" / "app" / "src" / "main" / "assets" / "model"
REQUIRED = ["model.onnx", "tokens.txt"]
OPTIONAL = ["lexicon.txt"]

def cmd_check(args):
    ok = True
    if args.dataset:
        ds = Path(args.dataset); wavs = ds / "wavs"; lists = list(ds.glob("*.list"))
        print("dataset:", ds)
        print(" wavs:", len(list(wavs.glob("*.wav"))) if wavs.exists() else "missing")
        print(" list:", [p.name for p in lists] or "none")
        ok = wavs.exists() and bool(lists)
    print("assets/model:", ASSETS_MODEL)
    present = [p.name for p in ASSETS_MODEL.glob("*")] if ASSETS_MODEL.exists() else []
    print(" present:", present)
    print(" missing required:", [f for f in REQUIRED if f not in present] or "none")
    try:
        import torch
        print("torch", torch.__version__, "cuda", torch.cuda.is_available())
    except ImportError:
        print("torch: not installed (train/export need GPU env)")
    return 0 if ok else 1

def todo(stage, hint):
    print("[TODO]", stage, "not implemented:", hint, file=sys.stderr); return 2

def cmd_package(args):
    src = Path(args.model_dir)
    missing = [f for f in REQUIRED if not (src / f).exists()]
    if missing:
        print("missing", missing, file=sys.stderr); return 1
    ASSETS_MODEL.mkdir(parents=True, exist_ok=True)
    for name in REQUIRED + OPTIONAL:
        p = src / name
        if p.exists():
            shutil.copy2(p, ASSETS_MODEL / name); print("copied", name, p.stat().st_size)
    print("done: cd android && gradlew.bat assembleDebug")
    return 0

def main():
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("check"); p.add_argument("--dataset")
    sub.add_parser("prepare"); sub.add_parser("train"); sub.add_parser("export")
    p = sub.add_parser("package"); p.add_argument("--model-dir", required=True)
    a = ap.parse_args()
    if a.cmd == "check": return cmd_check(a)
    if a.cmd == "package": return cmd_package(a)
    hints = {"prepare": "list -> VITS filelist", "train": "VITS train on cloud GPU", "export": "export ONNX + tokens"}
    return todo(a.cmd, hints[a.cmd])

if __name__ == "__main__":
    sys.exit(main())
