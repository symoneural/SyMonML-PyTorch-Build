#!/usr/bin/env bash
# ==============================================================================
# scripts/lib/model_ops.sh — Shared Per-Model Build, Training & Commissioning Ops
# Parameterized by MODEL_ID (`symon-*`) reading training/<model_id>/recipe.json.
# Invoked via scripts/symon_model_ops.sh <model_id> <step>.
# ==============================================================================
set -euo pipefail

symon_stack_root() {
    cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd
}

symon_python() {
    local root="$1"
    if [[ -n "${SYMON_PYTHON:-}" && -x "${SYMON_PYTHON}" ]]; then
        printf '%s\n' "${SYMON_PYTHON}"
        return 0
    fi
    for cand in \
        "${root}/.venv/bin/python" \
        "$(cd "${root}/../.." 2>/dev/null && pwd)/.venv/bin/python" \
        "/home/google/SymonStack/.venv/bin/python"; do
        if [[ -x "${cand}" ]]; then
            printf '%s\n' "${cand}"
            return 0
        fi
    done
    command -v python3
}

symon_read_recipe_json() {
    local root="$1"
    local model_id="$2"
    local field="$3"
    local py
    py="$(symon_python "${root}")"
    "${py}" - "${root}/training/${model_id}/recipe.json" "${field}" <<'PY'
import json, sys
p, key = sys.argv[1], sys.argv[2]
with open(p, encoding="utf-8") as fh:
    data = json.load(fh)
val = data.get(key)
if val is None:
    print("")
elif isinstance(val, (dict, list)):
    print(json.dumps(val))
else:
    print(val)
PY
}

symon_model_preflight() {
    local model_id="$1"
    local root engine status name ref fit
    root="$(symon_stack_root)"
    local recipe="${root}/training/${model_id}/recipe.json"
    if [[ ! -f "${recipe}" ]]; then
        echo "[FAIL] Missing recipe: ${recipe}" >&2
        return 1
    fi
    name="$(symon_read_recipe_json "${root}" "${model_id}" "name")"
    engine="$(symon_read_recipe_json "${root}" "${model_id}" "engine")"
    status="$(symon_read_recipe_json "${root}" "${model_id}" "status")"
    ref="$(symon_read_recipe_json "${root}" "${model_id}" "closest_reference")"
    fit="$(symon_read_recipe_json "${root}" "${model_id}" "trainability_5070ti")"

    echo "=========================================================================="
    echo " SYMON PREFLIGHT — ${name} (${model_id})"
    echo "=========================================================================="
    echo "  Status      : ${status}"
    echo "  Engine      : training/engines/${engine}"
    echo "  Reference   : ${ref}"
    echo "  5070 Ti Fit : ${fit}"
    echo "  Model Dir   : training/${model_id}"
    echo "  Docs Guide  : docs/${model_id}.md"
    echo "--------------------------------------------------------------------------"

    if [[ ! -d "${root}/training/engines/${engine}" ]]; then
        echo "[FAIL] Engine directory missing: training/engines/${engine}" >&2
        return 1
    fi
    echo "[OK] Engine present: training/engines/${engine}"

    local py
    py="$(symon_python "${root}")"
    "${py}" - <<'PY'
import shutil, torch
print(f"[OK] Python {torch.__version__} | CUDA available={torch.cuda.is_available()}")
if torch.cuda.is_available():
    props = torch.cuda.get_device_properties(0)
    print(f"[OK] GPU: {props.name} ({props.total_memory / (1024**3):.2f} GiB VRAM)")
du = shutil.disk_usage(".")
print(f"[OK] Disk free: {du.free / (1024**3):.1f} GiB")
PY

    if command -v gpu-compute >/dev/null 2>&1; then
        gpu-compute status || true
    fi

    if [[ "${model_id}" == "symon-322m-instruct" ]]; then
        local base_ckpt="${root}/training/symon-322m-instruct/pretrain/checkpoints/best.pt"
        local manifest="${root}/training/symon-322m-instruct/sft/data/commercial-7h/frozen/MANIFEST.json"
        [[ -f "${base_ckpt}" ]] && echo "[OK] Base 36k checkpoint: ${base_ckpt}" || echo "[WARN] Missing base 36k checkpoint"
        [[ -f "${manifest}" ]] && echo "[OK] SFT MANIFEST.json: ${manifest}" || echo "[WARN] Missing SFT MANIFEST.json"
    elif [[ -n "$(symon_read_recipe_json "${root}" "${model_id}" "shared_core")" ]]; then
        local shared_core
        shared_core="$(symon_read_recipe_json "${root}" "${model_id}" "shared_core")"
        echo "  Shared Core : ${shared_core}"
        echo "  Priority    : #$(symon_read_recipe_json "${root}" "${model_id}" "priority") ($(symon_read_recipe_json "${root}" "${model_id}" "build_wave"))"
    fi
    echo "[PASS] Preflight complete for ${model_id}."
}

