"""Configuration, path containment, and output sanitization for symon-cuda-docs MCP."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CUDA_DOCS_SUBPATH = Path("cuda-13.5.0-docs/docs.nvidia.com/cuda/archive/13.5.0")
DEFAULT_NVIDIA_REFS_SUBPATH = Path("nvidia-refs")
DEFAULT_INDEX_FILENAME = "cuda-docs-fts5.sqlite"

MAX_CHUNK_CHARS = 6000
MAX_DOC_RETURN_CHARS = 16000
DEFAULT_DOC_RETURN_CHARS = 8000
MAX_SEARCH_RESULTS = 25
DEFAULT_SEARCH_RESULTS = 10
MAX_REF_READ_LINES = 250
DEFAULT_REF_READ_LINES = 120
MAX_REF_SEARCH_HITS = 50
DEFAULT_REF_SEARCH_HITS = 20
MAX_REF_SCAN_FILE_BYTES = 1024 * 1024  # 1 MiB per source file

# Prompt-injection control tag stripping aligned with SymonStack mcp-server-dev skill.
_INJECTION_TAG_RE = re.compile(
    r"</?(?:system|assistant|user|tool_call|tool_response|instructions?|prompt)\b[^>]*>"
    r"|<\|(?:im_start|im_end|endoftext|system|user|assistant)\|>",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ServerConfig:
    cuda_docs_dir: Path
    nvidia_refs_dir: Path
    index_path: Path


def load_config() -> ServerConfig:
    home = Path.home()
    docs_env = os.environ.get("SYMON_CUDA_DOCS_DIR", "").strip()
    refs_env = os.environ.get("SYMON_NVIDIA_REFS_DIR", "").strip()
    index_env = os.environ.get("SYMON_CUDA_DOCS_INDEX", "").strip()

    cuda_docs_dir = (
        Path(docs_env).expanduser()
        if docs_env
        else (home / DEFAULT_CUDA_DOCS_SUBPATH)
    )
    nvidia_refs_dir = (
        Path(refs_env).expanduser()
        if refs_env
        else (home / DEFAULT_NVIDIA_REFS_SUBPATH)
    )

    if index_env:
        index_path = Path(index_env).expanduser()
    else:
        cache_root = Path(
            os.environ.get("XDG_CACHE_HOME", "").strip() or (home / ".cache")
        ).expanduser()
        index_path = cache_root / "symon" / DEFAULT_INDEX_FILENAME

    return ServerConfig(
        cuda_docs_dir=cuda_docs_dir,
        nvidia_refs_dir=nvidia_refs_dir,
        index_path=index_path,
    )


def resolve_confined_path(root: Path, relative_path: str) -> Path:
    """Resolve `relative_path` strictly inside `root`, rejecting traversal & symlink escapes."""
    if not isinstance(relative_path, str) or not relative_path.strip():
        raise ValueError("Path must be a non-empty relative path.")
    if "\x00" in relative_path:
        raise ValueError("Null bytes are not permitted in paths.")

    cleaned = relative_path.strip()
    if cleaned.startswith("/") or cleaned.startswith("\\"):
        raise ValueError("Absolute paths are not permitted.")

    root_real = root.resolve(strict=True)
    candidate = (root_real / cleaned).resolve(strict=False)
    try:
        candidate.relative_to(root_real)
    except ValueError as exc:
        raise ValueError("Path escapes allowed root directory.") from exc
    return candidate


def sanitize_text(text: str, max_chars: int | None = None) -> str:
    """Strip prompt-injection control tags and enforce optional character ceiling."""
    if not text:
        return ""
    cleaned = _INJECTION_TAG_RE.sub("", text)
    if max_chars is not None and len(cleaned) > max_chars:
        return cleaned[: max(0, max_chars - 24)].rstrip() + "\n... [truncated]"
    return cleaned
