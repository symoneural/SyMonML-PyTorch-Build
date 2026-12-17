#!/usr/bin/env python3
"""Sphinx HTML section parser and SQLite FTS5 BM25 indexer for NVIDIA CUDA 13.5 docs."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from config import (
    DEFAULT_DOC_RETURN_CHARS,
    DEFAULT_SEARCH_RESULTS,
    MAX_CHUNK_CHARS,
    MAX_DOC_RETURN_CHARS,
    MAX_SEARCH_RESULTS,
    ServerConfig,
    load_config,
    sanitize_text,
)

INDEX_SCHEMA_VERSION = 1

_SKIP_TAGS = frozenset({"script", "style", "nav", "footer", "header", "noscript", "svg"})
_VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
_BLOCK_TAGS = frozenset(
    {"p", "div", "li", "tr", "pre", "blockquote", "dt", "dd", "br", "hr", "table"}
)
_HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4"})
_SKIP_DIR_NAMES = frozenset({"_static", "_sources", "_images", "pdf"})
_WS_COLLAPSE_RE = re.compile(r"[ \t\r\f\v]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")
_PERMALINK_RE = re.compile(r"[\u00b6\uf0c1#]+\s*$")
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_FTS_TOKEN_CLEAN_RE = re.compile(r"[^\w.+:/-]+", re.UNICODE)


@dataclass(frozen=True)
class DocChunk:
    chunk_id: str
    manual: str
    rel_path: str
    page_title: str
    heading: str
    anchor: str
    seq_in_page: int
    body: str


class _SphinxSectionParser(HTMLParser):
    """Streaming, non-backtracking HTMLParser splitting Sphinx pages into heading sections."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.page_title: str = ""
        self.sections: list[tuple[str, str, str]] = []  # (anchor, heading, text)

        self._in_title = False
        self._title_parts: list[str] = []

        self._main_depth: int | None = None
        self._depth = 0
        self._skip_depth = 0
        self._in_pre = 0

        self._section_ids: list[tuple[int, str]] = []
        self._in_heading = False
        self._heading_parts: list[str] = []
        self._heading_id = ""

        self._cur_anchor = ""
        self._cur_heading = ""
        self._cur_parts: list[str] = []

        # Fallback accumulator when a page lacks role="main" / <article>.
        self._in_body = False
        self._body_parts: list[str] = []

    def _active(self) -> bool:
        return self._main_depth is not None and self._skip_depth == 0

    def _flush_section(self) -> None:
        raw = "".join(self._cur_parts)
        text = _normalize_text(raw)
        if text or self._cur_heading:
            self.sections.append((self._cur_anchor, self._cur_heading, text))
        self._cur_parts = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        if tag_l in _VOID_TAGS:
            if self._active() and tag_l in ("br", "hr"):
                self._cur_parts.append("\n")
            return

        self._depth += 1
        attr_map = {k.lower(): (v or "") for k, v in attrs}

        if tag_l == "title":
            self._in_title = True
            return
        if tag_l == "body":
            self._in_body = True

        # Skip non-content subtrees (sidebars, nav, scripts, styles, TOC).
        if self._skip_depth > 0:
            self._skip_depth += 1
            return

        cls_tokens = set(attr_map.get("class", "").lower().split())
        role = attr_map.get("role", "").lower()
        if (
            tag_l in _SKIP_TAGS
            or role in ("navigation", "banner", "contentinfo", "search")
            or bool(
                cls_tokens
                & {
                    "sphinxsidebar",
                    "wy-nav-side",
                    "wy-nav-top",
                    "bd-sidebar-primary",
                    "bd-sidebar-secondary",
                    "bd-header",
                    "bd-footer",
                    "headerlink",
                    "prev-next-area",
                    "breadcrumbs",
                    "rst-footer-buttons",
                }
            )
        ):
            self._skip_depth = 1
            return

        # Detect main content container (<article>, <main>, role="main", id="contents", wy-nav-content).
        if self._main_depth is None:
            elem_id = attr_map.get("id", "").lower()
            if (
                tag_l in ("article", "main")
                or role == "main"
                or elem_id in ("contents", "main-content")
                or "document" in cls_tokens
                or "wy-nav-content" in cls_tokens
                or "body" in cls_tokens
            ):
                self._main_depth = self._depth

        if not self._active():
            return

        if tag_l in ("section", "div") and attr_map.get("id"):
            self._section_ids.append((self._depth, attr_map["id"]))

        if tag_l == "pre":
            self._in_pre += 1
            self._cur_parts.append("\n```\n")
            return

        if tag_l in _HEADING_TAGS:
            self._flush_section()
            self._in_heading = True
            self._heading_parts = []
            self._heading_id = attr_map.get("id") or (
                self._section_ids[-1][1] if self._section_ids else ""
            )
            return

        if tag_l in _BLOCK_TAGS:
            self._cur_parts.append("\n")
        elif tag_l in ("td", "th"):
            self._cur_parts.append(" | ")

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l in _VOID_TAGS:
            return

        if tag_l == "title":
            self._in_title = False
            self.page_title = _clean_heading("".join(self._title_parts))
            self._depth = max(0, self._depth - 1)
            return

        if self._skip_depth > 0:
            self._skip_depth -= 1
            self._depth = max(0, self._depth - 1)
            return

        if self._active():
            if tag_l == "pre" and self._in_pre > 0:
                self._in_pre -= 1
                self._cur_parts.append("\n```\n")
            elif tag_l in _HEADING_TAGS and self._in_heading:
                self._in_heading = False
                self._cur_heading = _clean_heading("".join(self._heading_parts))
                self._cur_anchor = self._heading_id
                self._heading_parts = []
            elif tag_l in _BLOCK_TAGS:
                self._cur_parts.append("\n")

        while self._section_ids and self._section_ids[-1][0] >= self._depth:
            self._section_ids.pop()

        if self._main_depth is not None and self._depth <= self._main_depth:
            self._flush_section()
            self._main_depth = None

        if tag_l == "body":
            self._in_body = False

        self._depth = max(0, self._depth - 1)

    def handle_data(self, data: str) -> None:
        if not data:
            return
        if self._in_title:
            self._title_parts.append(data)
            return
        if self._skip_depth > 0:
            return
        if self._active():
            if self._in_heading:
                self._heading_parts.append(data)
            else:
                self._cur_parts.append(data)
        elif self._in_body and self._main_depth is None:
            self._body_parts.append(data)

    def finalize(self) -> list[tuple[str, str, str]]:
        self._flush_section()
        if not self.sections and self._body_parts:
            text = _normalize_text("".join(self._body_parts))
            if text:
                self.sections.append(("top", self.page_title or "Document", text))
        return self.sections