symon_model_prepare_data() {
    local model_id="$1"
    local root sources
    root="$(symon_stack_root)"
    sources="$(symon_read_recipe_json "${root}" "${model_id}" "training_sources")"
    echo "=== Prepare Data Workspace: ${model_id} ==="
    mkdir -p \
        "${root}/training/${model_id}/data" \
        "${root}/training/${model_id}/checkpoints" \
        "${root}/training/${model_id}/runs" \
        "${root}/training/${model_id}/exports"
    echo "  Created workspace folders under training/${model_id}/{data,checkpoints,runs,exports}"
    echo "  Target sources: ${sources}"

    if [[ "${model_id}" == "symon-322m-instruct" ]]; then
        if [[ -f "${root}/training/symon-322m-instruct/pretrain/data/meta.json" ]]; then
            echo "  [OK] Pretrain FineWeb-Edu shards already present."
        fi
        if [[ -f "${root}/training/symon-322m-instruct/sft/data/commercial-7h/frozen/sft_chat.sha256" ]]; then
            echo "  [OK] Frozen commercial-7h Apache-2.0 split staged."
        fi
    else
        local manifest="${root}/training/${model_id}/data/dataset_manifest.json"
        local py
        py="$(symon_python "${root}")"
        if [[ ! -f "${manifest}" ]]; then
            "${py}" - "${root}/training/${model_id}/recipe.json" "${manifest}" <<'PY'
import json, sys
from pathlib import Path
recipe = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
sources = str(recipe.get("training_sources") or "")
if "mvtec" in sources.lower() and "no mvtec" not in sources.lower() and "excluded" not in str(recipe.get("closest_reference") or "").lower():
    raise SystemExit("Commercial block: MVTec dataset sources are prohibited.")
doc = {
    "model_id": recipe["id"],
    "lineup": recipe.get("lineup", "llm"),
    "engine": recipe["engine"],
    "io_signature": recipe.get("io_signature"),
    "build_wave": recipe.get("build_wave"),
    "priority": recipe.get("priority"),
    "closest_reference": recipe.get("closest_reference"),
    "hf_url": recipe.get("hf_url"),
    "training_sources": recipe.get("training_sources"),
    "context_stage": recipe.get("context_stage"),
    "post_train_rl": recipe.get("post_train_rl"),
    "held_out_test": recipe.get("held_out_test"),
    "shared_core": recipe.get("shared_core"),
    "commercial_guard": recipe.get("commercial_guard"),
    "reference_weights_included": recipe.get("reference_weights_included", False),
    "status": "staged_manifest",
}
Path(sys.argv[2]).write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
PY
        fi
        echo "  [OK] Dataset manifest ready: training/${model_id}/data/dataset_manifest.json"
    fi
}

