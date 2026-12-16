#!/usr/bin/env bash
# scripts/build_dynamo.sh — Reproducible, isolated source build of NVIDIA Dynamo (Apache-2.0)
#
# Guarantees:
#   - Verifies /home/google/nvidia-refs/_pins/dynamo.pin.json before & after build
#   - Keeps /home/google/nvidia-refs/dynamo 100% read-only & pristine (zero in-tree artifacts)
#   - Enforces SymonCloud disk threshold guard (>= 15 GiB free)
#   - Outputs native wheels + SHA256SUMS.txt into /home/google/SymonBuilds/dynamo-build/wheels/
#   - Installs into isolated /home/google/SymonBuilds/dynamo-build/.venv (never touches SymonStack/.venv)
set -euo pipefail

DYNAMO_SRC="${DYNAMO_SRC:-/home/google/nvidia-refs/dynamo}"
DYNAMO_PIN="${DYNAMO_PIN:-/home/google/nvidia-refs/_pins/dynamo.pin.json}"
BUILD_ROOT="${DYNAMO_BUILD_ROOT:-/home/google/SymonBuilds/dynamo-build}"
PIN_SCRIPT="/home/google/.agents/skills/source-pin/scripts/pin.py"
DISK_GUARD="/home/google/SymonStack/scripts/symoncloud_storage.sh"
FEATURES="${DYNAMO_RUST_FEATURES:-kv-indexer,slot-tracker,select-service,mm-routing,nvtx}"
PROTOC_VERSION="29.3"
PROTOC_SHA256="3e866620c5be27664f3d2fa2d656b5f3e09b5152b42f1bedbf427b333e90021a"

echo "[1/7] Checking disk guard and pinned NVIDIA Dynamo source..."
bash "$DISK_GUARD" guard --needed-gb 15
python3 "$PIN_SCRIPT" check "$DYNAMO_PIN"

mkdir -p "$BUILD_ROOT"/{tools/protoc,tools/lib,target,wheels,stage,tmp}

echo "[2/7] Ensuring isolated protoc ${PROTOC_VERSION} and libclang symlink..."
if [ ! -x "$BUILD_ROOT/tools/protoc/bin/protoc" ]; then
    curl -fsSL "https://github.com/protocolbuffers/protobuf/releases/download/v${PROTOC_VERSION}/protoc-${PROTOC_VERSION}-linux-x86_64.zip" \
        -o "$BUILD_ROOT/tmp/protoc-${PROTOC_VERSION}-linux-x86_64.zip"
    echo "${PROTOC_SHA256}  $BUILD_ROOT/tmp/protoc-${PROTOC_VERSION}-linux-x86_64.zip" | sha256sum -c -
    python3 -m zipfile -e "$BUILD_ROOT/tmp/protoc-${PROTOC_VERSION}-linux-x86_64.zip" "$BUILD_ROOT/tools/protoc"
    chmod +x "$BUILD_ROOT/tools/protoc/bin/protoc"
fi
LIBCLANG_SYS="$(find /usr/lib -name 'libclang-19.so.1' -o -name 'libclang.so*' 2>/dev/null | head -n1)"
if [ -z "$LIBCLANG_SYS" ]; then
    echo "ERROR: libclang shared library not found under /usr/lib" >&2
    exit 1
fi
ln -sf "$LIBCLANG_SYS" "$BUILD_ROOT/tools/lib/libclang.so"

echo "[3/7] Ensuring isolated Python 3.13 virtualenv at $BUILD_ROOT/.venv..."
if [ ! -x "$BUILD_ROOT/.venv/bin/python" ]; then
    uv venv "$BUILD_ROOT/.venv" --python 3.13
