#!/usr/bin/env bash
# Standalone scope-aware self-healing env guard.
# Uses this folder's own .venv if run standalone, OR the parent repo's .venv if present!
_repair_venv_shebangs() {
    local venv_dir="$1"
    for binfile in "$venv_dir/bin"/*; do
        [[ -f "$binfile" && ! -L "$binfile" ]] || continue
        local first_line
        first_line="$(head -n 1 "$binfile" 2>/dev/null || true)"
        if [[ "$first_line" == "#!/"*"/bin/python"* && "$first_line" != "#!$venv_dir/bin/python"* ]]; then
            sed -i "1s|^#!.*|#!$venv_dir/bin/python|" "$binfile" 2>/dev/null || true
        fi
    done
}

_ensure_py_pkg() {
    local py="$1" import_name="$2" pip_spec="$3"
    if ! "$py" -c "import ${import_name}" >/dev/null 2>&1; then
        echo "[env] Installing missing package: ${pip_spec} ..."
        "$py" -m pip install "${pip_spec}"
    fi
}

run_with_sleep_inhibit() {
    if command -v systemd-inhibit >/dev/null 2>&1; then
        systemd-inhibit --what=sleep "$@"
    else
        "$@"
    fi
}

ensure_env() {
    local scope="${1:-core}"
    local min_free_mib="${2:-0}"
    local here
    here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

    export PYTORCH_CUDA_ALLOC_CONF="${PYTORCH_CUDA_ALLOC_CONF:-expandable_segments:True}"
    export TRITON_DEFAULT_FP_FUSION="${TRITON_DEFAULT_FP_FUSION:-1}"

    local venv_dir="$here/.venv"
    if [[ -n "${SYMON_PYTHON:-}" && -x "${SYMON_PYTHON}" && -f "$(dirname "${SYMON_PYTHON}")/activate" ]]; then
        venv_dir="$(cd "$(dirname "${SYMON_PYTHON}")/.." && pwd)"
    elif [[ ! -x "$venv_dir/bin/python" && -x "$here/../.venv/bin/python" ]]; then
        venv_dir="$(cd "$here/.." && pwd)/.venv"
    elif [[ ! -x "$venv_dir/bin/python" && -x "$here/../../.venv/bin/python" ]]; then
        venv_dir="$(cd "$here/../.." && pwd)/.venv"
    elif [[ ! -x "$venv_dir/bin/python" && -x "$here/../../../.venv/bin/python" ]]; then
        venv_dir="$(cd "$here/../../.." && pwd)/.venv"
    elif [[ ! -x "$venv_dir/bin/python" && -x "$here/../../../training/.venv/bin/python" ]]; then
        venv_dir="$(cd "$here/../../.." && pwd)/training/.venv"
    elif [[ ! -x "$venv_dir/bin/python" ]]; then
        local common_git common_root
        common_git="$(git -C "$here" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)"
        if [[ -n "$common_git" ]]; then
            common_root="$(cd "$common_git/.." && pwd)"
            if [[ -x "$common_root/.venv/bin/python" ]]; then
                venv_dir="$common_root/.venv"
            fi
        fi
    fi

    if [[ ! -x "$venv_dir/bin/python" ]]; then
        echo "[env] No .venv found — creating $here/.venv and installing requirements.txt..."
        python3 -m venv "$here/.venv"
        venv_dir="$here/.venv"
        "$venv_dir/bin/python" -m pip install --upgrade pip setuptools wheel
        "$venv_dir/bin/python" -m pip install -r "$here/requirements.txt"
    else
        _repair_venv_shebangs "$venv_dir"
    fi

    export PYTHON_BIN="$venv_dir/bin/python"
    # shellcheck disable=SC1091
    source "$venv_dir/bin/activate"

    case "$scope" in
        core|docs) ;;
        bin)
            _ensure_py_pkg "$PYTHON_BIN" "tiktoken" "tiktoken>=0.7.0"
            _ensure_py_pkg "$PYTHON_BIN" "tensorboard" "tensorboard>=2.17.0"
            _ensure_py_pkg "$PYTHON_BIN" "tqdm" "tqdm>=4.66.0"
            ;;
        prepare)
            _ensure_py_pkg "$PYTHON_BIN" "tiktoken" "tiktoken>=0.7.0"
            _ensure_py_pkg "$PYTHON_BIN" "datasets" "datasets>=2.20.0"
            _ensure_py_pkg "$PYTHON_BIN" "tqdm" "tqdm>=4.66.0"
            ;;
        interaction|code)
            _ensure_py_pkg "$PYTHON_BIN" "tiktoken" "tiktoken>=0.7.0"
            ;;
        pdf)
            _ensure_py_pkg "$PYTHON_BIN" "reportlab" "reportlab>=4.0.0"
            ;;
        vision)
            _ensure_py_pkg "$PYTHON_BIN" "PIL" "Pillow>=10.0.0"
            _ensure_py_pkg "$PYTHON_BIN" "safetensors" "safetensors>=0.4.0"
            ;;
    esac

    if [[ "$min_free_mib" -gt 0 ]] && command -v nvidia-smi >/dev/null 2>&1; then
        local free_mib
        free_mib="$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits | head -n 1 | tr -d ' ')"
        if [[ -n "$free_mib" && "$free_mib" -lt "$min_free_mib" ]]; then
            echo "[env] WARNING: Only ${free_mib} MiB free GPU VRAM (preset needs ~${min_free_mib} MiB)."
        fi
    fi
}