symon_model_train() {
    local model_id="$1"
    shift || true
    local mode="${1:-check}"
    local root py
    root="$(symon_stack_root)"
    py="$(symon_python "${root}")"

    echo "=== Launch Training (${model_id} · mode=${mode}) ==="
    echo "Monitor live progress in WebUI -> /portal/models/${model_id}/"

    if [[ "${model_id}" == "symon-322m-instruct" ]]; then
        case "${mode}" in
            check)
                "${py}" -u "${root}/training/engines/transformer_torch/test_sanity.py"
                ;;
            pretrain-10k)
                exec bash "${root}/training/symon-322m-instruct/pretrain/run_10k.sh"
                ;;
            pretrain-15k)
                exec bash "${root}/training/symon-322m-instruct/pretrain/run_15k.sh"
                ;;
            sft-smoke)
                exec bash "${root}/training/symon-322m-instruct/sft/run_smoke.sh"
                ;;
            sft-7h)
                local split="${root}/training/symon-322m-instruct/sft/data/commercial-7h/frozen/sft_chat.json"
                local sha_file="${root}/training/symon-322m-instruct/sft/data/commercial-7h/frozen/sft_chat.sha256"
                local ckpt="${root}/training/symon-322m-instruct/pretrain/checkpoints/best.pt"
                local ts out_dir sha
                ts="$(date +%Y%m%d-%H%M%S)"
                out_dir="${root}/training/symon-322m-instruct/sft/runs/commercial-7h/sft-chat-7h-${ts}"
                sha="$(awk '{print $1}' "${sha_file}")"
                exec "${py}" -u "${root}/training/symon-322m-instruct/sft/repro_sft.py" \
                    run "${split}" "${sha}" "${ckpt}" "${out_dir}" --max-steps 2280
                ;;
            *)
                echo "Usage: $0 [check|pretrain-10k|pretrain-15k|sft-smoke|sft-7h]" >&2
                return 2
                ;;
        esac
        return 0
    fi

    local runner_mode="${mode}"
    [[ "${runner_mode}" == "run" ]] && runner_mode="train"
    if [[ "${runner_mode}" != "check" && "${runner_mode}" != "prepare" && "${runner_mode}" != "smoke" && "${runner_mode}" != "train" && "${runner_mode}" != "eval" && "${runner_mode}" != "export" ]]; then
        echo "Usage: $0 [check|prepare|smoke|run|eval|export]" >&2
        return 2
    fi
    if [[ $# -gt 0 ]]; then
        shift
    fi

    local model_dir="${root}/training/${model_id}"
    local run_log="${model_dir}/runs/train.log"
    mkdir -p "${model_dir}/runs" "${model_dir}/checkpoints" "${model_dir}/exports"

    _run_logged() {
        if [[ "${SYMON_NO_TEE:-0}" == "1" ]]; then
            "$@"
        else
            "$@" 2>&1 | tee -a "${run_log}"
        fi
    }

    local dev_flag="${SYMON_TRAINING_DEVICE:-auto}"
    local core_args=()
    if [[ -n "${SYMON_INIT_CORE:-}" ]]; then
        core_args=(--init-from-core "${SYMON_INIT_CORE}")
    fi

    case "${model_id}" in
        symon-2b-bit)
            _run_logged "${py}" -u "${root}/training/engines/bitnet_158/bitnet_model.py" \
                --mode "${runner_mode}" --model-dir "${model_dir}" --steps "${SYMON_STEPS:-12}" "$@"
            ;;
        symon-8b-flow)
            _run_logged "${py}" -u "${root}/training/engines/hybrid_mamba/hybrid_mamba_model.py" \
                --mode "${runner_mode}" --model-dir "${model_dir}" --steps "${SYMON_STEPS:-12}" "$@"
            ;;
        symon-12b-vision)
            _run_logged "${py}" -u "${root}/training/engines/multimodal_omni/omni_model.py" \
                --mode "${runner_mode}" --no-audio --model-dir "${model_dir}" --steps "${SYMON_STEPS:-12}" "$@"
            ;;
        symon-7b-omni)
            _run_logged "${py}" -u "${root}/training/engines/multimodal_omni/omni_model.py" \
                --mode "${runner_mode}" --model-dir "${model_dir}" --steps "${SYMON_STEPS:-12}" "$@"
            ;;
        symon-0.5b-nano)
            _run_logged "${py}" -u "${root}/training/engines/transformer_torch/train_model_track.py" \
                --track distill --mode "${runner_mode}" --model-dir "${model_dir}" --steps "${SYMON_STEPS:-12}" "$@"
            ;;
        symon-14b-core|symon-14b-coder)
            _run_logged "${py}" -u "${root}/training/engines/transformer_torch/train_model_track.py" \
                --track lora --mode "${runner_mode}" --model-dir "${model_dir}" --steps "${SYMON_STEPS:-12}" "$@"
            ;;
        symon-14b-think)
            _run_logged "${py}" -u "${root}/training/engines/transformer_torch/train_model_track.py" \
                --track grpo --mode "${runner_mode}" --model-dir "${model_dir}" --steps "${SYMON_STEPS:-12}" "$@"
            ;;
        symon-21b-a3.6b-pro)
            _run_logged "${py}" -u "${root}/training/engines/transformer_torch/train_model_track.py" \
                --track sparse_moe --mode "${runner_mode}" --model-dir "${model_dir}" --steps "${SYMON_STEPS:-12}" "$@"
            ;;
        symon-restore|symon-upscale|symon-sticker|symon-read|symon-inspect|symon-compare)
            local task_name="${model_id#symon-}"
            local steps_default=24
            [[ "${runner_mode}" == "train" ]] && steps_default=200
            _run_logged "${py}" -u "${root}/training/engines/vision_cnn/vision_cnn_model.py" \
                --task "${task_name}" --mode "${runner_mode}" --model-dir "${model_dir}" \
                --steps "${SYMON_STEPS:-${steps_default}}" --width "${SYMON_WIDTH:-32}" \
                --batch-size "${SYMON_BATCH_SIZE:-4}" --device "${dev_flag}" "${core_args[@]}" "$@"
            ;;
        symon-generate|symon-restyle|symon-repair)
            local task_name="${model_id#symon-}"
            local steps_default=20
            [[ "${runner_mode}" == "train" ]] && steps_default=200
            _run_logged "${py}" -u "${root}/training/engines/latent_diffusion/diffusion_model.py" \
                --task "${task_name}" --mode "${runner_mode}" --model-dir "${model_dir}" \
                --steps "${SYMON_STEPS:-${steps_default}}" --batch-size "${SYMON_BATCH_SIZE:-4}" \
                --device "${dev_flag}" "${core_args[@]}" "$@"
            ;;
        symon-describe)
            local steps_default=20
            [[ "${runner_mode}" == "train" ]] && steps_default=200
            _run_logged "${py}" -u "${root}/training/engines/multimodal_omni/vlm_describe.py" \
                --mode "${runner_mode}" --model-dir "${model_dir}" \
                --steps "${SYMON_STEPS:-${steps_default}}" --device "${dev_flag}" "$@"
            ;;
        *)
            echo "[FAIL] Unknown model_id: ${model_id}" >&2
            return 1
            ;;
    esac
}

