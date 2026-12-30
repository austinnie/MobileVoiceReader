#!/usr/bin/env python3
"""GPT-SoVITS 训练流水线: 数据集格式化 -> SoVITS(s2) -> GPT(s1) -> 部署 CPUFast。

重要: GPT-SoVITS-CPUFast 是推理版, 训练入口已被删。所以训练用完整整合包
GPT-SoVITS-v2pro-20250604 (runtime/python.exe), 产物权重再给 CPUFast 推理用。

用法(脚本在 FemaleReader, 在 E:\\SD_OpenVINO\\FemaleReader 下执行):
    python train_voice.py check                 # 只检查路径/数据集/预训练
    python train_voice.py all                   # 格式化+SoVITS+GPT 一条龙(断点续跑)
    python train_voice.py prepare               # 只做数据集格式化 1a/1b/1c
    python train_voice.py sovits --sovits-epochs 8
    python train_voice.py gpt --gpt-epochs 15
    python train_voice.py deploy                # 找最新权重, 打印 voices.json 片段
    python train_voice.py all --dry-run         # 只打印将执行的命令

默认: 数据集 male-voice-dataset(.zip 存在会自动解压), 实验名 male, 版本 v2Pro。
CPU 训练很慢(无独显): batch 默认 2, fp16 关闭。日志 logs/<exp>/train_voice.log,
状态 logs/<exp>/pipeline_state.json, 已完成步骤自动跳过(--force 重跑)。
"""
import argparse, json, os, re, shutil, subprocess, sys, time, zipfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent       # FemaleReader(脚本/执行目录)
BASE = SCRIPT_DIR.parent / "GPT-SoVITS"            # 数据/完整包所在目录
HERE = BASE                                        # 兼容旧逻辑: 数据集相对此目录
FULL = BASE / "GPT-SoVITS-v2pro-20250604"          # 完整整合包(训练)
CPUFAST = SCRIPT_DIR.parent / "GPT-SoVITS-CPUFast"  # 推理版(不放数据集)
PRETRAINED = {
    "v2Pro": ("GPT_SoVITS/pretrained_models/v2Pro/s2Gv2Pro.pth",
              "GPT_SoVITS/pretrained_models/v2Pro/s2Dv2Pro.pth",
              "GPT_SoVITS/pretrained_models/s1v3.ckpt"),
    "v2ProPlus": ("GPT_SoVITS/pretrained_models/v2Pro/s2Gv2ProPlus.pth",
                  "GPT_SoVITS/pretrained_models/v2Pro/s2Dv2ProPlus.pth",
                  "GPT_SoVITS/pretrained_models/s1v3.ckpt"),
}


