#!/usr/bin/env python3
"""Freeze and replay one isolated Symon 322M SFT baseline. See REPRO_SFT.md."""
import argparse
import fcntl
import hashlib
import importlib.metadata
import json
import os
import platform
import random
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_SHA = "aa7df6d570f62400d4fcb1529fa6d301840e4bcc291d964bdd835b7a3857187a"
DATASET = "HuggingFaceH4/ultrachat_200k"
REVISION = "8049631"
FULL_REVISION = "8049631c405ae6576f93f445c6b8166f76f5505a"
SEED = 42
CONTEXT = 1024
COUNT = 2000
HERE = Path(__file__).resolve().parent
TRAINING_ROOT = HERE.parents[1]
REPO = TRAINING_ROOT.parent
ENGINE = REPO / "engine" / "training" / "transformer_torch"
TRAINER = HERE / "train_sft.py"
CODE = [Path(__file__).resolve(), TRAINER, ENGINE / "config_322m.py", ENGINE / "transformer_322m.py"]
ALLOWED_IN_REPO_DATA_DIR = (HERE / "data").resolve()
ALLOWED_IN_REPO_RUNS_DIR = (HERE / "runs").resolve()


def _is_gitignored_in_repo(target: Path, allowed_parent: Path) -> bool:
    """Allow project-local outputs strictly under documented gitignored data/ or runs/ dirs."""
    resolved = target.resolve()
    if not resolved.is_relative_to(allowed_parent):
        return False
    res = subprocess.run(
        ["git", "check-ignore", "-q", str(resolved)],
        cwd=REPO,
        capture_output=True,
    )
    return res.returncode == 0