symon_model_export_verify() {
    local model_id="$1"
    local root py
    root="$(symon_stack_root)"
    py="$(symon_python "${root}")"

    echo "=== Export & Verification: ${model_id} ==="
    if [[ "${model_id}" == "symon-322m-instruct" ]]; then
        "${py}" -u "${root}/scripts/verify_fresh_holdout_no_overlap.py"
        if [[ -f "${root}/training/symon-322m-instruct/pretrain/checkpoints/best.pt" ]]; then
            echo "[OK] Verified 36k checkpoint ready for HF/GGUF export via training/engines/transformer_torch/export_hf_and_gguf.py"
        fi
    else
        local fit
        fit="$(symon_read_recipe_json "${root}" "${model_id}" "serve_fit_5070ti")"
        echo "  Target serving envelope : ${fit}"
        echo "  Expected export dir     : training/${model_id}/exports/"
        if [[ -f "${root}/training/${model_id}/checkpoints/latest.pt" ]] && [[ "${model_id}" =~ ^symon-(restore|upscale|sticker|read|inspect|compare|generate|restyle|repair|describe)$ ]]; then
            symon_model_train "${model_id}" eval
            symon_model_train "${model_id}" export
        fi
        if compgen -G "${root}/training/${model_id}/checkpoints/*" >/dev/null 2>&1 || compgen -G "${root}/training/${model_id}/exports/*" >/dev/null 2>&1; then
            echo "  [OK] Local checkpoint or export artifacts detected."
            if [[ -f "${root}/training/${model_id}/exports/export_manifest.json" ]]; then
                echo "  [OK] Export manifest:"
                cat "${root}/training/${model_id}/exports/export_manifest.json"
            fi
        else
            echo "  [PENDING] No exported artifacts yet in training/${model_id}/exports/."
        fi
    fi
}

symon_model_commission() {
    local model_id="$1"
    local root ckpt_count
    root="$(symon_stack_root)"
    echo "=== Commissioning Checklist: ${model_id} ==="
    symon_model_preflight "${model_id}"
    symon_model_export_verify "${model_id}"
    ckpt_count="$(find "${root}/training/${model_id}" -maxdepth 4 -type f \( -name '*.pt' -o -name '*.safetensors' -o -name '*.gguf' \) 2>/dev/null | wc -l | tr -d '[:space:]')"
    echo "--------------------------------------------------------------------------"
    echo "  Model ID         : ${model_id}"
    echo "  Artifacts found  : ${ckpt_count} (.pt / .safetensors / .gguf)"
    echo "  Monitor URL      : /portal/models/${model_id}/"
    echo "  Admin Activation : /administration/models/ -> Enable '${model_id}'"
    echo "=========================================================================="
}