class Pipe:
    def __init__(self, args):
        self.a = args
        self.exp_dir = FULL / "logs" / args.exp
        self.state_path = self.exp_dir / "pipeline_state.json"
        self.log_path = self.exp_dir / "train_voice.log"
        self.state = {}
        if self.state_path.exists():
            self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.python = Path(args.python) if args.python else FULL / "runtime" / "python.exe"

    def log(self, msg):
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True)
        if not self.a.dry_run:
            self.exp_dir.mkdir(parents=True, exist_ok=True)
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")

    def save_state(self):
        if not self.a.dry_run:
            self.exp_dir.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(json.dumps(self.state, ensure_ascii=False, indent=1),
                                       encoding="utf-8")

    def dataset(self):
        ds = Path(self.a.dataset)
        if not ds.is_absolute():
            ds = HERE / ds
        if not ds.exists() and ds.with_suffix(".zip").exists():
            self.log(f"解压数据集 {ds.with_suffix('.zip').name} -> {ds.name}")
            if not self.a.dry_run:
                with zipfile.ZipFile(ds.with_suffix(".zip")) as z:
                    z.extractall(HERE)
        lists = sorted(ds.glob("*.list")) if ds.exists() else []
        if not lists:
            sys.exit(f"找不到数据集标注 .list: {ds} (先跑 make_voice_dataset.py)")
        return ds, lists[0]

    def check(self):
        ds, lst = self.dataset()
        n = len([l for l in lst.read_text(encoding="utf-8").splitlines() if l.strip()])
        s2g, s2d, s1 = PRETRAINED[self.a.version]
        items = [("完整包", FULL), ("runtime python", self.python),
                 ("数据集", ds), ("标注", lst), ("CPUFast(推理)", CPUFAST),
                 ("预训练 s2G", FULL / s2g), ("预训练 s2D", FULL / s2d),
                 ("预训练 s1", FULL / s1),
                 ("BERT", FULL / "GPT_SoVITS/pretrained_models/chinese-roberta-wwm-ext-large"),
                 ("HuBERT", FULL / "GPT_SoVITS/pretrained_models/chinese-hubert-base"),
                 ("SV", FULL / "GPT_SoVITS/pretrained_models/sv/pretrained_eres2netv2w24s4ep4.ckpt")]
        ok = True
        for name, p in items:
            print(f"{'OK ' if p.exists() else '缺失'} {name}: {p}")
            ok &= p.exists()
        print(f"标注段数: {n}, 实验目录: {self.exp_dir}, 已完成: {list(self.state)}")
        print("注意: CPUFast 无训练入口, 训练在完整包跑, 权重给 CPUFast 推理。")
        return ok

    def run_step(self, name, cmd, env_extra, done_check):
        if self.state.get(name) and not self.a.force and done_check():
            self.log(f"跳过已完成步骤 {name} (--force 可重跑)")
            return
        env = dict(os.environ, version=self.a.version, is_half="False",
                   _CUDA_VISIBLE_DEVICES="0", KMP_DUPLICATE_LIB_OK="TRUE", **env_extra)
        self.log(f"=== {name}: {' '.join(map(str, cmd))}")
        if self.a.dry_run:
            return
        self.exp_dir.mkdir(parents=True, exist_ok=True)
        with open(self.log_path, "a", encoding="utf-8") as lf:
            p = subprocess.Popen(cmd, cwd=FULL, env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                 errors="replace")
            for line in p.stdout:
                print(line, end="", flush=True)
                lf.write(line)
            rc = p.wait()
        if rc != 0:
            sys.exit(f"步骤 {name} 失败 rc={rc}, 看日志 {self.log_path}")
        self.state[name] = time.strftime("%Y-%m-%d %H:%M:%S")
        self.save_state()

    def merge_parts(self):
        """prepare 产物带分片后缀(2-name2text-0.txt/6-name2semantic-0.tsv),
        训练要无后缀合并文件(data_utils assert path2)。WebUI 原本做这步合并。"""
        if self.a.dry_run or not self.exp_dir.exists():
            return
        for pattern, out, header in (
                ("2-name2text-*.txt", "2-name2text.txt", None),
                ("6-name2semantic-*.tsv", "6-name2semantic.tsv",
                 "item_name\tsemantic_audio")):
            parts = sorted(p for p in self.exp_dir.glob(pattern)
                           if p.name != out)
            if not parts:
                continue
            lines = []
            for p in parts:
                lines += [l for l in p.read_text(encoding="utf-8").splitlines()
                          if l.strip() and l.strip() != header]
            if header:
                lines.insert(0, header)
            (self.exp_dir / out).write_text("\n".join(lines) + "\n",
                                           encoding="utf-8")
            self.log(f"合并分片 {[p.name for p in parts]} -> {out} ({len(lines)}行)")

    def prepare(self):
        self.merge_parts()  # 已有分片先合并, 断点续跑不重跑 prepare
        ds, lst = self.dataset()
        s2g, _, _ = PRETRAINED[self.a.version]
        base = {"inp_text": str(lst), "inp_wav_dir": str(ds / "wavs"),
                "exp_name": self.a.exp, "opt_dir": str(self.exp_dir),
                "i_part": "0", "all_parts": "1"}
        py = str(self.python)
        self.run_step("1a_text", [py, "-s", "GPT_SoVITS/prepare_datasets/1-get-text.py"],
                      {**base, "bert_pretrained_dir":
                       "GPT_SoVITS/pretrained_models/chinese-roberta-wwm-ext-large"},
                      lambda: (self.exp_dir / "2-name2text.txt").exists())
        self.run_step("1b_hubert", [py, "-s", "GPT_SoVITS/prepare_datasets/2-get-hubert-wav32k.py"],
                      {**base, "cnhubert_base_dir":
                       "GPT_SoVITS/pretrained_models/chinese-hubert-base",
                       "sv_path": "GPT_SoVITS/pretrained_models/sv/pretrained_eres2netv2w24s4ep4.ckpt"},
                      lambda: (self.exp_dir / "4-cnhubert").exists())
        self.run_step("1b_sv", [py, "-s", "GPT_SoVITS/prepare_datasets/2-get-sv.py"],
                      {**base, "cnhubert_base_dir":
                       "GPT_SoVITS/pretrained_models/chinese-hubert-base",
                       "sv_path": "GPT_SoVITS/pretrained_models/sv/pretrained_eres2netv2w24s4ep4.ckpt"},
                      lambda: (self.exp_dir / "7-sv_cn").exists())
        self.run_step("1c_semantic", [py, "-s", "GPT_SoVITS/prepare_datasets/3-get-semantic.py"],
                      {**base, "pretrained_s2G": s2g,
                       "s2config_path": f"GPT_SoVITS/configs/s2{self.a.version}.json"},
                      lambda: (self.exp_dir / "6-name2semantic.tsv").exists())
        self.merge_parts()

    def sovits(self):
        self.merge_parts()
        s2g, s2d, _ = PRETRAINED[self.a.version]
        cfg = json.loads((FULL / f"GPT_SoVITS/configs/s2{self.a.version}.json")
                         .read_text(encoding="utf-8"))
        cfg["train"].update(batch_size=self.a.batch_size, epochs=self.a.sovits_epochs,
                            fp16_run=False, pretrained_s2G=s2g, pretrained_s2D=s2d,
                            save_every_epoch=self.a.save_every, if_save_latest=True,
                            if_save_every_weights=True, gpu_numbers="0",
                            text_low_lr_rate=0.4, grad_ckpt=False, lora_rank=0)
        cfg["model"]["version"] = self.a.version
        cfg["data"]["exp_dir"] = cfg["s2_ckpt_dir"] = str(self.exp_dir)
        cfg["save_weight_dir"] = str(FULL / f"SoVITS_weights_{self.a.version}")
        cfg["name"] = self.a.exp
        cfg["version"] = self.a.version
        tmp = self.exp_dir / "tmp_s2.json"
        if not self.a.dry_run:
            self.exp_dir.mkdir(parents=True, exist_ok=True)
            (self.exp_dir / f"logs_s2_{self.a.version}").mkdir(exist_ok=True)
            tmp.write_text(json.dumps(cfg), encoding="utf-8")
        self.run_step("sovits", [str(self.python), "-s", "GPT_SoVITS/s2_train.py",
                                 "--config", str(tmp)], {},
                      lambda: bool(list((FULL / f"SoVITS_weights_{self.a.version}")
                                        .glob(f"{self.a.exp}*.pth"))))

    def gpt(self):
        _, _, s1 = PRETRAINED[self.a.version]
        text = (FULL / "GPT_SoVITS/configs/s1longer-v2.yaml").read_text(encoding="utf-8")
        text = re.sub(r"(?m)^  epochs:.*$", f"  epochs: {self.a.gpt_epochs}", text)
        text = re.sub(r"(?m)^  batch_size:.*$", f"  batch_size: {self.a.batch_size}", text)
        text = re.sub(r"(?m)^  precision:.*$", "  precision: 32", text)
        text = re.sub(r"(?m)^  save_every_n_epoch:.*$",
                      f"  save_every_n_epoch: {self.a.save_every}", text)
        text += (f"\npretrained_s1: {s1}\n"
                 f"train_semantic_path: {self.exp_dir}/6-name2semantic.tsv\n"
                 f"train_phoneme_path: {self.exp_dir}/2-name2text.txt\n"
                 f"output_dir: {self.exp_dir}/logs_s1_{self.a.version}\n")
        text = text.replace("\\", "/")
        # train: 段内追加键
        text = text.replace("train:\n", "train:\n"
                            f"  exp_name: {self.a.exp}\n"
                            "  if_dpo: false\n  if_save_latest: true\n"
                            "  if_save_every_weights: true\n"
                            f"  half_weights_save_dir: {FULL}/GPT_weights_{self.a.version}\n"
                            .replace("\\", "/"), 1)
        tmp = self.exp_dir / "tmp_s1.yaml"
        if not self.a.dry_run:
            self.exp_dir.mkdir(parents=True, exist_ok=True)
            (self.exp_dir / f"logs_s1_{self.a.version}").mkdir(exist_ok=True)
            tmp.write_text(text, encoding="utf-8")
        self.run_step("gpt", [str(self.python), "-s", "GPT_SoVITS/s1_train.py",
                              "--config_file", str(tmp)], {"hz": "25hz"},
                      lambda: bool(list((FULL / f"GPT_weights_{self.a.version}")
                                        .glob(f"{self.a.exp}*.ckpt"))))

    def deploy(self):
        sov = sorted((FULL / f"SoVITS_weights_{self.a.version}").glob(f"{self.a.exp}*.pth"),
                     key=lambda p: p.stat().st_mtime)
        gpt = sorted((FULL / f"GPT_weights_{self.a.version}").glob(f"{self.a.exp}*.ckpt"),
                     key=lambda p: p.stat().st_mtime)
        if not sov or not gpt:
            sys.exit(f"权重未找到 sovits={sov} gpt={gpt}, 先训练")
        ds, lst = self.dataset()
        first = lst.read_text(encoding="utf-8").splitlines()[0].split("|")
        ref = ds / first[0]
        snippet = {"name": self.a.exp, "ref_audio": str(ref), "ref_text": first[3],
                   "ref_lang": "zh", "gpt_weights": str(gpt[-1]),
                   "sovits_weights": str(sov[-1]), "enabled": True}
        print("最新权重:\n ", gpt[-1], "\n ", sov[-1])
        print(f"把下面一条加进 {SCRIPT_DIR / 'voices.json'} 的 voices 数组, 重启后切换:")
        print(f"数据集在 {BASE}, 训练完整包在 {FULL}, CPUFast 只推理: {CPUFAST}")
        print(json.dumps(snippet, ensure_ascii=False, indent=2))
        print("CPUFast 推理不用拷贝权重, voices.json 填绝对路径即可(api_v2 9881)。")
        print("权重/克隆音频不要提交公开仓库。")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("step", choices=["check", "prepare", "sovits", "gpt", "all", "deploy"])
    ap.add_argument("--dataset", default="male-voice-dataset")
    ap.add_argument("--exp", default="male")
    ap.add_argument("--version", default="v2Pro", choices=list(PRETRAINED))
    ap.add_argument("--sovits-epochs", type=int, default=8)
    ap.add_argument("--gpt-epochs", type=int, default=15)
    ap.add_argument("--batch-size", type=int, default=2, help="CPU 训练默认2")
    ap.add_argument("--save-every", type=int, default=4)
    ap.add_argument("--python", help="默认完整包 runtime/python.exe")
    ap.add_argument("--force", action="store_true", help="重跑已完成步骤")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    pipe = Pipe(args)
    if args.step == "check":
        return 0 if pipe.check() else 1
    if not pipe.check() and not args.dry_run:
        sys.exit("检查未通过, 先补齐缺失项")
    if args.step in ("prepare", "all"):
        pipe.prepare()
    if args.step in ("sovits", "all"):
        pipe.sovits()
    if args.step in ("gpt", "all"):
        pipe.gpt()
    if args.step == "deploy" or (args.step == "all" and not args.dry_run):
        pipe.deploy()
    pipe.log("完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
