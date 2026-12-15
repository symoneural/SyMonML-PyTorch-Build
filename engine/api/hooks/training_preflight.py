"""Launch-time preflight checks for SymonTraining long GPU pipelines."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from engine.api.hooks.training_catalog import (
    BASE_CKPT_REL,
    BASE_CKPT_SHA256,
    FROZEN_SPLIT_DIGEST_REL,
    FROZEN_SPLIT_REL,
    GRAD_ACCUM,
    HELDOUT_FRESH_REL,
    LOGS_DIR,
    MANIFEST_DIGEST_REL,
    MANIFEST_REL,
    MAX_ITEM_EPOCH_EXPOSURE,
    MAX_STEPS_HARD_CAP,
    MICRO_BATCH,
    PIPELINE_2DAY_EXPORT_OUT_REL,
    PRETRAIN_CKPT_DIR_REL,
    RUNS_ROOT_REL,
    SAFE_STOP_MARGIN_SEC,
    SCRIPT_2DAY_REL,
    SOURCES_DIR_REL,
    STACK_ROOT,
    TARGET_RUN_HOURS,
    TRAINING_ROOT,
    sha256_of_file,
)


def read_first_token(path: Path) -> str:
    if not path.is_file():
        return ""
    tokens = path.read_text(encoding="utf-8", errors="ignore").split()
    return tokens[0] if tokens else ""


def _check_base_checkpoint(
    *,
    base_ckpt: Path,
    expected_sha: str,
    checks: list[dict[str, Any]],
    reasons: list[str],
    blockers: list[str],
    details: dict[str, Any],
    detailed_mismatch: bool,
) -> str | None:
    measured_sha = sha256_of_file(base_ckpt)
    details["base_checkpoint"] = str(base_ckpt)
    details["base_checkpoint_sha256"] = measured_sha
    details["base_checkpoint_sha256_expected"] = expected_sha
    if measured_sha is None:
        checks.append({"id": "base_ckpt_present", "status": "fail", "detail": f"missing: {base_ckpt}"})
        reasons.append(f"Base checkpoint missing on disk: {base_ckpt}")
        blockers.append("base_ckpt_missing")
    elif measured_sha != expected_sha:
        if detailed_mismatch:
            checks.append({"id": "base_ckpt_sha", "status": "fail", "detail": f"expected {expected_sha}, got {measured_sha}"})
            reasons.append(
                f"Base checkpoint SHA-256 does not match the pinned 36k reference "
                f"({expected_sha[:16]}\u2026 expected, {measured_sha[:16]}\u2026 measured). "
                "This would silently train from a different starting point than the UI claims."
            )
        else:
            checks.append({"id": "base_ckpt_sha", "status": "fail", "detail": f"expected {expected_sha[:16]}…, got {measured_sha[:16]}…"})
            reasons.append("Base checkpoint SHA-256 does not match the pinned 36k reference.")
        blockers.append("base_ckpt_sha_mismatch")
    else:
        checks.append({"id": "base_ckpt_sha", "status": "pass", "detail": f"sha256 {measured_sha[:16]}\u2026"})
    return measured_sha


def _check_gpu_guard(
    busy: dict[str, Any] | None,
    checks: list[dict[str, Any]],
    reasons: list[str],
    blockers: list[str],
) -> None:
    if busy is not None:
        detail = f"GPU busy with {busy.get('job_id')} (run_id={busy.get('run_id')})"
        checks.append({"id": "no_competing_trainer", "status": "fail", "detail": detail})
        reasons.append(
            f"Another GPU trainer is holding the single-GPU guard: "
            f"job={busy.get('job_id')} run_id={busy.get('run_id')}. Stop it first."
        )
        blockers.append("gpu_busy")
    else:
        checks.append({"id": "no_competing_trainer", "status": "pass", "detail": "GPU lock free"})


def _check_gitignored(
    probe_dir: Path,
    *,
    check_id: str,
    pass_detail: str,
    fail_detail: str,
    fail_reason: str,
    fail_blocker: str,
    checks: list[dict[str, Any]],
    reasons: list[str],
    blockers: list[str],
) -> None:
    if not probe_dir.resolve().is_relative_to(STACK_ROOT.resolve()):
        checks.append({"id": check_id, "status": "pass", "detail": f"outside repo: {pass_detail}"})
        return
    try:
        res = subprocess.run(
            ["git", "check-ignore", "-q", str(probe_dir / ".preflight-probe")],
            cwd=str(STACK_ROOT),
            capture_output=True,
            timeout=5,
        )
        if res.returncode == 0:
            checks.append({"id": check_id, "status": "pass", "detail": pass_detail})
        else:
            checks.append({"id": check_id, "status": "fail", "detail": fail_detail})
            reasons.append(fail_reason)
            blockers.append(fail_blocker)
    except Exception as exc:
        checks.append({"id": check_id, "status": "fail", "detail": str(exc)})
        if check_id == "runs_root_gitignored":
            reasons.append(f"Could not verify output dir is gitignored: {exc}")
            blockers.append("gitignore_check_failed")


def run_preflight_sft_chat_7h(active_gpu_job: dict[str, Any] | None) -> dict[str, Any]:
    """Server-authoritative preflight for Train Symon Chat (commercial-readiness 7h)."""
    checks: list[dict[str, Any]] = []
    reasons: list[str] = []
    blockers: list[str] = []
    details: dict[str, Any] = {}
    loaded_manifest: dict[str, Any] | None = None

    base_ckpt = TRAINING_ROOT / BASE_CKPT_REL
    _check_base_checkpoint(
        base_ckpt=base_ckpt,
        expected_sha=BASE_CKPT_SHA256,
        checks=checks,
        reasons=reasons,
        blockers=blockers,
        details=details,
        detailed_mismatch=True,
    )

    manifest_path = TRAINING_ROOT / MANIFEST_REL
    manifest_digest_path = TRAINING_ROOT / MANIFEST_DIGEST_REL
    details["manifest_path"] = str(manifest_path)
    details["manifest_digest_path"] = str(manifest_digest_path)
    manifest_bytes_sha = sha256_of_file(manifest_path)
    if manifest_bytes_sha is None:
        checks.append({"id": "manifest_present", "status": "fail", "detail": f"missing: {manifest_path}"})
        reasons.append(
            f"MANIFEST.json missing at {manifest_path}. The commercial-readiness 7h run requires "
            "a MANIFEST that records which pinned HuggingFace revisions, source files, SHAs, "
            "licenses, split hash, and run scope (budget, batch, steps) this run would use."
        )
        blockers.append("manifest_missing")
    else:
        checks.append({"id": "manifest_present", "status": "pass", "detail": f"sha256 {manifest_bytes_sha[:16]}\u2026"})
        if not manifest_digest_path.is_file():
            checks.append({"id": "manifest_digest", "status": "fail", "detail": f"missing: {manifest_digest_path}"})
            reasons.append(f"MANIFEST digest file missing: {manifest_digest_path}")
            blockers.append("manifest_digest_missing")
        else:
            recorded = read_first_token(manifest_digest_path)
            if recorded == manifest_bytes_sha:
                checks.append({"id": "manifest_digest", "status": "pass", "detail": f"matches {recorded[:16]}\u2026"})
            else:
                checks.append({"id": "manifest_digest", "status": "fail", "detail": f"recorded {recorded[:16]}\u2026, actual {manifest_bytes_sha[:16]}\u2026"})
                reasons.append(
                    "MANIFEST.json bytes have been altered since the recorded digest was written. "
                    "Re-run the freezer so MANIFEST.sha256 reflects the real MANIFEST bytes."
                )
                blockers.append("manifest_digest_mismatch")
        try:
            loaded_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            checks.append({"id": "manifest_parse", "status": "fail", "detail": str(exc)})
            reasons.append(f"MANIFEST.json failed to parse: {exc}")
            blockers.append("manifest_corrupt")
            loaded_manifest = None

    frozen = TRAINING_ROOT / FROZEN_SPLIT_REL
    digest_file = TRAINING_ROOT / FROZEN_SPLIT_DIGEST_REL
    split_rows_train = 0
    split_rows_val = 0
    measured_split_sha = sha256_of_file(frozen)
    details["frozen_split"] = str(frozen)
    details["frozen_split_measured_sha256"] = measured_split_sha
    if measured_split_sha is None:
        checks.append({"id": "frozen_split_present", "status": "fail", "detail": f"missing: {frozen}"})
        reasons.append(f"Frozen split missing at {frozen}.")
        blockers.append("frozen_split_missing")
    else:
        checks.append({"id": "frozen_split_present", "status": "pass", "detail": f"sha256 {measured_split_sha[:16]}\u2026"})
        if digest_file.is_file():
            recorded = read_first_token(digest_file)
            if recorded == measured_split_sha:
                checks.append({"id": "frozen_split_digest", "status": "pass", "detail": f"matches {recorded[:16]}\u2026"})
            else:
                checks.append({"id": "frozen_split_digest", "status": "fail", "detail": f"recorded {recorded[:16]}\u2026, actual {measured_split_sha[:16]}\u2026"})
                reasons.append("sft_chat.sha256 does not match sft_chat.json bytes.")
                blockers.append("frozen_split_digest_mismatch")
        else:
            checks.append({"id": "frozen_split_digest", "status": "fail", "detail": f"missing: {digest_file}"})
            reasons.append(f"Frozen split digest file missing: {digest_file}")
            blockers.append("frozen_split_digest_missing")
        if loaded_manifest is not None:
            manifest_split_sha = ((loaded_manifest.get("split") or {}).get("split_sha256") or "").lower()
            if manifest_split_sha and manifest_split_sha == measured_split_sha:
                checks.append({"id": "manifest_split_sha_match", "status": "pass", "detail": f"manifest and disk agree on {manifest_split_sha[:16]}\u2026"})
            elif manifest_split_sha:
                checks.append({"id": "manifest_split_sha_match", "status": "fail", "detail": f"manifest={manifest_split_sha[:16]}\u2026, disk={measured_split_sha[:16]}\u2026"})
                reasons.append(
                    "sft_chat.json bytes do not match the SHA recorded in MANIFEST.split.split_sha256. "
                    "Either the split was rewritten and the manifest wasn't re-sealed, or vice versa."
                )
                blockers.append("manifest_split_sha_mismatch")
            else:
                checks.append({"id": "manifest_split_sha_match", "status": "fail", "detail": "MANIFEST.split.split_sha256 is missing"})
                reasons.append("MANIFEST.split.split_sha256 is not recorded; cannot verify split bytes match the evidence block.")
                blockers.append("manifest_split_sha_missing")

    if loaded_manifest is not None:
        sources_meta = []
        all_sources_ok = True
        for src_entry in (loaded_manifest.get("sources") or []):
            name = src_entry.get("name", "?")
            revision = src_entry.get("revision", "")
            license_ = src_entry.get("license", "")
            url_prefix = src_entry.get("source_url_prefix", "")
            file_results = []
            for finfo in (src_entry.get("files") or []):
                rel_name = finfo.get("name", "")
                local_name = rel_name.split("/")[-1]
                short = "oasst2" if "oasst2" in name.lower() else ("aya" if "aya" in name.lower() else name.lower().split("/")[-1])
                local_file = TRAINING_ROOT / SOURCES_DIR_REL / short / local_name
                want_sha = (finfo.get("sha256") or "").lower()
                want_size = int(finfo.get("size") or 0)
                got_size = local_file.stat().st_size if local_file.is_file() else None
                got_sha = sha256_of_file(local_file)
                ok = (got_sha is not None and got_sha == want_sha and (not want_size or got_size == want_size))
                file_results.append({
                    "name": rel_name,
                    "local_path": str(local_file),
                    "expected_sha256": want_sha,
                    "measured_sha256": got_sha,
                    "expected_size_bytes": want_size,
                    "measured_size_bytes": got_size,
                    "ok": ok,
                })
                if not ok:
                    all_sources_ok = False
            sources_meta.append({
                "name": name, "revision": revision, "license": license_,
                "source_url_prefix": url_prefix, "files": file_results,
            })
        details["sources_evidence"] = sources_meta
        if sources_meta and all_sources_ok:
            checks.append({"id": "source_bytes_verified", "status": "pass", "detail": f"{len(sources_meta)} source(s), all file SHA-256 match manifest"})
        elif not sources_meta:
            checks.append({"id": "source_bytes_verified", "status": "fail", "detail": "MANIFEST.sources[] is empty"})
            reasons.append("MANIFEST lists no sources; cannot verify data provenance.")
            blockers.append("manifest_sources_empty")
        else:
            checks.append({"id": "source_bytes_verified", "status": "fail", "detail": "at least one source file is missing or has mismatched SHA-256"})
            reasons.append(
                "At least one source file named in MANIFEST.sources does not exist on disk at the "
                "expected path or does not match its recorded SHA-256. Re-download or re-freeze "
                "so bytes match the evidence block."
            )
            blockers.append("source_bytes_mismatch")

        missing_license = [s["name"] for s in (loaded_manifest.get("sources") or []) if not s.get("license")]
        missing_revision = [s["name"] for s in (loaded_manifest.get("sources") or []) if not s.get("revision")]
        if missing_license:
            checks.append({"id": "source_license_recorded", "status": "fail", "detail": f"missing license on: {missing_license}"})
            reasons.append(f"MANIFEST.sources entries missing license field: {missing_license}")
            blockers.append("source_license_missing")
        else:
            checks.append({"id": "source_license_recorded", "status": "pass", "detail": "every source has a recorded license"})
        if missing_revision:
            checks.append({"id": "source_revision_recorded", "status": "fail", "detail": f"missing revision on: {missing_revision}"})
            reasons.append(f"MANIFEST.sources entries missing revision: {missing_revision}")
            blockers.append("source_revision_missing")
        else:
            checks.append({"id": "source_revision_recorded", "status": "pass", "detail": "every source has a pinned revision"})

    run_scope = (loaded_manifest or {}).get("run_scope") or {}
    batch = int(run_scope.get("effective_batch") or (MICRO_BATCH * GRAD_ACCUM))
    max_steps = int(run_scope.get("max_steps_cap") or MAX_STEPS_HARD_CAP)
    items_seen = max_steps * batch
    total_asst_tokens_train = 0
    total_rows_scanned = 0
    if frozen.is_file():
        try:
            data = json.loads(frozen.read_text(encoding="utf-8"))
            split_rows_train = len(data.get("train") or [])
            split_rows_val = len(data.get("val") or [])
            for row in data.get("train") or []:
                try:
                    tgt = row[1]
                except Exception:
                    continue
                total_rows_scanned += 1
                total_asst_tokens_train += sum(1 for v in tgt if v != -100)
        except Exception as exc:
            checks.append({"id": "frozen_split_parse", "status": "fail", "detail": str(exc)})
            reasons.append(f"Frozen split failed to parse as JSON: {exc}")
            blockers.append("frozen_split_corrupt")

    unique_rows = split_rows_train + split_rows_val
    details["frozen_split_rows"] = {"train": split_rows_train, "val": split_rows_val}
    details["batch_items_per_step"] = batch
    details["items_seen_over_run"] = items_seen
    details["unique_dialogues_available"] = unique_rows
    details["measured_assistant_tokens_train"] = total_asst_tokens_train
    details["measured_rows_train"] = total_rows_scanned

    if unique_rows > 0:
        item_epochs = items_seen / unique_rows
        avg_asst_per_row = (total_asst_tokens_train / max(1, total_rows_scanned)) if total_rows_scanned else 0
        asst_token_epochs = (items_seen / total_rows_scanned) if total_rows_scanned else float("inf")
        details["item_epoch_exposure_measured"] = round(item_epochs, 3)
        details["asst_token_epoch_exposure_measured"] = round(asst_token_epochs, 3)
        details["avg_asst_tokens_per_train_row"] = round(avg_asst_per_row, 2)
        advisory_cap = MAX_ITEM_EPOCH_EXPOSURE
        exposure_detail = (
            f"item epochs = {item_epochs:.2f}\u00d7; assistant-token epochs = {asst_token_epochs:.2f}\u00d7; "
            f"advisory cap = {advisory_cap:.1f}\u00d7 (not a hard commercial requirement)"
        )
        if item_epochs > advisory_cap or asst_token_epochs > advisory_cap:
            checks.append({"id": "corpus_exposure_measured", "status": "advisory", "detail": exposure_detail + " \u2014 above advisory cap; see max_steps_rationale in manifest"})
        else:
            checks.append({"id": "corpus_exposure_measured", "status": "pass", "detail": exposure_detail})

    holdout_path = None
    holdout_rel = ((loaded_manifest or {}).get("holdout") or {}).get("path_relative_to_this_manifest")
    if holdout_rel:
        cand = (manifest_path.parent / holdout_rel).resolve()
        if cand.is_file():
            holdout_path = cand
    if holdout_path is None:
        fallback = TRAINING_ROOT / HELDOUT_FRESH_REL
        if fallback.is_file():
            holdout_path = fallback
    if holdout_path is not None and holdout_path.is_file():
        try:
            hdata = json.loads(holdout_path.read_text(encoding="utf-8"))
            heldout_count = len(hdata if isinstance(hdata, list) else hdata.get("prompts") or [])
            checks.append({"id": "fresh_holdout_present", "status": "pass", "detail": f"{heldout_count} prompts at {holdout_path.name}"})
            details["fresh_holdout_path"] = str(holdout_path)
            details["fresh_holdout_count"] = heldout_count
        except Exception as exc:
            checks.append({"id": "fresh_holdout_present", "status": "fail", "detail": str(exc)})
            reasons.append(f"Fresh unseen holdout failed to parse: {exc}")
            blockers.append("fresh_holdout_corrupt")
    else:
        checks.append({"id": "fresh_holdout_present", "status": "fail", "detail": "no holdout file resolved from manifest or fallback"})
        reasons.append("Fresh unseen pass/fail probe set not staged.")
        blockers.append("fresh_holdout_missing")

    runs_root = TRAINING_ROOT / RUNS_ROOT_REL
    runs_root_detail = (
        str(runs_root.relative_to(STACK_ROOT))
        if runs_root.resolve().is_relative_to(STACK_ROOT.resolve())
        else str(runs_root)
    )
    _check_gitignored(
        runs_root,
        check_id="runs_root_gitignored",
        pass_detail=runs_root_detail,
        fail_detail="git check-ignore said the output dir is tracked",
        fail_reason="Output dir is NOT gitignored \u2014 would commit logs/checkpoints.",
        fail_blocker="runs_root_tracked",
        checks=checks,
        reasons=reasons,
        blockers=blockers,
    )
    details["runs_root"] = str(runs_root)

    _check_gpu_guard(active_gpu_job, checks, reasons, blockers)

    run_hours = float(run_scope.get("time_budget_hours", TARGET_RUN_HOURS))
    safe_margin = int(run_scope.get("safe_stop_margin_seconds", SAFE_STOP_MARGIN_SEC))
    micro_b = int(run_scope.get("micro_batch") or MICRO_BATCH)
    grad_a = int(run_scope.get("grad_accum") or GRAD_ACCUM)
    planned = {
        "job_id": "sft_chat_7h_from_36k",
        "base_checkpoint": str(base_ckpt),
        "init_from": str(base_ckpt),
        "base_checkpoint_sha256": BASE_CKPT_SHA256,
        "time_budget_hours": run_hours,
        "run_budget_hours": run_hours,
        "run_budget_seconds": int(round(run_hours * 3600)),
        "safe_stop_margin_sec": safe_margin,
        "safe_stop_margin_seconds": safe_margin,
        "max_steps_cap": max_steps,
        "max_steps_hard_cap": max_steps,
        "micro_batch": micro_b,
        "grad_accum": grad_a,
        "effective_batch_items_per_step": batch,
        "frozen_split": str(frozen),
        "frozen_split_sha256_expected": measured_split_sha,
        "frozen_split_digest_expected": measured_split_sha,
        "manifest_path": str(manifest_path),
        "shards_manifest": str(manifest_path),
        "manifest_sha256": manifest_bytes_sha,
        "runs_root": str(runs_root),
        "log_destination": f"{LOGS_DIR}/<run_id>.log",
        "checkpoint_destination": f"{runs_root}/<new-run>/checkpoints/{{best,latest}}.pt",
        "stop_policy": (
            "Wall-clock watchdog sends SIGINT at T-5min so train_sft.py finishes the in-flight "
            "step and flushes a checkpoint; SIGTERM at T; SIGKILL at T+30s."
        ),
    }

    ready = len(blockers) == 0
    return {
        "ready": ready,
        "status": "ready" if ready else "blocked",
        "checks": checks,
        "reasons": reasons,
        "blockers": blockers,
        "details": details,
        "planned": planned,
        "manifest": loaded_manifest,
    }


def run_preflight_pipeline_2day(active_gpu_job: dict[str, Any] | None) -> dict[str, Any]:
    """Server-authoritative preflight for the 2-Day Full Pipeline Run button."""
    checks: list[dict[str, Any]] = []
    reasons: list[str] = []
    blockers: list[str] = []
    details: dict[str, Any] = {}

    base_ckpt = TRAINING_ROOT / BASE_CKPT_REL
    _check_base_checkpoint(
        base_ckpt=base_ckpt,
        expected_sha=BASE_CKPT_SHA256,
        checks=checks,
        reasons=reasons,
        blockers=blockers,
        details=details,
        detailed_mismatch=False,
    )

    script = TRAINING_ROOT / SCRIPT_2DAY_REL
    details["pipeline_script"] = str(script)
    isolation_markers = ("--outputs-root", "--base-ckpt-dir", "OUTPUTS_ROOT", "ISOLATED_CKPT_DIR")
    isolation_present = False
    if script.is_file():
        try:
            src = script.read_text(encoding="utf-8")
            isolation_present = any(m in src for m in isolation_markers)
        except Exception as exc:
            reasons.append(f"Could not read pipeline script: {exc}")
            blockers.append("pipeline_script_unreadable")
            src = ""
    else:
        src = ""
        reasons.append(f"Pipeline script missing: {script}")
        blockers.append("pipeline_script_missing")

    if script.is_file() and not isolation_present:
        checks.append({
            "id": "base_ckpt_protection",
            "status": "fail",
            "detail": (
                "run_2day_pipeline.sh has no isolation flag (--outputs-root / --base-ckpt-dir "
                "/ OUTPUTS_ROOT env). Stages 1-2 invoke run_15k.sh which writes into "
                f"{PRETRAIN_CKPT_DIR_REL}/best.pt, overwriting the pinned 36k base."
            ),
        })
        reasons.append(
            "The 2-Day Pipeline would overwrite the pinned 36k base checkpoint "
            f"({PRETRAIN_CKPT_DIR_REL}/best.pt, SHA {BASE_CKPT_SHA256[:16]}…) "
            "because Stages 1-2 (run_15k.sh resume + extension) write back to that same path. "
            "Add an --outputs-root flag to run_2day_pipeline.sh (and the matching "
            "--checkpoint-dir argument to run_15k.sh) so Stage-1/2 writes land in a fresh "
            "isolated directory, and include a test that run_2day_pipeline.sh refuses to launch "
            "without it when the base checkpoint SHA matches aa7df6d5…"
        )
        blockers.append("base_ckpt_protection_missing")
    elif script.is_file():
        checks.append({"id": "base_ckpt_protection", "status": "pass", "detail": "isolation flag present in run_2day_pipeline.sh"})

    if script.is_file() and "run_export.sh" in src and "--skip-export" not in src:
        checks.append({
            "id": "export_stage_requires_separate_approval",
            "status": "fail",
            "detail": (
                "Stage 4 runs deploy/run_export.sh → Symon SafeTensors + Q8_0/Q4_K_M GGUFs. "
                "This is model promotion and must be approved separately, not hidden behind Run."
            ),
        })
        reasons.append(
            "The 2-Day Pipeline bundles an unapproved model-export step (Stage 4: "
            "deploy/run_export.sh writes HF + GGUF artifacts to "
            f"{PIPELINE_2DAY_EXPORT_OUT_REL}/). Any download or serving-model "
            "promotion must be disclosed and separately approved, not hidden behind Run. "
            "Repair: add a --skip-export flag that defaults to skipping, and split Stage 4 "
            "into its own catalog entry with its own approval."
        )
        blockers.append("export_stage_requires_separate_approval")
    elif script.is_file():
        checks.append({"id": "export_stage_requires_separate_approval", "status": "pass", "detail": "export step split or disclosed"})

    _check_gpu_guard(active_gpu_job, checks, reasons, blockers)

    runs_root_stage3 = TRAINING_ROOT / "symon-322m-instruct/sft/checkpoints"
    _check_gitignored(
        runs_root_stage3,
        check_id="sft_ckpt_dir_gitignored",
        pass_detail="symon-322m-instruct/sft/checkpoints/ gitignored",
        fail_detail="symon-322m-instruct/sft/checkpoints/ NOT gitignored",
        fail_reason="SFT checkpoint dir would commit weights into Git.",
        fail_blocker="sft_ckpt_dir_tracked",
        checks=checks,
        reasons=reasons,
        blockers=blockers,
    )

    stages = [
        {"id": 1, "name": "FineWeb-Edu 322M WSD cooldown 17k→18k", "duration": "~1.1 hr",
         "runs": "run_15k.sh", "writes_to": str(TRAINING_ROOT / PRETRAIN_CKPT_DIR_REL),
         "exports": False, "warning": "WOULD OVERWRITE pinned 36k base"},
        {"id": 2, "name": "Extended FineWeb-Edu 322M pretraining 18k→36k", "duration": "~22 hr",
         "runs": "run_15k.sh --max-steps 36000 --decay-steps 3600",
         "writes_to": str(TRAINING_ROOT / PRETRAIN_CKPT_DIR_REL),
         "exports": False, "warning": "WOULD OVERWRITE pinned 36k base"},
        {"id": 3, "name": "Chat SFT (4,000 steps on smoltalk+ultrachat+alpaca)", "duration": "~4.5 hr",
         "runs": "run_sft_full.sh --init-from symon-322m-instruct/pretrain/checkpoints/best.pt",
         "writes_to": str(TRAINING_ROOT / "symon-322m-instruct/sft/checkpoints"),
         "exports": False, "warning": None},
        {"id": 4, "name": "Auto-export best.pt → Symon SafeTensors + Q8_0/Q4_K_M GGUFs", "duration": "~1 min",
         "runs": "deploy/run_export.sh",
         "writes_to": str(TRAINING_ROOT / PIPELINE_2DAY_EXPORT_OUT_REL),
         "exports": True, "warning": "MODEL PROMOTION — requires separate approval"},
    ]
    planned = {
        "job_id": "pipeline_2day_pro",
        "init_from": str(TRAINING_ROOT / PRETRAIN_CKPT_DIR_REL / "latest.pt"),
        "base_checkpoint_sha256_expected": BASE_CKPT_SHA256,
        "pipeline_script": str(script),
        "stages": stages,
        "exports_a_serving_candidate": True,
        "download_or_promotion_disclosure": (
            "Stage 4 produces Symon SafeTensors AND GGUF quantized files "
            "(Q8_0, Q4_K_M) suitable for live llama-server swap. That is model promotion "
            "and requires separate approval — not a Run click."
        ),
        "log_destination": f"{LOGS_DIR}/<run_id>.log",
    }

    ready = len(blockers) == 0
    return {
        "ready": ready,
        "status": "ready" if ready else "blocked",
        "checks": checks,
        "reasons": reasons,
        "blockers": blockers,
        "details": details,
        "planned": planned,
    }