def sha(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def encoded(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def now():
    return datetime.now(timezone.utc).isoformat()


def command(*args):
    return subprocess.check_output(args, text=True, cwd=REPO).strip()


def active_trainer():
    result = subprocess.run(["pgrep", "-af", r"[t]rain_(bin|sft)\.py|[r]un_2day_pipeline\.sh|[r]epro_sft\.py +run"],
                            capture_output=True, text=True)
    if result.returncode not in (0, 1):
        raise RuntimeError(f"Trainer discovery failed ({result.returncode})")
    for line in result.stdout.splitlines():
        if line.split(maxsplit=1)[0] not in {str(os.getpid()), str(os.getppid())}:
            raise RuntimeError("Another training process matched: " + line)


def prompt_key(row):
    x, y = row
    first = next((i for i, label in enumerate(y) if label != -100), None)
    if first is None or first == 0:
        raise ValueError("Example has no prompt or no assistant labels")
    return hashlib.sha256(encoded(x[:first])).hexdigest()


COMMERCIAL_SHA = "15ceae1d63a5627af4dbd9e207dd6bba4e8b157de05abc6f332eb1978f3a6eda"

def verify(data, expected_n=COUNT, *, commercial=False):
    if data["schema"] != (2 if commercial else 1) or data["context"] != CONTEXT or (not commercial and (data["dataset"] != DATASET or data["revision"] != REVISION)):
        raise ValueError("Unexpected frozen data provenance")
    train, val = data["train"], data["val"]
    if len(train) + len(val) != expected_n or not train or not val:
        raise ValueError("Unexpected frozen split sizes")
    keys = []
    for split in (train, val):
        group = set()
        for x, y in split:
            if not 1 <= len(x) == len(y) <= CONTEXT:
                raise ValueError("Invalid token row shape")
            if any(type(t) is not int or not 0 <= t < 50257 for t in x):
                raise ValueError("Invalid GPT-2 input token")
            if any(type(t) is not int or not (t == -100 or 0 <= t < 50257) for t in y):
                raise ValueError("Invalid label")
            group.add(prompt_key((x, y)))
        keys.append(group)
    if keys[0] & keys[1]:
        raise ValueError("Prompt group overlaps across train and validation")
    if len({encoded(row) for row in train + val}) != expected_n:
        raise ValueError("Duplicate tokenized row")
    return train, val


def load_local_shard_rows(manifest_path):
    """Verify every listed local train_sft Parquet shard (size + SHA-256) and stream rows offline in fixed order."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (
        manifest.get("schema") != 1
        or manifest.get("dataset") != DATASET
        or manifest.get("split") != "train_sft"
        or manifest.get("revision") != REVISION
        or manifest.get("full_revision") != FULL_REVISION
    ):
        raise ValueError("Unexpected local shard manifest provenance or revision")
    shards = manifest.get("shards") or []
    if not shards:
        raise ValueError("Shard manifest contains no shards")
    verified_paths = []
    for entry in shards:
        raw_path = Path(entry["path"])
        shard_path = raw_path if raw_path.is_absolute() else (manifest_path.parent / raw_path)
        if not shard_path.is_file():
            raise ValueError(f"Missing local shard: {shard_path}")
        actual_size = shard_path.stat().st_size
        if actual_size != int(entry["size_bytes"]):
            raise ValueError(f"Shard size mismatch for {shard_path.name}: {actual_size} != {entry['size_bytes']}")
        actual_sha = sha(shard_path)
        if actual_sha != str(entry["sha256"]).lower():
            raise ValueError(f"Shard hash mismatch for {shard_path.name}: {actual_sha} != {entry['sha256']}")
        verified_paths.append(shard_path)

    import pyarrow.parquet as pq

    for shard_path in verified_paths:
        pf = pq.ParquetFile(shard_path)
        for batch in pf.iter_batches(batch_size=512, columns=["messages"]):
            for messages in batch.column("messages").to_pylist():
                yield {"messages": messages or []}


def freeze(out, shards_manifest=None, count=COUNT):
    resolved_out = out.resolve()
    if resolved_out.is_relative_to(REPO) and not _is_gitignored_in_repo(resolved_out, ALLOWED_IN_REPO_DATA_DIR):
        raise ValueError("Keep frozen token data outside tracked checkout paths (use gitignored symon-322m-instruct/sft/data/ or an external path)")
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    if str(ENGINE) not in sys.path:
        sys.path.insert(0, str(ENGINE))
    import tiktoken
    import train_sft
    tokenizer = tiktoken.get_encoding("gpt2")
    extra_meta = {}
    if shards_manifest is not None:
        manifest_resolved = shards_manifest.resolve()
        rows = load_local_shard_rows(manifest_resolved)
        extra_meta = {
            "full_revision": FULL_REVISION,
            "shards_manifest_sha256": sha(manifest_resolved),
        }
    else:
        from datasets import load_dataset
        rows = load_dataset(DATASET, split="train_sft", revision=REVISION, streaming=True)
    seen, train, val = set(), [], []
    for row in rows:
        pair = train_sft._format_and_mask_dialogue(row.get("messages") or [], tokenizer, CONTEXT)
        if pair is None:
            continue
        blob = encoded(pair)
        if blob in seen:
            continue
        seen.add(blob)
        (val if int(prompt_key(pair)[:8], 16) % 20 == 0 else train).append(pair)
        if len(seen) == count:
            break
    data = dict(schema=1, dataset=DATASET, revision=REVISION, context=CONTEXT, train=train, val=val, **extra_meta)
    verify(data, expected_n=count)
    with out.open("xb") as f:
        f.write(encoded(data))
    print(f"{sha(out)}  {out}  train={len(train)} val={len(val)}")


def load_verified_split(frozen, expected):
    if sha(frozen) != expected.lower():
        raise ValueError("Frozen data digest mismatch")
    data = json.loads(frozen.read_text())
    commercial = expected.lower() == COMMERCIAL_SHA
    train, val = verify(data, expected_n=25661 if commercial else COUNT, commercial=commercial)
    if commercial and (len(train), len(val)) != (24384, 1277):
        raise ValueError("Unexpected commercial split counts")
    return train, val


def run(frozen, expected, base, out, max_steps=100):
    if sha(frozen) != expected.lower() or sha(base) != BASE_SHA:
        raise ValueError("Frozen data or 36k checkpoint digest mismatch")
    commercial = expected.lower() == COMMERCIAL_SHA
    if commercial and int(max_steps) != 2280:
        raise ValueError("Commercial run requires the recorded 2280-step recipe")
    train, val = load_verified_split(frozen, expected)
    rel = [str(f.relative_to(REPO)) for f in CODE]
    if command("git", "status", "--porcelain", "--", *rel):
        raise RuntimeError("Commit the runner and training modules before running")
    git = command("git", "rev-parse", "HEAD")
    if (out.is_relative_to(REPO) and not _is_gitignored_in_repo(out, ALLOWED_IN_REPO_RUNS_DIR)) or out.exists():
        raise ValueError("Use a new run directory in gitignored symon-322m-instruct/sft/runs/ or outside the checkout")
    active_trainer()
    gpu = command("nvidia-smi", "--query-gpu=name,driver_version,memory.free", "--format=csv,noheader,nounits")
    if len(gpu.splitlines()) != 1 or int(gpu.split(",")[-1].strip()) < 12000:
        raise RuntimeError("Expected one GPU with at least 12000 MiB free")
    # max_steps is the hard cap; the real run is bounded by the TrainingControlHook
    # wall-clock watchdog (default 7 hours) which SIGINTs train_sft.py so the
    # in-flight step completes and the last --save-every checkpoint is flushed.
    args = ["--init-from", str(base), "--checkpoint-dir", str(out / "checkpoints"),
            "--cache-path", str(out / "unused-cache.pt"), "--datasets", "ultrachat",
            "--max-examples", str(len(train) + len(val)), "--max-steps", str(int(max_steps)), "--micro-batch", "4",
            "--grad-accum", "8" if commercial else "4", "--warmup-steps", "10", "--eval-every", "25",
            "--save-every", "50", "--grad-ckpt"]
    out.mkdir(parents=False)
    (out / "manifest.json").write_bytes(encoded(dict(
        started_utc=now(), git=git, code_sha256={f: sha(REPO / f) for f in rel},
        checkpoint=str(base), checkpoint_sha256=BASE_SHA, frozen=str(frozen), frozen_sha256=expected.lower(),
        seed=SEED, train_rows=len(train), val_rows=len(val), dataset=("OpenAssistant/oasst2 + CohereLabs/aya_dataset" if commercial else DATASET),
        dataset_revision=(None if commercial else REVISION), full_dataset_revision=(None if commercial else FULL_REVISION),
        gpu=gpu, host=platform.platform(), python=sys.version, arguments=args,
        packages=sorted(f"{d.metadata.get('Name')}=={d.version}" for d in importlib.metadata.distributions()),
        strict_torch_determinism=True)))
    log = out / "training.log"
    status = "failed"
    receipt = {}
    try:
        with log.open("x") as f:
            child = subprocess.run([sys.executable, "-u", str(Path(__file__).resolve()), "_worker",
                                    str(frozen), expected, *args], cwd=out, stdout=f, stderr=subprocess.STDOUT,
                                   env={**os.environ, "PYTHONHASHSEED": str(SEED), "CUBLAS_WORKSPACE_CONFIG": ":4096:8",
                                        "HF_HUB_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1"})
        summary = json.loads((out / "checkpoints/run_summary.json").read_text()) if child.returncode == 0 else {}
        # Accept two clean outcomes: (1) the trainer finished max_steps, or
        # (2) the wall-clock watchdog SIGINTed it (exit 130) with at least one
        # checkpoint flushed. Anything else is a real failure.
        final_step = int(summary.get("final_step", 0))
        if child.returncode == 0 and final_step == int(max_steps):
            pass  # clean completion
        elif child.returncode in (130, -2) and (out / "checkpoints" / "latest.pt").is_file():
            pass  # safe-stop via SIGINT with a checkpoint
        else:
            raise RuntimeError(
                f"Training did not reach a safe stopping point (exit {child.returncode}, "
                f"final_step={final_step}, target={max_steps}); see {log}"
            )
        receipt = dict(summary=summary, artifact_sha256={
            name: sha(out / "checkpoints" / name) for name in ("best.pt", "latest.pt")})
        status = "complete"
        print(f"Completed: {out / 'result.json'}")
    finally:
        (out / "result.json").write_bytes(encoded(dict(status=status, finished_utc=now(), **receipt)))


def worker(args):
    import numpy as np
    import torch
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    if str(ENGINE) not in sys.path:
        sys.path.insert(0, str(ENGINE))
    import train_sft
    frozen, want = Path(args[0]), args[1]
    if sha(frozen) != want.lower():
        raise ValueError("Frozen data changed")
    rows = load_verified_split(frozen, want)
    random.seed(SEED)
    np.random.seed(SEED)
    torch.manual_seed(SEED)
    torch.use_deterministic_algorithms(True)
    torch.backends.cudnn.benchmark = False
    torch.backends.cudnn.deterministic = True
    print(f"Replay: Torch {torch.__version__}, CUDA {torch.version.cuda}, GPU {torch.cuda.get_device_name(0)}")
    train_sft.prepare_sft_dataset = lambda **kw: rows
    sys.argv = [str(TRAINER), *args[2:]]
    train_sft.main()


def main():
    if sys.argv[1:2] == ["_worker"]:
        worker(sys.argv[2:])
        return
    p = argparse.ArgumentParser(description=__doc__)
    cmds = p.add_subparsers(dest="action", required=True)
    f = cmds.add_parser("freeze", help="Prepare a fresh public training dataset without using the GPU")
    f.add_argument("output", type=Path)
    f.add_argument("--shards-manifest", type=Path, default=None,
                   help="Verify and read local train_sft Parquet shards strictly offline in fixed manifest order")
    f.add_argument("--count", type=int, default=COUNT,
                   help=(
                       "Total frozen dialogues (train + val) to produce. Default preserves the "
                       "2,000-dialogue reproducibility smoke split. Pass a larger count to freeze "
                       "the full eligible pinned corpus for the 7-hour wall-clock SFT run (the live "
                       "7h preflight requires at least 66,400 to clear the 3x epoch-exposure gate "
                       "at the 6,225-step hard cap x batch 32). The deterministic prompt-group "
                       "split (val = prompt_key % 20 == 0) and assistant-only masking are unchanged."
                   ))
    for name in ("verify", "run"):
        m = cmds.add_parser(name)
        m.add_argument("frozen", type=Path)
        m.add_argument("sha256")
        if name == "run":
            m.add_argument("base", type=Path)
            m.add_argument("output", type=Path)
            m.add_argument(
                "--max-steps",
                type=int,
                default=100,
                help=(
                    "Hard step cap passed to train_sft.py. Default 100 preserves the "
                    "baseline-smoke behavior; the TrainingControlHook catalog entry for "
                    "sft_chat_7h_from_36k passes the exposure-derived cap for the "
                    "7-hour budget."
                ),
            )
    a = p.parse_args()
    if a.action == "freeze":
        freeze(a.output, shards_manifest=a.shards_manifest, count=a.count)
    elif a.action == "verify":
        x, y = load_verified_split(a.frozen, a.sha256)
        print(f"Verified train={len(x)} val={len(y)}")
    else:
        with (Path.home() / ".symon-repro-sft.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run(a.frozen.resolve(), a.sha256, a.base.resolve(), a.output.resolve(),
                max_steps=a.max_steps)


if __name__ == "__main__":
    main()
