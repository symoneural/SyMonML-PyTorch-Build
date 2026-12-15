#!/usr/bin/env python3
"""Survey per-32 block maxima of real weights and compare 1-byte scale encodings.

Analysis only: CPU, read-only on checkpoints, no GPU, no kernels.
Usage: python -I scale_survey.py OUT_DIR
"""
import json, math, os, sys, time
import torch
from safetensors import safe_open

torch.set_num_threads(8)
torch.manual_seed(0)
F8 = torch.float8_e4m3fn
QWEN = "/home/google/.cache/qwen38-27b-hf"
SSD = "/home/google/.cache/symon-preview-models/sd/SSD-1B-A1111.safetensors"
OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)

SCHEMES = ["ideal_fp32", "A_e4m3_rne", "A_e4m3_ceil", "B_e8m0", "C_e4m3_x_tensor"]
SAMPLE_RATE = 1 / 32
HIST_LO, HIST_HI, HIST_BINS = -40.0, 8.0, 192  # log2(blockmax), 0.25 wide


def rne_e4m3(x):
    return x.clamp(-448.0, 448.0).to(F8).to(torch.float32)


def ceil_e4m3(x):
    """Smallest E4M3 value >= x (x >= 0), saturating at 448."""
    xc = x.clamp(max=448.0)
    r = xc.to(F8)
    bump = (r.to(torch.float32) < xc).to(torch.int16)
    u = (r.view(torch.uint8).to(torch.int16) + bump).to(torch.uint8)
    return u.view(F8).to(torch.float32)


def ceil_e8m0(x):
    """2^ceil(log2 x), as TE's cvt.rp.satfinite.ue8m0 (x > 0)."""
    e = torch.ceil(torch.log2(x)).clamp(-127, 127)
    return torch.exp2(e)


def recon(B, s):
    ok = s > 0
    safe = torch.where(ok, s, torch.ones_like(s))
    q = rne_e4m3(B / safe)
    return torch.where(ok, q * safe, torch.zeros_like(B))


def tensors():
    idx = json.load(open(f"{QWEN}/model.safetensors.index.json"))["weight_map"]
    layers = [0, 3, 16, 31, 32, 47, 63]
    for k in sorted(idx):
        f = f"{QWEN}/{idx[k]}"
        if k == "lm_head.weight":
            yield "LLM", "Qwen3.8-27B lm_head", f, k
        elif k.startswith("model.language_model.layers."):
            li = int(k.split(".")[3])
            if li in layers and k.endswith(".weight"):
                yield "LLM", "Qwen3.8-27B layers", f, k
        elif k.startswith("model.visual.blocks.") or k.startswith("model.visual.merger.linear"):
            if k.endswith(".weight"):
                yield "Encoder", "Qwen3.8 ViT (27 blocks)", f, k
    with safe_open(SSD, "pt") as h:
        keys = sorted(h.keys())
    for k in keys:
        if not k.endswith(".weight"):
            continue
        if k.startswith("conditioner.embedders.0.transformer.text_model.encoder."):
            yield "Encoder", "CLIP-L text", SSD, k
        elif k.startswith("conditioner.embedders.1.model.transformer.resblocks."):
            yield "Encoder", "CLIP-G text", SSD, k
        elif k.startswith("model.diffusion_model."):
            yield "Diffusers", "SSD-1B UNet", SSD, k


def as_matrix(t):
    if t.ndim == 2:
        return t
    if t.ndim == 4:  # conv [O, I, kh, kw] -> NHWC implicit-GEMM K order (kh, kw, I)
        return t.permute(0, 2, 3, 1).reshape(t.shape[0], -1)
    return None


def new_acc():
    return {
        "params": 0, "blocks": 0, "zero_bmax_blocks": 0, "energy": 0.0,
        "err": {s: 0.0 for s in SCHEMES}, "flushed": {s: 0 for s in SCHEMES},
        "dead_blocks": {s: 0 for s in SCHEMES}, "nonzero": 0,
        "grid_A": {"rne_to_zero": 0, "to_min_subnormal": 0, "subnormal": 0, "normal": 0},
        "grid_C": {"rne_to_zero": 0, "to_min_subnormal": 0, "subnormal": 0, "normal": 0},
        "hist": torch.zeros(HIST_BINS, dtype=torch.float64), "sample": [],
        "tensor_sqnr": {s: [] for s in SCHEMES}, "tensors": 0,
    }


def grid_count(x, g):
    g["rne_to_zero"] += int((x < 2.0 ** -10).sum())
    g["to_min_subnormal"] += int(((x >= 2.0 ** -10) & (x < 2.0 ** -9)).sum())
    g["subnormal"] += int(((x >= 2.0 ** -9) & (x < 2.0 ** -6)).sum())
    g["normal"] += int((x >= 2.0 ** -6).sum())


