#!/usr/bin/env python3
"""Export complete Antigravity session history into ChatGPT-friendly chronological Markdown files.

Reads both `~/.gemini/antigravity` and `~/.gemini/antigravity-cli` SQLite step stores,
overlays `transcript_full.jsonl` / `transcript.jsonl` when present, deduplicates inherited
fork prefixes (while keeping every diverged turn verbatim), scrubs credentials/tokens,
and emits sequentially numbered `< 10 MB` Markdown files plus a chronological session index.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

STEP_TYPE_NAMES: dict[int, tuple[str, str]] = {
    14: ("USER_EXPLICIT", "USER_INPUT"),
    15: ("MODEL", "PLANNER_RESPONSE"),
    17: ("SYSTEM", "ERROR_MESSAGE"),
    23: ("SYSTEM", "CHECKPOINT"),
    101: ("SYSTEM", "SYSTEM_MESSAGE"),
    132: ("MODEL", "GENERIC"),
}

STATUS_NAMES: dict[int, str] = {
    1: "PENDING",
    2: "RUNNING",
    3: "DONE",
    4: "ERROR",
    5: "DONE",
}

DEFAULT_MAX_PART_BYTES = 8_000_000  # Safely below ChatGPT's 10 MB threshold

SECRET_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "pem_private_key",
        re.compile(
            r'-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----(?:[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----|(?:(?:\\n|\r?\n)[ \t"\\]*[A-Za-z0-9+/=]{16,}[ \t"\\]*)+)'
        ),
    ),
    ("stripe_secret_key", re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9_-]{10,}")),
    ("stripe_webhook_secret", re.compile(r"\bwhsec_[A-Za-z0-9_-]{10,}")),
    ("symon_internal_token", re.compile(r"\bsymon_int_[A-Za-z0-9_-]{12,}")),
    ("google_oauth_token", re.compile(r"\bya29\.[A-Za-z0-9_-]{20,}")),
    ("google_api_key", re.compile(r"\bAIza[A-Za-z0-9_-]{20,}")),
    ("github_token", re.compile(r"\bgh[psou]_[A-Za-z0-9]{20,}")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}")),
)


def decode_pb(buf: bytes, depth: int = 0) -> list[tuple[int, str, Any]] | None:
    """Decode raw protobuf wire bytes into nested (field_num, kind, value) tuples."""
    i = 0
    n = len(buf)
    out: list[tuple[int, str, Any]] = []
    while i < n:
        tag = 0
        shift = 0
        while i < n:
            b = buf[i]
            i += 1
            tag |= (b & 0x7F) << shift
            if not (b & 0x80):
                break
            shift += 7
            if shift > 63:
                return None
        else:
            return None
        fn, wt = tag >> 3, tag & 7
        if fn == 0:
            return None
        if wt == 0:
            val = 0
            shift = 0
            while i < n:
                b = buf[i]
                i += 1
                val |= (b & 0x7F) << shift
                if not (b & 0x80):
                    break
                shift += 7
                if shift > 63:
                    return None
            else:
                return None
            out.append((fn, "v", val))
        elif wt == 1:
            if i + 8 > n:
                return None
            out.append((fn, "i64", int.from_bytes(buf[i : i + 8], "little")))
            i += 8
        elif wt == 2:
            ln = 0
            shift = 0
            while i < n:
                b = buf[i]
                i += 1
                ln |= (b & 0x7F) << shift
                if not (b & 0x80):
                    break
                shift += 7
                if shift > 35:
                    return None
            else:
                return None
            if ln < 0 or i + ln > n:
                return None
            sub = buf[i : i + ln]
            i += ln
            nested = decode_pb(sub, depth + 1) if depth < 6 and ln > 2 else None
            txt: str | None = None
            try:
                cand = sub.decode("utf-8")
                if cand and all((ch >= " " or ch in "\n\r\t") for ch in cand):
                    txt = cand
            except UnicodeDecodeError:
                pass
            if txt is not None and (nested is None or not any(k[1] in ("s", "m") for k in nested)):
                out.append((fn, "s", txt))
            elif nested:
                out.append((fn, "m", nested))
            elif txt is not None:
                out.append((fn, "s", txt))
            else:
                out.append((fn, "b", len(sub)))
        elif wt == 5:
            if i + 4 > n:
                return None
            out.append((fn, "i32", int.from_bytes(buf[i : i + 4], "little")))
            i += 4
        else:
            return None
    return out


def _first_field(fields: list[tuple[int, str, Any]] | None, num: int, kind: str | None = None) -> Any:
    if not fields:
        return None
    for fn, tp, val in fields:
        if fn == num and (kind is None or tp == kind):
            return val
    return None


def _all_fields(fields: list[tuple[int, str, Any]] | None, num: int, kind: str | None = None) -> list[Any]:
    if not fields:
        return []
    return [val for fn, tp, val in fields if fn == num and (kind is None or tp == kind)]


def _collect_strings(fields: list[tuple[int, str, Any]] | None, out: list[str] | None = None) -> list[str]:
    acc = out if out is not None else []
    if not fields:
        return acc
    for _fn, tp, val in fields:
        if tp == "s":
            acc.append(val)
        elif tp == "m":
            _collect_strings(val, acc)
    return acc


def _format_utc(sec: int) -> str:
    if sec <= 0:
        return ""
    return dt.datetime.fromtimestamp(sec, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_ts_meta(meta_fields: list[tuple[int, str, Any]] | None) -> dict[str, Any]:
    info: dict[str, Any] = {
        "created_at": "",
        "origin_cid": "",
        "model": "",
        "input_tokens": None,
        "output_tokens": None,
        "cache_read_tokens": None,
        "meta_tool_call": None,
    }
    if not meta_fields:
        return info
    ts_msg = _first_field(meta_fields, 1, "m")
    if ts_msg:
        sec = _first_field(ts_msg, 1, "v") or 0
        info["created_at"] = _format_utc(int(sec))
    origin_msg = _first_field(meta_fields, 20, "m")
    if origin_msg:
        ocid = _first_field(origin_msg, 4, "s")
        if ocid:
            info["origin_cid"] = ocid
    tok_msg = _first_field(meta_fields, 9, "m")
    if tok_msg:
        inp = _first_field(tok_msg, 2, "v")
        out_t = _first_field(tok_msg, 3, "v")
        cache_t = _first_field(tok_msg, 5, "v")
        if inp is not None:
            info["input_tokens"] = int(inp)
        if out_t is not None:
            info["output_tokens"] = int(out_t)
        if cache_t is not None:
            info["cache_read_tokens"] = int(cache_t)
    tc_msg = _first_field(meta_fields, 4, "m")
    if tc_msg:
        name = _first_field(tc_msg, 2, "s")
        raw_args = _first_field(tc_msg, 3, "s")
        if name:
            args_val: Any = raw_args
            if isinstance(raw_args, str):
                try:
                    args_val = json.loads(raw_args)
                except json.JSONDecodeError:
                    pass
            info["meta_tool_call"] = {"name": name, "args": args_val}
    return info


def decode_db_step(
    idx: int,
    step_type: int,
    status_int: int,
    meta_blob: bytes | None,
    err_blob: bytes | None,
    payload_blob: bytes | None,
) -> tuple[dict[str, Any], str]:
    """Decode one SQLite `steps` row into a canonical step record + origin conversation ID."""
    source, type_name = STEP_TYPE_NAMES.get(step_type, ("SYSTEM", f"STEP_TYPE_{step_type}"))
    status_name = STATUS_NAMES.get(status_int, f"STATUS_{status_int}")

    meta_fields = decode_pb(meta_blob) if meta_blob else None
    meta_info = _parse_ts_meta(meta_fields)
    pay_fields = decode_pb(payload_blob) if payload_blob else None
    if not meta_info["created_at"] and pay_fields:
        sub_meta = _first_field(pay_fields, 5, "m")
        if sub_meta:
            sub_info = _parse_ts_meta(sub_meta)
            for key in ("created_at", "origin_cid", "input_tokens", "output_tokens", "cache_read_tokens", "meta_tool_call"):
                if not meta_info[key] and sub_info[key] is not None:
                    meta_info[key] = sub_info[key]

    rec: dict[str, Any] = {
        "step_index": idx,
        "source": source,
        "type": type_name,
        "status": status_name,
        "created_at": meta_info["created_at"],
    }

    if step_type == 14:  # USER_INPUT
        m19 = _first_field(pay_fields, 19, "m")
        content = _first_field(m19, 2, "s") or ""
        if not content and m19:
            parts = _all_fields(m19, 3, "m")
            texts = [t for p in parts for t in [_first_field(p, 1, "s")] if t]
            content = "\n".join(texts)
        if not content and pay_fields:
            non_meta = [item for item in pay_fields if item[0] != 5]
            content = "\n".join(_collect_strings(non_meta))
        rec["content"] = content
        # Capture any local attachment references cleanly without binary dumps
        media_refs: list[dict[str, str]] = []
        if m19:
            for item_msg in _all_fields(m19, 3, "m"):
                for sub_msg in _all_fields(item_msg, 2, "m"):
                    mime = _first_field(sub_msg, 1, "s")
                    uri = _first_field(sub_msg, 5, "s") or _first_field(sub_msg, 4, "s")
                    if mime or uri:
                        media_refs.append({"mime_type": str(mime or ""), "uri": str(uri or "")})
        if media_refs:
            rec["media"] = media_refs

    elif step_type == 15:  # PLANNER_RESPONSE
        for key in ("input_tokens", "cache_read_tokens", "output_tokens"):
            if meta_info[key] is not None:
                rec[key] = meta_info[key]
        m20 = _first_field(pay_fields, 20, "m")
        if m20:
            thinking = _first_field(m20, 3, "s") or ""
            resp = _first_field(m20, 8, "s") or _first_field(m20, 1, "s") or ""
            if thinking:
                rec["thinking"] = thinking
            if resp:
                rec["content"] = resp
            tcs = []
            for tc_msg in _all_fields(m20, 7, "m"):
                t_name = _first_field(tc_msg, 2, "s") or ""
                raw_args = _first_field(tc_msg, 3, "s")
                parsed_args: Any = raw_args
                if isinstance(raw_args, str):
                    try:
                        parsed_args = json.loads(raw_args)
                    except json.JSONDecodeError:
                        pass
                if t_name:
                    tcs.append({"name": t_name, "args": parsed_args if parsed_args is not None else {}})
            if tcs:
                rec["tool_calls"] = tcs

    elif step_type == 132:  # GENERIC tool execution record
        if meta_info["meta_tool_call"]:
            rec["tool_call_meta"] = meta_info["meta_tool_call"]
        m140 = _first_field(pay_fields, 140, "m")
        content = ""
        if m140:
            f2 = _first_field(m140, 2, "m")
            if f2:
                content = _first_field(f2, 1, "s") or "\n".join(_collect_strings(f2))
            if not content:
                texts = []
                for sf, stp, sv in m140:
                    if sf != 1:
                        if stp == "s":
                            texts.append(sv)
                        elif stp == "m":
                            texts.extend(_collect_strings(sv))
                content = "\n".join(texts)
        if not content and pay_fields:
            non_meta = [item for item in pay_fields if item[0] != 5]
            content = "\n".join(_collect_strings(non_meta))
        rec["content"] = content

    elif step_type == 101:  # SYSTEM_MESSAGE
        m114 = _first_field(pay_fields, 114, "m")
        content = ""
        if m114:
            content = _first_field(m114, 1, "s") or ""
            if not content:
                content = "\n".join(_collect_strings(m114))
        elif pay_fields:
            content = "\n".join(_collect_strings([item for item in pay_fields if item[0] != 5]))
        rec["content"] = content

    elif step_type == 23:  # CHECKPOINT
        for key in ("input_tokens", "cache_read_tokens", "output_tokens"):
            if meta_info[key] is not None:
                rec[key] = meta_info[key]
        m30 = _first_field(pay_fields, 30, "m")
        content = _first_field(m30, 5, "s") if m30 else ""
        if not content and m30:
            content = "\n".join(_collect_strings(m30))
        rec["content"] = content

    elif step_type == 17:  # ERROR_MESSAGE
        m24 = _first_field(pay_fields, 24, "m")
        err_txt = ""
        if m24:
            m3 = _first_field(m24, 3, "m")
            if m3:
                err_txt = _first_field(m3, 2, "s") or "\n".join(_collect_strings(m3))
            if not err_txt:
                err_txt = "\n".join(_collect_strings(m24))
        rec["error"] = err_txt

    if err_blob and not rec.get("error"):
        err_fields = decode_pb(err_blob)
        err_strs = _collect_strings(err_fields)
        if err_strs:
            rec["error"] = "\n".join(err_strs)

    return rec, meta_info["origin_cid"]


def redact_secrets(text: str) -> tuple[str, int]:
    """Redact credentials, private keys, and tokens without removing regular content."""
    if not text:
        return text, 0
    total = 0
    out = text
    for label, pattern in SECRET_RULES:
        out, n = pattern.subn(f"[REDACTED_CREDENTIAL:{label}]", out)
        total += n
    return out, total


def _redact_obj(val: Any) -> tuple[Any, int]:
    if isinstance(val, str):
        return redact_secrets(val)
    if isinstance(val, list):
        total = 0
        res = []
        for item in val:
            cleaned, n = _redact_obj(item)
            total += n
            res.append(cleaned)
        return res, total
    if isinstance(val, dict):
        total = 0
        res = {}
        for k, v in val.items():
            cleaned, n = _redact_obj(v)
            total += n
            res[k] = cleaned
        return res, total
    return val, 0


def _fence_for(text: str) -> str:
    """Return a backtick fence strictly longer than any run inside text."""
    max_run = 2
    cur = 0
    for ch in text:
        if ch == "`":
            cur += 1
            if cur > max_run:
                max_run = cur
        else:
            cur = 0
    return "`" * (max_run + 1)


def _open_ro_sqlite(db_path: Path, tmp_root: Path) -> sqlite3.Connection:
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=3.0)
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
        return conn
    except sqlite3.Error:
        stage_dir = tmp_root / db_path.stem
        stage_dir.mkdir(parents=True, exist_ok=True)
        dst = stage_dir / db_path.name
        shutil.copy2(db_path, dst)
        for suffix in ("-wal", "-shm"):
            side = Path(str(db_path) + suffix)
            if side.is_file():
                shutil.copy2(side, Path(str(dst) + suffix))
        return sqlite3.connect(f"file:{dst}?mode=ro", uri=True)


@dataclass
class SessionRecord:
    session_id: str
    store: str
    title: str = ""
    parent_id: str = ""
    root_origin_id: str = ""
    workspaces: list[str] = field(default_factory=list)
    source_app: str = ""
    agent_name: str = ""
    steps: list[dict[str, Any]] = field(default_factory=list)
    db_step_count: int = 0
    tx_step_count: int = 0
    started_at: str = ""
    ended_at: str = ""
    fork_from_session_id: str = ""
    fork_skipped_prefix_steps: int = 0
    is_exact_duplicate_of: str = ""
    dedup_sigs: list[str] = field(default_factory=list)
    exported_steps: list[dict[str, Any]] = field(default_factory=list)
    unique_started_at: str = ""
    unique_ended_at: str = ""
    redactions: int = 0
    output_files: list[str] = field(default_factory=list)


def _load_summaries(roots: list[tuple[str, Path]], tmp_root: Path) -> dict[str, dict[str, Any]]:
    summaries: dict[str, dict[str, Any]] = {}
    for store_name, root in roots:
        sdb = root / "conversation_summaries.db"
        if not sdb.is_file():
            continue
        conn = _open_ro_sqlite(sdb, tmp_root)
        try:
            rows = conn.execute(
                "SELECT conversation_id, title, step_count, last_modified_time, "
                "workspace_uris, source, agent_name, parent_conversation_id "
                "FROM conversation_summaries"
            ).fetchall()
        finally:
            conn.close()
        for cid, title, sc, mtime, ws_raw, src, agent_name, parent in rows:
            try:
                ws = json.loads(ws_raw) if ws_raw else []
                if not isinstance(ws, list):
                    ws = [str(ws)]
            except json.JSONDecodeError:
                ws = [ws_raw] if ws_raw else []
            prev = summaries.get(cid)
            if prev is None or int(sc or 0) > prev.get("step_count", -1):
                summaries[cid] = {
                    "title": str(title or ""),
                    "step_count": int(sc or 0),
                    "last_modified_time": str(mtime or ""),
                    "workspaces": [str(x) for x in ws],
                    "source": str(src or ""),
                    "agent_name": str(agent_name or ""),
                    "parent_id": str(parent or ""),
                    "store": store_name,
                }
    return summaries


def load_all_sessions(gemini_dir: Path | None = None) -> tuple[list[SessionRecord], list[str]]:
    """Collect and reconstruct every conversation across Antigravity IDE and CLI stores."""
    base = gemini_dir or (Path.home() / ".gemini")
    roots: list[tuple[str, Path]] = []
    for store_name in ("antigravity", "antigravity-cli"):
        cand = base / store_name
        if cand.is_dir():
            roots.append((store_name, cand))

    with tempfile.TemporaryDirectory(prefix="agy-export-") as tmp_str:
        tmp_root = Path(tmp_str)
        summaries = _load_summaries(roots, tmp_root)

        db_map: dict[str, tuple[str, Path]] = {}
        tx_map: dict[str, tuple[str, Path]] = {}
        for store_name, root in roots:
            conv_dir = root / "conversations"
            if conv_dir.is_dir():
                for dbp in sorted(conv_dir.glob("*.db")):
                    if dbp.stem not in db_map:
                        db_map[dbp.stem] = (store_name, dbp)
            brain_dir = root / "brain"
            if brain_dir.is_dir():
                for bdir in sorted(brain_dir.iterdir()):
                    if not bdir.is_dir():
                        continue
                    tf = bdir / ".system_generated" / "logs" / "transcript_full.jsonl"
                    ts = bdir / ".system_generated" / "logs" / "transcript.jsonl"
                    chosen = tf if tf.is_file() else (ts if ts.is_file() else None)
                    if chosen is not None and bdir.name not in tx_map:
                        tx_map[bdir.name] = (store_name, chosen)

        all_ids = sorted(set(db_map) | set(tx_map))
        sessions: list[SessionRecord] = []
        empty_ids: list[str] = []

        for cid in all_ids:
            meta = summaries.get(cid, {})
            tx_by_idx: dict[int, dict[str, Any]] = {}
            store_name = db_map[cid][0] if cid in db_map else (tx_map[cid][0] if cid in tx_map else meta.get("store", "antigravity"))

            if cid in tx_map:
                _tx_store, tx_path = tx_map[cid]
                with tx_path.open("r", encoding="utf-8", errors="replace") as f:
                    for raw_line in f:
                        line = raw_line.strip()
                        if not line:
                            continue
                        try:
                            obj = json.loads(line)
                            sidx = int(obj.get("step_index", len(tx_by_idx)))
                            tx_by_idx[sidx] = obj
                        except (json.JSONDecodeError, TypeError, ValueError):
                            continue

            merged_steps: list[dict[str, Any]] = []
            dedup_sigs: list[str] = []
            origin_cid = ""
            db_count = 0

            if cid in db_map:
                _db_store, db_path = db_map[cid]
                conn = _open_ro_sqlite(db_path, tmp_root)
                try:
                    rows = conn.execute(
                        "SELECT idx, step_type, status, metadata, error_details, step_payload "
                        "FROM steps ORDER BY idx ASC"
                    ).fetchall()
                finally:
                    conn.close()
                db_count = len(rows)
                for idx, st, status_int, m_blob, e_blob, p_blob in rows:
                    decoded, step_origin = decode_db_step(idx, st, status_int, m_blob, e_blob, p_blob)
                    if idx == 0 and step_origin:
                        origin_cid = step_origin
                    sig = _step_signature(decoded)
                    if idx in tx_by_idx:
                        rec = dict(tx_by_idx[idx])
                        if not rec.get("created_at") and decoded.get("created_at"):
                            rec["created_at"] = decoded["created_at"]
                        if decoded.get("tool_call_meta") and "tool_call_meta" not in rec:
                            rec["tool_call_meta"] = decoded["tool_call_meta"]
                    else:
                        rec = decoded
                    merged_steps.append(rec)
                    dedup_sigs.append(sig)

            # Include any transcript steps beyond max DB index (e.g., active stream turn)
            seen_idxs = {int(s.get("step_index", -1)) for s in merged_steps}
            extra_rows = []
            for sidx in sorted(tx_by_idx):
                if sidx not in seen_idxs:
                    rec = dict(tx_by_idx[sidx])
                    extra_rows.append((rec, _step_signature(rec)))
            if extra_rows:
                combined = sorted(zip(merged_steps, dedup_sigs), key=lambda pair: int(pair[0].get("step_index", 0))) + extra_rows
                combined.sort(key=lambda pair: int(pair[0].get("step_index", 0)))
                merged_steps = [pair[0] for pair in combined]
                dedup_sigs = [pair[1] for pair in combined]

            if not merged_steps:
                empty_ids.append(cid)
                continue

            ts_list = [str(s.get("created_at") or "") for s in merged_steps if s.get("created_at")]
            sessions.append(
                SessionRecord(
                    session_id=cid,
                    store=store_name,
                    title=meta.get("title", ""),
                    parent_id=meta.get("parent_id", ""),
                    root_origin_id=origin_cid or cid,
                    workspaces=meta.get("workspaces", []),
                    source_app=meta.get("source", ""),
                    agent_name=meta.get("agent_name", ""),
                    steps=merged_steps,
                    db_step_count=db_count,
                    tx_step_count=len(tx_by_idx),
                    started_at=ts_list[0] if ts_list else "",
                    ended_at=ts_list[-1] if ts_list else "",
                    dedup_sigs=dedup_sigs,
                )
            )
    return sessions, empty_ids


def _step_signature(step: dict[str, Any]) -> str:
    payload = {
        "type": step.get("type", ""),
        "source": step.get("source", ""),
        "created_at": str(step.get("created_at") or "")[:19],
        "content": step.get("content", ""),
        "thinking": step.get("thinking", ""),
        "tool_calls": step.get("tool_calls", []),
        "error": step.get("error", ""),
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8", errors="replace")
    return hashlib.sha1(raw).hexdigest()


def deduplicate_and_order(sessions: list[SessionRecord]) -> list[SessionRecord]:
    """Deduplicate identical inherited fork prefixes via longest-prefix matching and order chronologically."""
    sig_cache: dict[str, list[str]] = {
        s.session_id: (s.dedup_sigs if len(s.dedup_sigs) == len(s.steps) else [_step_signature(st) for st in s.steps])
        for s in sessions
    }

    # Process primary roots (`session_id == root_origin_id`) and longer sessions first
    # so forks deduplicate against both the primary trunk and longer sibling snapshots.
    build_order = sorted(
        sessions,
        key=lambda s: (
            s.started_at or "9999",
            0 if s.session_id == s.root_origin_id else 1,
            -len(s.steps),
            s.session_id,
        ),
    )

    processed: list[SessionRecord] = []
    for sess in build_order:
        s_sigs = sig_cache[sess.session_id]
        best_parent: SessionRecord | None = None
        best_prefix = 0
        if s_sigs:
            step0_sig = s_sigs[0]
            for prev in processed:
                p_sigs = sig_cache[prev.session_id]
                if not p_sigs or p_sigs[0] != step0_sig:
                    continue
                limit = min(len(s_sigs), len(p_sigs))
                k = 0
                while k < limit and s_sigs[k] == p_sigs[k]:
                    k += 1
                if k > best_prefix:
                    best_prefix = k
                    best_parent = prev

        if best_parent is not None and best_prefix == len(s_sigs):
            sess.fork_from_session_id = best_parent.session_id
            sess.fork_skipped_prefix_steps = best_prefix
            sess.is_exact_duplicate_of = best_parent.session_id
            sess.exported_steps = []
        elif best_parent is not None and best_prefix > 0:
            sess.fork_from_session_id = best_parent.session_id
            sess.fork_skipped_prefix_steps = best_prefix
            sess.exported_steps = list(sess.steps[best_prefix:])
        else:
            sess.exported_steps = list(sess.steps)

        if sess.exported_steps:
            u_ts = [str(st.get("created_at") or "") for st in sess.exported_steps if st.get("created_at")]
            sess.unique_started_at = u_ts[0] if u_ts else sess.started_at
            sess.unique_ended_at = u_ts[-1] if u_ts else sess.ended_at
        else:
            sess.unique_started_at = sess.started_at
            sess.unique_ended_at = sess.ended_at

        processed.append(sess)

    processed.sort(key=lambda s: (s.unique_started_at or s.started_at or "9999", s.started_at or "9999", s.session_id))
    return processed


def _slugify(text: str, limit: int = 36) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", (text or "").strip()).strip("-").lower()
    return cleaned[:limit] or "session"


def _format_step_markdown(step: dict[str, Any]) -> tuple[str, int]:
    """Render one step into lossless Markdown and scrub credentials."""
    redactions = 0
    sidx = step.get("step_index", "?")
    stp = str(step.get("type") or "UNKNOWN")
    src = str(step.get("source") or "")
    status = str(step.get("status") or "")
    ts = str(step.get("created_at") or "unknown-time")

    lines: list[str] = [f"## Step {sidx} | {ts} | {stp} ({src}) [{status}]"]
    meta_bits: list[str] = []
    if step.get("model"):
        meta_bits.append(f"model={step['model']}")
    toks = []
    for k, label in (("input_tokens", "in"), ("cache_read_tokens", "cache"), ("output_tokens", "out")):
        if step.get(k) is not None:
            toks.append(f"{label}={step[k]}")
    if toks:
        meta_bits.append("tokens(" + ", ".join(toks) + ")")
    if step.get("exit_code") is not None:
        meta_bits.append(f"exit_code={step['exit_code']}")
    if meta_bits:
        lines.append("`" + " | ".join(meta_bits) + "`")
    lines.append("")

    if step.get("thinking"):
        th, n = redact_secrets(str(step["thinking"]))
        redactions += n
        fence = _fence_for(th)
        lines.extend(["### Thinking / Decisions", f"{fence}text", th.rstrip(), fence, ""])

    if step.get("content"):
        body, n = redact_secrets(str(step["content"]))
        redactions += n
        if stp in ("GENERIC", "SYSTEM_MESSAGE", "CHECKPOINT"):
            fence = _fence_for(body)
            label = "Tool / Execution Output" if stp == "GENERIC" else ("Compaction Checkpoint Summary" if stp == "CHECKPOINT" else "System Message")
            lines.extend([f"### {label}", f"{fence}text", body.rstrip(), fence, ""])
        else:
            lines.extend([body.rstrip(), ""])

    if step.get("media"):
        cleaned_media, n = _redact_obj(step["media"])
        redactions += n
        m_json = json.dumps(cleaned_media, indent=2, ensure_ascii=False)
        fence = _fence_for(m_json)
        lines.extend(["### Attachments (Metadata Only)", f"{fence}json", m_json, fence, ""])

    if step.get("tool_calls"):
        cleaned_tcs, n = _redact_obj(step["tool_calls"])
        redactions += n
        lines.append("### Tool Calls")
        for tc in cleaned_tcs:
            tname = tc.get("name", "unknown_tool")
            targs = tc.get("args", {})
            args_str = json.dumps(targs, indent=2, ensure_ascii=False) if not isinstance(targs, str) else targs
            fence = _fence_for(args_str)
            lines.extend([f"- **`{tname}`**", f"{fence}json", args_str, fence, ""])
    elif step.get("tool_call_meta"):
        cleaned_tm, n = _redact_obj(step["tool_call_meta"])
        redactions += n
        args_str = json.dumps(cleaned_tm, indent=2, ensure_ascii=False)
        fence = _fence_for(args_str)
        lines.extend(["### Tool Metadata", f"{fence}json", args_str, fence, ""])

    if step.get("error"):
        err_txt, n = redact_secrets(str(step["error"]))
        redactions += n
        fence = _fence_for(err_txt)
        lines.extend(["### Error", f"{fence}text", err_txt.rstrip(), fence, ""])

    lines.append("---")
    lines.append("")
    return "\n".join(lines), redactions


def _session_header(
    seq: int,
    sess: SessionRecord,
    part_num: int | None = None,
    total_parts: int | None = None,
    step_start: Any = None,
    step_end: Any = None,
) -> str:
    title_disp = sess.title or sess.session_id
    part_suffix = f" (Part {part_num}/{total_parts})" if part_num and total_parts else ""
    lines = [
        f"# Session {seq:03d}: {title_disp}{part_suffix}",
        "",
        f"- **Session ID:** `{sess.session_id}`",
        f"- **Chronological Order:** `{seq:03d}`",
        f"- **Store:** `{sess.store}`",
        f"- **Started (UTC):** `{sess.unique_started_at or sess.started_at}`",
        f"- **Ended (UTC):** `{sess.unique_ended_at or sess.ended_at}`",
    ]
    if sess.parent_id:
        lines.append(f"- **Parent Subagent Session:** `{sess.parent_id}`")
    if sess.workspaces:
        lines.append(f"- **Workspaces:** {', '.join(f'`{w}`' for w in sess.workspaces)}")
    if sess.fork_from_session_id:
        lines.append(
            f"- **Fork Note:** Branched from `{sess.fork_from_session_id}`; identical steps `0..{sess.fork_skipped_prefix_steps - 1}` omitted here to prevent duplication and preserved verbatim in the primary session file."
        )
    if part_num and total_parts:
        lines.append(f"- **Chunk Coverage:** Part `{part_num}` of `{total_parts}` (steps `{step_start}` to `{step_end}`)")
    else:
        lines.append(f"- **Exported Steps:** `{len(sess.exported_steps)}` (DB total: `{sess.db_step_count}`)")
    lines.extend(["", "---", ""])
    return "\n".join(lines)


def write_export(
    sessions: list[SessionRecord],
    empty_ids: list[str],
    out_dir: Path,
    zip_path: Path | None = None,
    max_part_bytes: int = DEFAULT_MAX_PART_BYTES,
) -> dict[str, Any]:
    """Render sessions into numbered `< 10 MB` Markdown files, index, manifest, and optional zip."""
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    active_sessions = [s for s in sessions if s.exported_steps]
    duplicate_sessions = [s for s in sessions if not s.exported_steps and s.is_exact_duplicate_of]

    total_bytes = 0
    total_files = 0
    total_redactions = 0
    manifest_files: list[dict[str, Any]] = []

    for seq, sess in enumerate(active_sessions, 1):
        rendered_blocks: list[tuple[Any, bytes]] = []
        for st in sess.exported_steps:
            md_txt, red_n = _format_step_markdown(st)
            sess.redactions += red_n
            total_redactions += red_n
            rendered_blocks.append((st.get("step_index", "?"), md_txt.encode("utf-8")))

        # Reserve header budget (~1 KB) when packing sequential chunks
        chunk_budget = max(256, max_part_bytes - 1024)
        parts: list[list[tuple[Any, bytes]]] = []
        cur: list[tuple[Any, bytes]] = []
        cur_sz = 0
        for sidx, blk in rendered_blocks:
            if cur and cur_sz + len(blk) > chunk_budget:
                parts.append(cur)
                cur = [(sidx, blk)]
                cur_sz = len(blk)
            else:
                cur.append((sidx, blk))
                cur_sz += len(blk)
        if cur:
            parts.append(cur)

        ts_tag = (sess.unique_started_at or sess.started_at or "unknown").replace(":", "").replace("-", "").replace("T", "-")[:15]
        slug = _slugify(sess.title or (sess.parent_id and f"subagent-{sess.session_id[:8]}") or sess.session_id[:8])
        total_parts = len(parts)
        for p_idx, chunk in enumerate(parts, 1):
            step_start = chunk[0][0]
            step_end = chunk[-1][0]
            if total_parts == 1:
                fname = f"{seq:03d}_{ts_tag}_{sess.session_id[:8]}_{slug}.md"
                hdr = _session_header(seq, sess)
            else:
                fname = f"{seq:03d}_{ts_tag}_{sess.session_id[:8]}_{slug}_part-{p_idx:02d}-of-{total_parts:02d}.md"
                hdr = _session_header(seq, sess, p_idx, total_parts, step_start, step_end)
            payload_bytes = hdr.encode("utf-8") + b"".join(blk for _, blk in chunk)
            fpath = out_dir / fname
            fpath.write_bytes(payload_bytes)
            sess.output_files.append(fname)
            total_bytes += len(payload_bytes)
            total_files += 1
            manifest_files.append(
                {
                    "seq": seq,
                    "part": p_idx,
                    "total_parts": total_parts,
                    "file": fname,
                    "session_id": sess.session_id,
                    "parent_id": sess.parent_id,
                    "fork_from_session_id": sess.fork_from_session_id,
                    "fork_skipped_prefix_steps": sess.fork_skipped_prefix_steps,
                    "store": sess.store,
                    "title": sess.title,
                    "started_at": sess.unique_started_at or sess.started_at,
                    "ended_at": sess.unique_ended_at or sess.ended_at,
                    "step_start": step_start,
                    "step_end": step_end,
                    "step_count": len(chunk),
                    "bytes": len(payload_bytes),
                    "sha256": hashlib.sha256(payload_bytes).hexdigest(),
                }
            )

    # Write 000_SESSION_INDEX.md
    idx_lines = [
        "# Antigravity Complete Session History — ChatGPT Export Index",
        "",
        f"- **Generated (UTC):** `{dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}`",
        f"- **Unique Non-Empty Sessions Exported:** `{len(active_sessions)}` (across `{total_files}` Markdown files, all `< {max_part_bytes / 1e6:.1f} MB`)",
        f"- **Exact-Duplicate Cloned DBs Consolidated:** `{len(duplicate_sessions)}`",
        f"- **Empty (0-step) Sessions Skipped:** `{len(empty_ids)}`",
        f"- **Total Export Size (Uncompressed Markdown):** `{total_bytes / 1e6:.2f} MB` (`{total_bytes:,} bytes`)",
        f"- **Credentials / Tokens Redacted:** `{total_redactions}`",
        "",
        "## Chronological Session & File Map",
        "",
        "| Order | Session ID | Title / Role | Store | Window (UTC) | Unique Steps | Prefix Skipped | Files | Total Size |",
        "| :---: | :--- | :--- | :--- | :--- | :---: | :---: | :--- | ---: |",
    ]
    for seq, sess in enumerate(active_sessions, 1):
        sess_bytes = sum((out_dir / fn).stat().st_size for fn in sess.output_files)
        title_cell = (sess.title or (f"Subagent of {sess.parent_id[:8]}" if sess.parent_id else sess.session_id[:8])).replace("|", "/")
        win = f"{sess.unique_started_at or sess.started_at} .. {sess.unique_ended_at or sess.ended_at}"
        if len(sess.output_files) == 1:
            files_cell = f"`{sess.output_files[0]}`"
        else:
            files_cell = f"`{sess.output_files[0]}` .. `{sess.output_files[-1]}` ({len(sess.output_files)} parts)"
        skip_cell = f"0..{sess.fork_skipped_prefix_steps - 1} (in `{sess.fork_from_session_id[:8]}`)" if sess.fork_skipped_prefix_steps else "—"
        idx_lines.append(
            f"| {seq:03d} | `{sess.session_id}` | {title_cell} | `{sess.store}` | `{win}` | {len(sess.exported_steps)} | {skip_cell} | {files_cell} | {sess_bytes / 1e6:.2f} MB |"
        )

    if duplicate_sessions:
        idx_lines.extend(
            [
                "",
                "## Exact-Duplicate Cloned Sessions (0 Unique Steps Beyond Canonical Session)",
                "",
                "| Cloned Session ID | Store | Identical Canonical Session ID | Steps | Window (UTC) |",
                "| :--- | :--- | :--- | :---: | :--- |",
            ]
        )
        for sess in duplicate_sessions:
            idx_lines.append(
                f"| `{sess.session_id}` | `{sess.store}` | `{sess.is_exact_duplicate_of}` | {len(sess.steps)} | `{sess.started_at} .. {sess.ended_at}` |"
            )

    if empty_ids:
        idx_lines.extend(["", f"## Empty Sessions (0 Steps): {', '.join(f'`{c}`' for c in empty_ids)}", ""])

    idx_path = out_dir / "000_SESSION_INDEX.md"
    idx_bytes = "\n".join(idx_lines).encode("utf-8")
    idx_path.write_bytes(idx_bytes)

    manifest = {
        "schema": 1,
        "generated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "max_part_bytes": max_part_bytes,
        "exported_session_count": len(active_sessions),
        "markdown_file_count": total_files,
        "total_markdown_bytes": total_bytes + len(idx_bytes),
        "redactions": total_redactions,
        "exact_duplicates": [
            {"session_id": s.session_id, "store": s.store, "duplicate_of": s.is_exact_duplicate_of, "steps": len(s.steps)}
            for s in duplicate_sessions
        ],
        "empty_sessions": empty_ids,
        "files": manifest_files,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if zip_path is not None:
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for item in sorted(out_dir.iterdir()):
                if item.is_file():
                    zf.write(item, arcname=f"{out_dir.name}/{item.name}")
        manifest["zip_path"] = str(zip_path)
        manifest["zip_bytes"] = zip_path.stat().st_size

    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description="Export Antigravity session history to <10MB ChatGPT Markdown files.")
    default_stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    ap.add_argument("--gemini-dir", type=Path, default=Path.home() / ".gemini", help="Root .gemini directory.")
    ap.add_argument(
        "--out-dir",
        type=Path,
        default=Path.home() / "Downloads" / f"agy-chatgpt-export-{default_stamp}",
        help="Destination folder for Markdown export.",
    )
    ap.add_argument(
        "--zip-path",
        type=str,
        default=str(Path.home() / "Downloads" / f"agy-chatgpt-export-{default_stamp}.zip"),
        help="Optional portable zip archive path (pass empty string to skip zip).",
    )
    ap.add_argument("--max-part-bytes", type=int, default=DEFAULT_MAX_PART_BYTES, help="Max bytes per Markdown chunk (<10MB).")
    args = ap.parse_args()

    sessions, empty_ids = load_all_sessions(args.gemini_dir)
    ordered = deduplicate_and_order(sessions)
    zpath = Path(args.zip_path.strip()) if args.zip_path and args.zip_path.strip() else None
    manifest = write_export(ordered, empty_ids, args.out_dir, zip_path=zpath, max_part_bytes=args.max_part_bytes)
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