fi
uv pip install --python "$BUILD_ROOT/.venv/bin/python" \
    pip setuptools wheel 'maturin[patchelf]' hatchling uvloop pytest pytest-asyncio \
    "cuda-bindings>=13.0" nvidia-ml-py \
    "pydantic>=2.10.6,<=2.13.5" "aiohttp>=3.14.3,<4.0" "certifi>=2026.10.23" \
    "prometheus_client>=0.23.1,<1.0" "msgspec>=0.19.0" "redis>=6.2.0,<9.0.0" \
    "zstandard>=0.23.0,<1.0" "pyzmq>=26.0.0" "typing_extensions>=4.10.0" "tqdm>=4.0.0" \
    "kubernetes>=32.0.1,<33.0.0" "transformers>=4.56.0" "nvtx>=0.2.14,<0.3"

echo "[4/7] Building gpu-memory-service wheel from clean stage..."
rm -rf "$BUILD_ROOT/stage/gpu_memory_service"
cp -a "$DYNAMO_SRC/lib/gpu_memory_service" "$BUILD_ROOT/stage/gpu_memory_service"
"$BUILD_ROOT/.venv/bin/python" -m pip wheel --no-build-isolation --no-deps \
    -w "$BUILD_ROOT/wheels" "$BUILD_ROOT/stage/gpu_memory_service"

echo "[5/7] Building ai-dynamo-runtime Rust wheel (features: $FEATURES)..."
export RUSTUP_TOOLCHAIN="${RUSTUP_TOOLCHAIN:-stable}"
export CARGO_TARGET_DIR="$BUILD_ROOT/target"
export PROTOC="$BUILD_ROOT/tools/protoc/bin/protoc"
export PROTOC_INCLUDE="$BUILD_ROOT/tools/protoc/include"
export LIBCLANG_PATH="$BUILD_ROOT/tools/lib"
export PCRE2_SYS_STATIC=1
export SWAGGER_UI_DOWNLOAD_URL="https://github.com/swagger-api/swagger-ui/archive/refs/tags/v5.33.1.zip"
export CXXFLAGS_x86_64_unknown_linux_gnu="-DHAVE_POSIX_MEMALIGN=1 -DZMQ_CACHELINE_SIZE=64"
export CUDA_HOME="${CUDA_HOME:-/usr/local/cuda}"
export CPATH="${CUDA_HOME}/include:${CPATH:-}"
export PATH="$BUILD_ROOT/tools/protoc/bin:$BUILD_ROOT/.venv/bin:$HOME/.cargo/bin:$PATH"

(
    cd "$DYNAMO_SRC/lib/bindings/python"
    "$BUILD_ROOT/.venv/bin/maturin" build \
        --release \
        --locked \
        --compatibility linux \
        --out "$BUILD_ROOT/wheels" \
        --features "$FEATURES"
)

echo "[6/7] Building ai-dynamo Python wheel from clean stage..."
rm -rf "$BUILD_ROOT/stage/ai_dynamo"
mkdir -p "$BUILD_ROOT/stage/ai_dynamo"
cp -a "$DYNAMO_SRC"/{pyproject.toml,hatch_build.py,LICENSE,README.md,components} "$BUILD_ROOT/stage/ai_dynamo/"
"$BUILD_ROOT/.venv/bin/python" -m pip wheel --no-build-isolation --no-deps \
    -w "$BUILD_ROOT/wheels" "$BUILD_ROOT/stage/ai_dynamo"

echo "[7/7] Installing wheels into isolated venv, hashing artifacts, and verifying upstream pin..."
uv pip install --python "$BUILD_ROOT/.venv/bin/python" --no-deps --reinstall \
    "$BUILD_ROOT/wheels"/gpu_memory_service-*.whl \
    "$BUILD_ROOT/wheels"/ai_dynamo_runtime-*.whl \
    "$BUILD_ROOT/wheels"/ai_dynamo-*.whl

(cd "$BUILD_ROOT/wheels" && sha256sum *.whl > SHA256SUMS.txt)
cat "$BUILD_ROOT/wheels/SHA256SUMS.txt"
python3 "$PIN_SCRIPT" check "$DYNAMO_PIN"
echo "BUILD COMPLETE: $BUILD_ROOT/wheels/"