def process(W, acc, rec):
    M, K = W.shape
    nb = K // 32
    tamax = float(W.abs().max().float())
    g = tamax / (448.0 * 448.0) if tamax > 0 else 1.0
    rows = max(1, (1 << 25) // K)
    t_energy, t_err = 0.0, {s: 0.0 for s in SCHEMES}
    for r0 in range(0, M, rows):
        B = W[r0:r0 + rows].float().reshape(-1, nb, 32)
        bmax = B.abs().amax(-1, keepdim=True)
        pos = bmax > 0
        x = bmax / 448.0
        scales = {
            "ideal_fp32": x,
            "A_e4m3_rne": rne_e4m3(x),
            "A_e4m3_ceil": ceil_e4m3(x),
            "B_e8m0": torch.where(pos, ceil_e8m0(torch.where(pos, x, torch.ones_like(x))), torch.zeros_like(x)),
            "C_e4m3_x_tensor": ceil_e4m3(x / g) * g,
        }
        e = float((B.double() ** 2).sum())
        t_energy += e
        nzw = B != 0
        acc["nonzero"] += int(nzw.sum())
        for s, sc in scales.items():
            R = recon(B, sc)
            d = float(((B - R).double() ** 2).sum())
            t_err[s] += d
            acc["flushed"][s] += int((nzw & (R == 0)).sum())
            acc["dead_blocks"][s] += int((pos.squeeze(-1) & (R.abs().amax(-1) == 0)).sum())
        xb = x[pos]
        grid_count(xb, acc["grid_A"])
        grid_count(xb / g, acc["grid_C"])
        acc["zero_bmax_blocks"] += int((~pos).sum())
        lb = torch.log2(bmax[pos])
        acc["hist"] += torch.histc(lb, HIST_BINS, HIST_LO, HIST_HI).double()
        keep = torch.rand(lb.shape) < SAMPLE_RATE
        acc["sample"].append(lb[keep])
    acc["params"] += M * K
    acc["blocks"] += M * nb
    acc["energy"] += t_energy
    acc["tensors"] += 1
    rec["tensor_amax"] = tamax
    rec["sqnr_db"] = {}
    for s in SCHEMES:
        acc["err"][s] += t_err[s]
        v = 10 * math.log10(t_energy / t_err[s]) if t_err[s] > 0 else float("inf")
        if t_err[s] >= t_energy:
            v = 10 * math.log10(t_energy / t_err[s]) if t_err[s] > 0 else 0.0
        acc["tensor_sqnr"][s].append(v)
        rec["sqnr_db"][s] = v


def main():
    t0 = time.time()
    accs, recs, skipped = {}, [], []
    cur_file, handle = None, None
    for typ, sub, f, k in tensors():
        if f != cur_file:
            if handle is not None:
                handle.__exit__(None, None, None)
            handle = safe_open(f, "pt").__enter__()
            cur_file = f
        t = handle.get_tensor(k)
        W = as_matrix(t)
        if W is None or W.shape[1] % 32 != 0:
            skipped.append({"type": typ, "sub": sub, "key": k, "shape": list(t.shape), "params": t.numel()})
            continue
        rec = {"type": typ, "sub": sub, "key": k, "shape": list(t.shape), "dtype": str(t.dtype)}
        acc = accs.setdefault((typ, sub), new_acc())
        process(W, acc, rec)
        recs.append(rec)
        print(f"[{time.time() - t0:7.1f}s] {typ:9s} {k} {list(t.shape)} "
              f"A_rne={rec['sqnr_db']['A_e4m3_rne']:.1f}dB B={rec['sqnr_db']['B_e8m0']:.1f}dB", flush=True)
        del t, W
    if handle is not None:
        handle.__exit__(None, None, None)

    summary = {}
    for (typ, sub), a in accs.items():
        samp = torch.cat(a["sample"]).double()
        qs = torch.quantile(samp, torch.tensor([0.0, 0.001, 0.01, 0.5, 0.99, 1.0], dtype=torch.float64)) if samp.numel() <= 16_000_000 else None
        summary[f"{typ} | {sub}"] = {
            "tensors": a["tensors"], "params": a["params"], "blocks": a["blocks"],
            "zero_bmax_blocks": a["zero_bmax_blocks"],
            "blockmax_log2_quantiles": dict(zip(["min", "p0.1", "p1", "p50", "p99", "max"], [float(v) for v in qs])) if qs is not None else None,
            "blockmax_quantiles": dict(zip(["min", "p0.1", "p1", "p50", "p99", "max"], [float(2 ** v) for v in qs])) if qs is not None else None,
            "grid_A_scale=bmax/448": a["grid_A"],
            "grid_C_scale=bmax/(448*g)": a["grid_C"],
            "group_sqnr_db": {s: (10 * math.log10(a["energy"] / a["err"][s]) if a["err"][s] > 0 else None) for s in SCHEMES},
            "worst_tensor_sqnr_db": {s: min(a["tensor_sqnr"][s]) for s in SCHEMES},
            "median_tensor_sqnr_db": {s: sorted(a["tensor_sqnr"][s])[len(a["tensor_sqnr"][s]) // 2] for s in SCHEMES},
            "flushed_nonzero_weights_frac": {s: a["flushed"][s] / max(1, a["nonzero"]) for s in SCHEMES},
            "dead_blocks_frac": {s: a["dead_blocks"][s] / max(1, a["blocks"] - a["zero_bmax_blocks"]) for s in SCHEMES},
            "hist_log2_blockmax": {"lo": HIST_LO, "hi": HIST_HI, "bins": HIST_BINS, "counts": a["hist"].tolist()},
        }
    json.dump({"summary": summary, "tensors": recs, "skipped": skipped,
               "seconds": time.time() - t0}, open(f"{OUT}/scale_survey.json", "w"), indent=1)
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "hist_log2_blockmax"} for k, v in summary.items()}, indent=1))
    print("skipped:", len(skipped), "tensors,", sum(s["params"] for s in skipped), "params")
    print(f"done in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
