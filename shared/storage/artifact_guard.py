"""Fail-closed output-path isolation guard for training and model export scripts.

Prevents training/merge/quantization scripts from ever overwriting live production
model caches, serving GGUF aliases (including symlinks pointing into production
model directories), MinIO backing directories, or pre-existing output artifacts.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Iterable

DEFAULT_PROTECTED_ROOTS: tuple[Path, ...] = (
    Path("/home/google/.cache/symon-preview-models"),
    Path("/MinIO"),
    Path("/home/google/SymonStack/engine/api/data"),
    Path("/home/google/SymonStack/engine/storage/minio-data"),
)

DEFAULT_PROTECTED_FILENAMES: frozenset[str] = frozenset(
    {
        "Symon-27B-IQ4_XS.gguf",
        "mmproj-BF16.gguf",
    }
)


class ArtifactOutputGuardError(RuntimeError):
    """Raised when a model output target violates production-isolation or overwrite rules."""


def _is_within(path: Path, ancestor: Path) -> bool:
    try:
        path.relative_to(ancestor)
        return True
    except ValueError:
        return False


def _resolve_with_existing_ancestor(path: Path) -> Path:
    """Resolve symlinks on `path` and every existing ancestor (even if leaf does not yet exist)."""
    # os.path.realpath in Python 3.10+ resolves all symlinks along both existing and dangling tails.
    return Path(os.path.realpath(os.path.abspath(str(path))))


def validate_isolated_model_output(
    target_path: Path,
    *,
    protected_roots: Iterable[Path] = DEFAULT_PROTECTED_ROOTS,
    protected_serving_aliases: Iterable[Path] = (),
    allow_existing_overwrite: bool = False,
) -> Path:
    """Validate that `target_path` is strictly isolated from production serving paths.

    Fails closed when:
      - `target_path` is empty or relative without explicit resolution.
      - `target_path` (or any symlink along its path or parent directory) resolves
        inside any protected production root (e.g. `~/.cache/symon-preview-models`,
        `/MinIO`, `engine/api/data`, `engine/storage/minio-data`).
      - `target_path` is a symlink or resolves to any explicit protected serving alias.
      - `target_path` already exists on disk (unless `allow_existing_overwrite=True`
        on an already-verified isolated path).
      - `target_path` itself is a symlink (even dangling!).
    """
    raw = str(target_path or "").strip()
    if not raw:
        raise ArtifactOutputGuardError("Explicit isolated output path is required (empty path refused).")

    p = Path(raw)
    if p.is_symlink():
        raise ArtifactOutputGuardError(f"Symlink output target refused (possible production alias): {p}")

    # Walk parent components to catch symlinked parent dirs pointing into protected roots
    resolved = _resolve_with_existing_ancestor(p)
    roots_real = [_resolve_with_existing_ancestor(Path(r)) for r in protected_roots]
    aliases_real = [_resolve_with_existing_ancestor(Path(a)) for a in protected_serving_aliases]

    for root in roots_real:
        if resolved == root or _is_within(resolved, root):
            raise ArtifactOutputGuardError(
                f"Refusing to write model output into protected production path: {p} -> {resolved} (protected root: {root})"
            )

    for alias in aliases_real:
        if resolved == alias:
            raise ArtifactOutputGuardError(
                f"Refusing to overwrite protected serving alias: {p} -> {resolved}"
            )

    # Also check active env override SYMON_GGUF_MODEL if set
    live_env_model = os.environ.get("SYMON_GGUF_MODEL", "").strip()
    if live_env_model:
        live_real = _resolve_with_existing_ancestor(Path(live_env_model))
        if resolved == live_real:
            raise ArtifactOutputGuardError(
                f"Refusing to overwrite active SYMON_GGUF_MODEL target: {p} -> {resolved}"
            )

    if resolved.exists() and not allow_existing_overwrite:
        raise ArtifactOutputGuardError(
            f"Refusing to overwrite existing output file: {resolved} (use a fresh isolated path or explicit overwrite)"
        )

    return resolved


def safe_publish_isolated_artifact(
    tmp_src: Path,
    target_path: Path,
    *,
    protected_roots: Iterable[Path] = DEFAULT_PROTECTED_ROOTS,
    protected_serving_aliases: Iterable[Path] = (),
    allow_existing_overwrite: bool = False,
) -> Path:
    """Re-validate `target_path` immediately before atomic move from `tmp_src`."""
    resolved_target = validate_isolated_model_output(
        target_path,
        protected_roots=protected_roots,
        protected_serving_aliases=protected_serving_aliases,
        allow_existing_overwrite=allow_existing_overwrite,
    )
    src_real = _resolve_with_existing_ancestor(tmp_src)
    if not src_real.is_file():
        raise ArtifactOutputGuardError(f"Temporary artifact source missing: {tmp_src}")
    resolved_target.parent.mkdir(parents=True, exist_ok=True)
    # Re-check immediately prior to move to close TOCTOU window on symlink/file creation
    if Path(target_path).is_symlink():
        raise ArtifactOutputGuardError(f"Symlink appeared at target path before move: {target_path}")
    if resolved_target.exists() and not allow_existing_overwrite:
        raise ArtifactOutputGuardError(f"Target file appeared before move: {resolved_target}")
    shutil.move(str(src_real), str(resolved_target))
    return resolved_target
