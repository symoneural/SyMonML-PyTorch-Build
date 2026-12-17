"""Read-only inspector and bounded code search over pinned NVIDIA reference trees."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from config import (
    DEFAULT_REF_READ_LINES,
    DEFAULT_REF_SEARCH_HITS,
    MAX_REF_READ_LINES,
    MAX_REF_SCAN_FILE_BYTES,
    MAX_REF_SEARCH_HITS,
    ServerConfig,
    resolve_confined_path,
    sanitize_text,
)

_SKIP_DIRS = frozenset(
    {".git", "build", "dist", "__pycache__", "node_modules", ".venv", "target", ".cache"}
)
_TEXT_EXTS = frozenset(
    {
        ".h",
        ".hh",
        ".hpp",
        ".hxx",
        ".cuh",
        ".c",
        ".cc",
        ".cpp",
        ".cxx",
        ".cu",
        ".ptx",
        ".py",
        ".rs",
        ".md",
        ".txt",
        ".cmake",
        ".json",
        ".yaml",
        ".yml",
        ".toml",
        ".sh",
    }
)


def _load_pins(cfg: ServerConfig) -> dict[str, dict[str, Any]]:
    pins_dir = cfg.nvidia_refs_dir / "_pins"
    if not pins_dir.is_dir():
        return {}
    pins: dict[str, dict[str, Any]] = {}
    for pin_file in sorted(pins_dir.glob("*.pin.json")):
        try:
            data = json.loads(pin_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        component = str(data.get("component") or pin_file.stem.replace(".pin", "")).strip()
        if not component:
            continue
        tree_raw = str(data.get("tree") or "").strip()
        # Prefer tree inside cfg.nvidia_refs_dir if pin points elsewhere (e.g., temp test fixtures).
        local_candidate = cfg.nvidia_refs_dir / component
        if local_candidate.is_dir():
            tree_path = local_candidate.resolve()
        elif tree_raw and Path(tree_raw).is_dir():
            # Only trust pin tree if it stays strictly inside cfg.nvidia_refs_dir.
            try:
                tree_path = Path(tree_raw).resolve()
                tree_path.relative_to(cfg.nvidia_refs_dir.resolve())
            except ValueError:
                continue
        else:
            tree_path = local_candidate
        pins[component] = {
            "component": component,
            "commit_sha": str(data.get("commit_sha") or ""),
            "commit_date": str(data.get("commit_date") or ""),
            "declared_license": str(data.get("declared_license") or ""),
            "upstream_url": str(data.get("upstream_url") or ""),
            "size_on_disk": str(data.get("size_on_disk") or ""),
            "worktree_clean": bool(data.get("worktree_clean", False)),
            "tree_path": tree_path,
            "available": tree_path.is_dir(),
        }
    return pins


def _resolve_component_root(cfg: ServerConfig, component: str) -> tuple[dict[str, Any], Path]:
    comp = (component or "").strip()
    pins = _load_pins(cfg)
    if comp not in pins:
        allowed = ", ".join(sorted(pins.keys())) or "(none)"
        raise ValueError(f"Unknown NVIDIA ref component '{comp}'. Allowed: {allowed}")
    entry = pins[comp]
    root: Path = entry["tree_path"]
    if not root.is_dir():
        raise FileNotFoundError(f"Reference tree not present on disk: {comp}")
    return entry, root.resolve(strict=True)


def list_nvidia_refs(cfg: ServerConfig) -> dict[str, Any]:
    pins = _load_pins(cfg)
    items = [
        {
            "component": p["component"],
            "commit_sha": p["commit_sha"],
            "commit_date": p["commit_date"],
            "declared_license": p["declared_license"],
            "upstream_url": p["upstream_url"],
            "size_on_disk": p["size_on_disk"],
            "worktree_clean": p["worktree_clean"],
            "available": p["available"],
        }
        for p in pins.values()
    ]
    return {
        "refs_root": str(cfg.nvidia_refs_dir),
        "count": len(items),
        "components": items,
    }


def search_nvidia_refs(
    cfg: ServerConfig,
    component: str,
    query: str,
    path_prefix: str = "",
    file_ext: str = "",
    limit: int = DEFAULT_REF_SEARCH_HITS,
) -> dict[str, Any]:
    needle = (query or "").strip()
    if not needle:
        raise ValueError("query must be a non-empty string.")
    if len(needle) > 200:
        raise ValueError("query length exceeds 200 characters.")

    entry, comp_root = _resolve_component_root(cfg, component)
    scan_root = (
        resolve_confined_path(comp_root, path_prefix)
        if (path_prefix or "").strip()
        else comp_root
    )
    if not scan_root.exists():
        raise FileNotFoundError(f"path_prefix not found inside {entry['component']}: {path_prefix}")

    ext_filter = (file_ext or "").strip().lower()
    if ext_filter and not ext_filter.startswith("."):
        ext_filter = "." + ext_filter

    bounded_limit = max(1, min(int(limit), MAX_REF_SEARCH_HITS))
    pattern = re.compile(re.escape(needle), re.IGNORECASE)

    hits: list[dict[str, Any]] = []
    files_scanned = 0
    truncated = False

    def _scan_file(fpath: Path) -> bool:
        nonlocal files_scanned, truncated
        try:
            real_f = fpath.resolve(strict=True)
            real_f.relative_to(comp_root)
            st = real_f.stat()
        except (OSError, ValueError):
            return False
        if st.st_size == 0 or st.st_size > MAX_REF_SCAN_FILE_BYTES:
            return False
        suffix = real_f.suffix.lower()
        if ext_filter:
            if suffix != ext_filter:
                return False
        elif suffix not in _TEXT_EXTS and real_f.name not in ("CMakeLists.txt", "Makefile"):
            return False

        files_scanned += 1
        try:
            raw_bytes = real_f.read_bytes()
        except OSError:
            return False
        if b"\x00" in raw_bytes[:2048]:
            return False

        text = raw_bytes.decode("utf-8", errors="ignore")
        rel = real_f.relative_to(comp_root).as_posix()
        for line_no, line in enumerate(text.splitlines(), start=1):
            if pattern.search(line):
                hits.append(
                    {
                        "path": rel,
                        "line": line_no,
                        "text": sanitize_text(line.strip(), 260),
                    }
                )
                if len(hits) >= bounded_limit:
                    truncated = True
                    return True
        return False

    if scan_root.is_file():
        _scan_file(scan_root)
    else:
        for dirpath, dirnames, filenames in os.walk(scan_root, followlinks=False):
            dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
            for fname in sorted(filenames):
                if _scan_file(Path(dirpath) / fname):
                    break
            if truncated:
                break

    return {
        "component": entry["component"],
        "commit_sha": entry["commit_sha"],
        "query": needle,
        "path_prefix": path_prefix or None,
        "file_ext": ext_filter or None,
        "files_scanned": files_scanned,
        "count": len(hits),
        "truncated": truncated,
        "hits": hits,
    }


def read_nvidia_ref_file(
    cfg: ServerConfig,
    component: str,
    relative_path: str,
    start_line: int = 1,
    end_line: int = DEFAULT_REF_READ_LINES,
) -> dict[str, Any]:
    entry, comp_root = _resolve_component_root(cfg, component)
    target = resolve_confined_path(comp_root, relative_path)
    if not target.is_file():
        raise FileNotFoundError(f"File not found in {entry['component']}: {relative_path}")

    st = target.stat()
    if st.st_size > 4 * MAX_REF_SCAN_FILE_BYTES:
        raise ValueError("Requested file exceeds 4 MiB read limit.")

    raw_bytes = target.read_bytes()
    if b"\x00" in raw_bytes[:2048]:
        raise ValueError("Binary files cannot be read via read_nvidia_ref_file.")

    lines = raw_bytes.decode("utf-8", errors="ignore").splitlines()
    total_lines = len(lines)
    start = max(1, int(start_line))
    requested_end = int(end_line) if end_line is not None else (start + DEFAULT_REF_READ_LINES - 1)
    end = min(total_lines, max(start, min(requested_end, start + MAX_REF_READ_LINES - 1)))

    excerpt_lines = [
        f"{idx}: {lines[idx - 1]}" for idx in range(start, end + 1)
    ] if start <= total_lines else []

    return {
        "component": entry["component"],
        "commit_sha": entry["commit_sha"],
        "declared_license": entry["declared_license"],
        "relative_path": target.relative_to(comp_root).as_posix(),
        "start_line": start,
        "end_line": end,
        "total_lines": total_lines,
        "content": sanitize_text("\n".join(excerpt_lines), max_chars=16000),
    }