def _clean_heading(raw: str) -> str:
    text = _WS_COLLAPSE_RE.sub(" ", raw.replace("\n", " ")).strip()
    return _PERMALINK_RE.sub("", text).strip()


def _normalize_text(raw: str) -> str:
    lines = [_WS_COLLAPSE_RE.sub(" ", line).strip() for line in raw.splitlines()]
    joined = "\n".join(lines)
    return _MULTI_NL_RE.sub("\n\n", joined).strip()


def _slugify(value: str, fallback: str) -> str:
    slug = _SLUG_RE.sub("-", value.lower()).strip("-")
    return slug[:64] if slug else fallback


def _split_long_body(body: str, limit: int = MAX_CHUNK_CHARS) -> list[str]:
    if len(body) <= limit:
        return [body]
    parts: list[str] = []
    remaining = body
    while len(remaining) > limit:
        cut = remaining.rfind("\n\n", 0, limit)
        if cut < limit // 3:
            cut = remaining.rfind("\n", 0, limit)
        if cut < limit // 3:
            cut = remaining.rfind(" ", 0, limit)
        if cut < limit // 4:
            cut = limit
        parts.append(remaining[:cut].strip())
        remaining = remaining[cut:].lstrip()
    if remaining:
        parts.append(remaining)
    return parts


def parse_html_file(html_path: Path, docs_root: Path) -> list[DocChunk]:
    """Parse one CUDA HTML file into bounded, heading-anchored DocChunk records."""
    rel = html_path.relative_to(docs_root).as_posix()
    manual = rel.split("/", 1)[0] if "/" in rel else "_root"

    raw = html_path.read_text(encoding="utf-8", errors="ignore")
    parser = _SphinxSectionParser()
    parser.feed(raw)
    parser.close()
    raw_sections = parser.finalize()

    page_title = parser.page_title or rel
    chunks: list[DocChunk] = []
    used_ids: set[str] = set()
    seq = 0

    for idx, (anchor, heading, body) in enumerate(raw_sections):
        if not body and not heading:
            continue
        effective_heading = heading or page_title
        base_anchor = anchor.strip() or _slugify(effective_heading, f"sec-{idx}")
        sub_bodies = _split_long_body(body or effective_heading, MAX_CHUNK_CHARS)

        for part_idx, sub_body in enumerate(sub_bodies):
            suffix = f"-p{part_idx + 1}" if len(sub_bodies) > 1 else ""
            cand_anchor = f"{base_anchor}{suffix}"
            chunk_id = f"{rel}#{cand_anchor}"
            dedup = 2
            while chunk_id in used_ids:
                chunk_id = f"{rel}#{cand_anchor}-{dedup}"
                dedup += 1
            used_ids.add(chunk_id)

            chunks.append(
                DocChunk(
                    chunk_id=chunk_id,
                    manual=manual,
                    rel_path=rel,
                    page_title=page_title,
                    heading=effective_heading,
                    anchor=cand_anchor,
                    seq_in_page=seq,
                    body=sub_body,
                )
            )
            seq += 1

    return chunks


def _discover_html_files(docs_root: Path) -> list[Path]:
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(docs_root):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIR_NAMES)
        for fname in sorted(filenames):
            if fname.endswith(".html") and fname not in ("genindex.html", "search.html"):
                files.append(Path(dirpath) / fname)
    return files


def _corpus_fingerprint(files: list[Path], docs_root: Path) -> str:
    h = hashlib.sha256()
    h.update(f"schema={INDEX_SCHEMA_VERSION};count={len(files)}\n".encode("utf-8"))
    for path in files:
        st = path.stat()
        rel = path.relative_to(docs_root).as_posix()
        h.update(f"{rel}:{st.st_size}:{int(st.st_mtime)}\n".encode("utf-8"))
    return h.hexdigest()


def build_index(cfg: ServerConfig, force: bool = False) -> dict[str, Any]:
    """Atomically build (or verify up-to-date) SQLite FTS5 index of all CUDA HTML manuals."""
    docs_root = cfg.cuda_docs_dir.resolve()
    if not docs_root.is_dir():
        raise FileNotFoundError(f"CUDA docs directory not found: {docs_root}")

    t0 = time.monotonic()
    html_files = _discover_html_files(docs_root)
    fingerprint = _corpus_fingerprint(html_files, docs_root)

    if not force and cfg.index_path.is_file():
        existing = read_index_meta(cfg.index_path)
        if (
            existing
            and existing.get("fingerprint") == fingerprint
            and existing.get("schema_version") == str(INDEX_SCHEMA_VERSION)
        ):
            return {
                "status": "up_to_date",
                "index_path": str(cfg.index_path),
                "pages": int(existing.get("pages", 0)),
                "chunks": int(existing.get("chunks", 0)),
                "manuals": int(existing.get("manuals", 0)),
                "elapsed_s": round(time.monotonic() - t0, 3),
            }

    cfg.index_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cfg.index_path.with_name(f"{cfg.index_path.name}.tmp.{os.getpid()}")
    if tmp_path.exists():
        tmp_path.unlink()

    conn = sqlite3.connect(str(tmp_path))
    try:
        conn.execute("PRAGMA synchronous = OFF;")
        conn.execute("PRAGMA journal_mode = MEMORY;")
        conn.execute(
            """
            CREATE TABLE meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE chunks (
                rowid INTEGER PRIMARY KEY,
                chunk_id TEXT UNIQUE NOT NULL,
                manual TEXT NOT NULL,
                rel_path TEXT NOT NULL,
                page_title TEXT NOT NULL,
                heading TEXT NOT NULL,
                anchor TEXT NOT NULL,
                seq_in_page INTEGER NOT NULL,
                body TEXT NOT NULL
            );
            """
        )
        conn.execute(
            "CREATE INDEX idx_chunks_manual ON chunks(manual);"
        )
        conn.execute(
            "CREATE INDEX idx_chunks_page_seq ON chunks(rel_path, seq_in_page);"
        )
        conn.execute(
            """
            CREATE VIRTUAL TABLE chunks_fts USING fts5(
                manual,
                page_title,
                heading,
                body,
                content='chunks',
                content_rowid='rowid',
                tokenize="unicode61 tokenchars '_'"
            );
            """
        )

        manuals_seen: set[str] = set()
        total_chunks = 0
        batch: list[tuple[str, str, str, str, str, str, int, str]] = []

        for html_file in html_files:
            page_chunks = parse_html_file(html_file, docs_root)
            for ch in page_chunks:
                manuals_seen.add(ch.manual)
                batch.append(
                    (
                        ch.chunk_id,
                        ch.manual,
                        ch.rel_path,
                        ch.page_title,
                        ch.heading,
                        ch.anchor,
                        ch.seq_in_page,
                        ch.body,
                    )
                )
            if len(batch) >= 1000:
                conn.executemany(
                    """
                    INSERT INTO chunks(
                        chunk_id, manual, rel_path, page_title, heading, anchor, seq_in_page, body
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    batch,
                )
                total_chunks += len(batch)
                batch.clear()

        if batch:
            conn.executemany(
                """
                INSERT INTO chunks(
                    chunk_id, manual, rel_path, page_title, heading, anchor, seq_in_page, body
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
            total_chunks += len(batch)
            batch.clear()

        # Populate external-content FTS5 index in one bulk pass and optimize B-tree segments.
        conn.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('rebuild');")
        conn.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('optimize');")

        meta_rows = [
            ("schema_version", str(INDEX_SCHEMA_VERSION)),
            ("fingerprint", fingerprint),
            ("docs_root", str(docs_root)),
            ("pages", str(len(html_files))),
            ("chunks", str(total_chunks)),
            ("manuals", str(len(manuals_seen))),
            ("built_at_epoch", str(int(time.time()))),
        ]
        conn.executemany("INSERT INTO meta(key, value) VALUES (?, ?)", meta_rows)
        conn.commit()
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.close()

        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, cfg.index_path)
    except Exception:
        conn.close()
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

    return {
        "status": "rebuilt",
        "index_path": str(cfg.index_path),
        "pages": len(html_files),
        "chunks": total_chunks,
        "manuals": len(manuals_seen),
        "elapsed_s": round(time.monotonic() - t0, 3),
    }


def read_index_meta(index_path: Path) -> dict[str, str] | None:
    if not index_path.is_file():
        return None
    try:
        conn = sqlite3.connect(f"file:{index_path}?mode=ro", uri=True)
        try:
            rows = conn.execute("SELECT key, value FROM meta").fetchall()
            return {str(k): str(v) for k, v in rows}
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def _open_readonly(cfg: ServerConfig) -> sqlite3.Connection:
    if not cfg.index_path.is_file():
        sys.stderr.write(
            f"[symon-cuda-docs] Index missing at {cfg.index_path}; building once...\n"
        )
        sys.stderr.flush()
        build_index(cfg, force=False)
    conn = sqlite3.connect(f"file:{cfg.index_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def build_fts_query(raw_query: str) -> str:
    """Convert raw user query (including PTX/C++ symbols) into safe SQLite FTS5 syntax."""
    tokens: list[str] = []
    # Preserve explicitly quoted phrases first, then tokenize remaining parts.
    for match in re.finditer(r'"([^"]+)"|(\S+)', raw_query.strip()):
        quoted, bare = match.groups()
        if quoted is not None:
            inner = quoted.replace('"', " ").strip()
            if inner:
                tokens.append(f'"{inner}"')
            continue
        cleaned = _FTS_TOKEN_CLEAN_RE.sub(" ", bare or "").strip()
        if not cleaned:
            continue
        for piece in cleaned.split():
            if not piece:
                continue
            # Quote any token with dots/colons/hyphens/slashes or reserved FTS5 operators.
            if (
                any(ch in piece for ch in ".:/-+")
                or piece.upper() in ("AND", "OR", "NOT", "NEAR")
            ):
                safe = piece.replace('"', "")
                if safe:
                    tokens.append(f'"{safe}"')
            else:
                tokens.append(piece)
    return " ".join(tokens)


def list_cuda_manuals(cfg: ServerConfig, filter_text: str = "") -> dict[str, Any]:
    conn = _open_readonly(cfg)
    try:
        meta = {
            str(r["key"]): str(r["value"])
            for r in conn.execute("SELECT key, value FROM meta").fetchall()
        }
        rows = conn.execute(
            """
            SELECT manual,
                   COUNT(DISTINCT rel_path) AS pages,
                   COUNT(*) AS chunks,
                   MIN(page_title) AS sample_title
            FROM chunks
            GROUP BY manual
            ORDER BY manual ASC
            """
        ).fetchall()
    finally:
        conn.close()

    needle = (filter_text or "").strip().lower()
    manuals = []
    for r in rows:
        name = str(r["manual"])
        sample = str(r["sample_title"] or "")
        if needle and needle not in name.lower() and needle not in sample.lower():
            continue
        manuals.append(
            {
                "manual": name,
                "pages": int(r["pages"]),
                "chunks": int(r["chunks"]),
                "sample_title": sanitize_text(sample, 160),
            }
        )

    return {
        "index_path": str(cfg.index_path),
        "docs_root": meta.get("docs_root", str(cfg.cuda_docs_dir)),
        "total_pages": int(meta.get("pages", 0)),
        "total_chunks": int(meta.get("chunks", 0)),
        "manual_count": len(manuals),
        "manuals": manuals,
    }


def search_cuda_docs(
    cfg: ServerConfig,
    query: str,
    manual: str = "",
    limit: int = DEFAULT_SEARCH_RESULTS,
) -> dict[str, Any]:
    raw_query = (query or "").strip()
    if not raw_query:
        raise ValueError("query must be a non-empty string.")
    fts_query = build_fts_query(raw_query)
    if not fts_query:
        raise ValueError("query contains no searchable terms.")

    bounded_limit = max(1, min(int(limit), MAX_SEARCH_RESULTS))
    manual_filter = (manual or "").strip()

    conn = _open_readonly(cfg)
    try:
        # Weight columns: manual=0.5, page_title=3.0, heading=5.0, body=1.0
        sql = """
            SELECT c.chunk_id,
                   c.manual,
                   c.rel_path,
                   c.page_title,
                   c.heading,
                   bm25(chunks_fts, 0.5, 3.0, 5.0, 1.0) AS rank,
                   snippet(chunks_fts, 3, '[', ']', ' ... ', 28) AS excerpt
            FROM chunks_fts
            JOIN chunks c ON c.rowid = chunks_fts.rowid
            WHERE chunks_fts MATCH ?
        """
        params: list[Any] = [fts_query]
        if manual_filter:
            sql += " AND c.manual = ?"
            params.append(manual_filter)
        sql += " ORDER BY rank ASC LIMIT ?"
        params.append(bounded_limit)

        rows = conn.execute(sql, params).fetchall()
        # Fallback to OR semantics if strict AND returns 0 results on multi-word queries.
        used_fallback = False
        if not rows and " " in fts_query:
            or_query = " OR ".join(re.findall(r'"[^"]+"|\S+', fts_query))
            params[0] = or_query
            rows = conn.execute(sql, params).fetchall()
            used_fallback = True
    finally:
        conn.close()

    results = [
        {
            "chunk_id": str(r["chunk_id"]),
            "manual": str(r["manual"]),
            "title": sanitize_text(str(r["page_title"]), 200),
            "heading": sanitize_text(str(r["heading"]), 200),
            "score": round(-float(r["rank"]), 4),
            "snippet": sanitize_text(str(r["excerpt"] or ""), 500),
        }
        for r in rows
    ]

    return {
        "query": raw_query,
        "fts_query": fts_query,
        "manual_filter": manual_filter or None,
        "fallback_or": used_fallback,
        "count": len(results),
        "results": results,
    }


def get_cuda_doc(
    cfg: ServerConfig,
    chunk_id: str,
    context: int = 0,
    max_chars: int = DEFAULT_DOC_RETURN_CHARS,
) -> dict[str, Any]:
    cid = (chunk_id or "").strip()
    if not cid:
        raise ValueError("chunk_id must be a non-empty string.")
    ctx = max(0, min(int(context), 2))
    cap = max(500, min(int(max_chars), MAX_DOC_RETURN_CHARS))

    conn = _open_readonly(cfg)
    try:
        row = conn.execute(
            """
            SELECT chunk_id, manual, rel_path, page_title, heading, anchor, seq_in_page, body
            FROM chunks
            WHERE chunk_id = ?
            """,
            (cid,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Unknown chunk_id: {cid}")

        rel_path = str(row["rel_path"])
        seq = int(row["seq_in_page"])
        if ctx > 0:
            rows = conn.execute(
                """
                SELECT chunk_id, heading, seq_in_page, body
                FROM chunks
                WHERE rel_path = ? AND seq_in_page BETWEEN ? AND ?
                ORDER BY seq_in_page ASC
                """,
                (rel_path, seq - ctx, seq + ctx),
            ).fetchall()
        else:
            rows = [row]
    finally:
        conn.close()

    blocks = []
    included_ids = []
    for r in rows:
        included_ids.append(str(r["chunk_id"]))
        blocks.append(f"## {r['heading']}\n\n{r['body']}")
    combined = sanitize_text("\n\n---\n\n".join(blocks), max_chars=cap)

    return {
        "chunk_id": str(row["chunk_id"]),
        "manual": str(row["manual"]),
        "rel_path": rel_path,
        "title": sanitize_text(str(row["page_title"]), 240),
        "heading": sanitize_text(str(row["heading"]), 240),
        "included_chunk_ids": included_ids,
        "content": combined,
    }


def _main() -> None:
    ap = argparse.ArgumentParser(description="Build or inspect Symon CUDA 13.5 FTS5 docs index.")
    ap.add_argument("--rebuild", action="store_true", help="Force full rebuild of the SQLite FTS5 index.")
    ap.add_argument("--stats", action="store_true", help="Print current index stats as JSON.")
    ap.add_argument("--search", default="", help="Run a quick test search query.")
    args = ap.parse_args()

    cfg = load_config()
    if args.stats:
        print(json.dumps(list_cuda_manuals(cfg), indent=2))
        return
    if args.search:
        print(json.dumps(search_cuda_docs(cfg, args.search), indent=2))
        return
    summary = build_index(cfg, force=args.rebuild)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    _main()
