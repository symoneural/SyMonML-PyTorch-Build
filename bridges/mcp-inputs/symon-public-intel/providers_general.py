"""
bridges/mcp-inputs/symon-public-intel/providers_general.py
============================================================
General intelligence keyless public adapters:
  - Wikipedia / Wikidata / Wiktionary
  - Internet Archive & Open Library
  - RSS / Atom news & engineering feeds
  - SSRF-safe public HTML & PDF text extraction (`pdftotext` + `BeautifulSoup`)
  - Federal Register public government records
  - SearXNG (optional self-hosted SEARXNG_URL) / DuckDuckGo keyless public search
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any

from common import (
    html_to_clean_text,
    safe_fetch_bytes,
    safe_fetch_json,
    sanitize_text,
    utc_now_iso,
)


def wiki_lookup(query: str, source: str = "all", lang: str = "en") -> dict[str, Any]:
    q = (query or "").strip()
    if not q:
        raise ValueError("query is required")
    lang_code = re_sub_lang(lang)
    src = (source or "all").strip().lower()
    out: dict[str, Any] = {
        "query": q,
        "retrieved_at_utc": utc_now_iso(),
        "license": "CC BY-SA 4.0 / CC0 (Wikidata)",
        "citations": [],
    }

    if src in ("all", "wikipedia"):
        url = (
            f"https://{lang_code}.wikipedia.org/w/api.php?"
            + urllib.parse.urlencode(
                {
                    "action": "query",
                    "list": "search",
                    "srsearch": q,
                    "format": "json",
                    "srlimit": 3,
                }
            )
        )
        data, _ = safe_fetch_json(url, timeout=10.0)
        hits = []
        top_title = ""
        for item in (data.get("query") or {}).get("search", []):
            title = str(item.get("title") or "")
            if not top_title and title:
                top_title = title
            page_url = f"https://{lang_code}.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
            hits.append(
                {
                    "title": title,
                    "snippet": sanitize_text(html_to_clean_text(str(item.get("snippet") or ""))[1], 320),
                    "url": page_url,
                }
            )
            out["citations"].append(page_url)
        out["wikipedia_hits"] = hits
        if top_title:
            sum_url = f"https://{lang_code}.wikipedia.org/api/rest_v1/page/summary/{urllib.parse.quote(top_title.replace(' ', '_'))}"
            try:
                sdata, final_u = safe_fetch_json(sum_url, timeout=10.0)
                out["wikipedia_summary"] = {
                    "title": sdata.get("title"),
                    "description": sdata.get("description"),
                    "extract": sanitize_text(str(sdata.get("extract") or ""), 1400),
                    "url": (sdata.get("content_urls") or {}).get("desktop", {}).get("page") or final_u,
                }
            except Exception:
                pass

    if src in ("all", "wikidata"):
        wd_url = "https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode(
            {"action": "wbsearchentities", "search": q, "language": lang_code, "format": "json", "limit": 3}
        )
        try:
            wd, _ = safe_fetch_json(wd_url, timeout=10.0)
            out["wikidata_entities"] = [
                {
                    "id": e.get("id"),
                    "label": e.get("label"),
                    "description": sanitize_text(str(e.get("description") or ""), 240),
                    "url": e.get("concepturi"),
                }
                for e in (wd.get("search") or [])
            ]
            out["citations"].extend(x["url"] for x in out["wikidata_entities"] if x.get("url"))
        except Exception as exc:
            out["wikidata_error"] = str(exc)

    if src in ("all", "wiktionary") and " " not in q:
        wt_url = f"https://{lang_code}.wiktionary.org/api/rest_v1/page/definition/{urllib.parse.quote(q.lower())}"
        try:
            wt, _ = safe_fetch_json(wt_url, timeout=8.0)
            defs = []
            for entry in (wt.get(lang_code) or [])[:2]:
                for d in (entry.get("definitions") or [])[:2]:
                    defs.append(
                        {
                            "part_of_speech": entry.get("partOfSpeech"),
                            "definition": sanitize_text(html_to_clean_text(str(d.get("definition") or ""))[1], 300),
                        }
                    )
            out["wiktionary_definitions"] = defs
            out["citations"].append(f"https://{lang_code}.wiktionary.org/wiki/{urllib.parse.quote(q.lower())}")
        except Exception:
            pass

    return out


def re_sub_lang(lang: str) -> str:
    clean = "".join(ch for ch in (lang or "en").lower() if ch.isalpha())
    return clean[:5] or "en"


def archive_openlibrary_search(query: str, source: str = "both", limit: int = 5) -> dict[str, Any]:
    q = (query or "").strip()
    if not q:
        raise ValueError("query is required")
    lim = max(1, min(int(limit or 5), 10))
    out: dict[str, Any] = {"query": q, "retrieved_at_utc": utc_now_iso(), "citations": []}

    if source in ("both", "archive"):
        ia_url = "https://archive.org/advancedsearch.php?" + urllib.parse.urlencode(
            {"q": q, "output": "json", "rows": lim, "fl[]": ["identifier", "title", "creator", "date", "mediatype"]}
        , doseq=True)
        ia, _ = safe_fetch_json(ia_url, timeout=12.0)
        docs = (ia.get("response") or {}).get("docs") or []
        ia_items = []
        for d in docs[:lim]:
            ident = d.get("identifier") or ""
            item_url = f"https://archive.org/details/{urllib.parse.quote(str(ident))}" if ident else ""
            ia_items.append(
                {
                    "identifier": ident,
                    "title": sanitize_text(str(d.get("title") or ""), 220),
                    "creator": sanitize_text(str(d.get("creator") or ""), 120),
                    "date": d.get("date"),
                    "mediatype": d.get("mediatype"),
                    "url": item_url,
                }
            )
            if item_url:
                out["citations"].append(item_url)
        out["internet_archive"] = ia_items

    if source in ("both", "openlibrary"):
        ol_url = "https://openlibrary.org/search.json?" + urllib.parse.urlencode({"q": q, "limit": lim})
        try:
            ol, _ = safe_fetch_json(ol_url, timeout=12.0)
            books = []
            for doc in (ol.get("docs") or [])[:lim]:
                key = str(doc.get("key") or "")
                burl = f"https://openlibrary.org{key}" if key.startswith("/") else ""
                books.append(
                    {
                        "title": sanitize_text(str(doc.get("title") or ""), 200),
                        "author": ", ".join((doc.get("author_name") or [])[:3]),
                        "first_publish_year": doc.get("first_publish_year"),
                        "url": burl,
                    }
                )
                if burl:
                    out["citations"].append(burl)
            out["open_library"] = books
        except Exception as exc:
            out["open_library_error"] = str(exc)

    return out


def rss_feed_read(feed_url: str, limit: int = 8) -> dict[str, Any]:
    url = (feed_url or "").strip()
    if not url:
        raise ValueError("feed_url is required")
    raw, _ctype, final_u = safe_fetch_bytes(url, timeout=12.0, max_bytes=1_000_000)
    lim = max(1, min(int(limit or 8), 20))
    import feedparser  # type: ignore

    parsed = feedparser.parse(raw)
    entries = []
    citations = [final_u]
    for e in (parsed.entries or [])[:lim]:
        link = str(getattr(e, "link", "") or "")
        entries.append(
            {
                "title": sanitize_text(str(getattr(e, "title", "") or ""), 200),
                "link": link,
                "published": str(getattr(e, "published", "") or getattr(e, "updated", "") or ""),
                "summary": sanitize_text(html_to_clean_text(str(getattr(e, "summary", "") or ""))[1], 360),
            }
        )
        if link:
            citations.append(link)
    return {
        "feed_title": sanitize_text(str(getattr(parsed.feed, "title", "") or ""), 160),
        "feed_url": final_u,
        "retrieved_at_utc": utc_now_iso(),
        "entries": entries,
        "citations": citations,
    }


def web_fetch_extract(url: str, max_chars: int = 3600) -> dict[str, Any]:
    raw, ctype, final_u = safe_fetch_bytes(url, timeout=15.0, max_bytes=2_500_000)
    cap = max(300, min(int(max_chars or 3600), 10000))
    if "application/pdf" in ctype or final_u.lower().endswith(".pdf") or raw[:4] == b"%PDF":
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
            tf.write(raw)
            tmp_path = Path(tf.name)
        try:
            proc = subprocess.run(
                ["/usr/bin/pdftotext", "-layout", str(tmp_path), "-"],
                capture_output=True,
                text=True,
                timeout=12,
                check=False,
            )
            extracted = sanitize_text(proc.stdout or proc.stderr, max_chars=cap)
            return {
                "url": final_u,
                "content_type": "application/pdf",
                "title": Path(urllib.parse.urlparse(final_u).path).name or "PDF Document",
                "text": extracted,
                "retrieved_at_utc": utc_now_iso(),
                "citations": [final_u],
            }
        finally:
            tmp_path.unlink(missing_ok=True)

    if "json" in ctype:
        body = sanitize_text(raw.decode("utf-8", errors="replace"), max_chars=cap)
        return {
            "url": final_u,
            "content_type": ctype,
            "title": final_u,
            "text": body,
            "retrieved_at_utc": utc_now_iso(),
            "citations": [final_u],
        }

    title, text = html_to_clean_text(raw.decode("utf-8", errors="replace"), max_chars=cap)
    return {
        "url": final_u,
        "content_type": ctype,
        "title": title,
        "text": text,
        "retrieved_at_utc": utc_now_iso(),
        "citations": [final_u],
    }


def gov_records_search(query: str, agency: str = "", limit: int = 5) -> dict[str, Any]:
    q = (query or "").strip()
    if not q:
        raise ValueError("query is required")
    lim = max(1, min(int(limit or 5), 10))
    params: dict[str, Any] = {"conditions[term]": q, "per_page": lim}
    if agency.strip():
        params["conditions[agencies][]"] = agency.strip().lower()
    url = "https://www.federalregister.gov/api/v1/documents.json?" + urllib.parse.urlencode(params)
    data, final_u = safe_fetch_json(url, timeout=12.0)
    results = []
    citations = []
    for doc in (data.get("results") or [])[:lim]:
        hurl = doc.get("html_url") or ""
        results.append(
            {
                "document_number": doc.get("document_number"),
                "title": sanitize_text(str(doc.get("title") or ""), 240),
                "type": doc.get("type"),
                "publication_date": doc.get("publication_date"),
                "agencies": [a.get("name") for a in (doc.get("agencies") or []) if isinstance(a, dict)],
                "abstract": sanitize_text(str(doc.get("abstract") or ""), 360),
                "url": hurl,
            }
        )
        if hurl:
            citations.append(hurl)
    return {
        "source": "US Federal Register API (Public Domain)",
        "query_url": final_u,
        "retrieved_at_utc": utc_now_iso(),
        "count": data.get("count"),
        "results": results,
        "citations": citations,
    }


def public_web_search(query: str, limit: int = 5) -> dict[str, Any]:
    """Query self-hosted SearXNG (if SEARXNG_URL env set) or keyless DuckDuckGo Instant Answer API."""
    q = (query or "").strip()
    if not q:
        raise ValueError("query is required")
    lim = max(1, min(int(limit or 5), 10))
    searx_base = os.environ.get("SEARXNG_URL", "").strip().rstrip("/")
    if searx_base:
        parsed_searx = urllib.parse.urlparse(searx_base)
        allow_loc = parsed_searx.scheme == "http" and (parsed_searx.hostname or "").lower() in (
            "127.0.0.1",
            "localhost",
            "::1",
        )
        surl = f"{searx_base}/search?" + urllib.parse.urlencode({"q": q, "format": "json"})
        data, _ = safe_fetch_json(surl, timeout=10.0, allow_localhost=allow_loc)
        results = []
        citations = []
        for item in (data.get("results") or [])[:lim]:
            u = str(item.get("url") or "")
            results.append(
                {
                    "title": sanitize_text(str(item.get("title") or ""), 180),
                    "url": u,
                    "snippet": sanitize_text(str(item.get("content") or ""), 320),
                    "engine": item.get("engine"),
                }
            )
            if u:
                citations.append(u)
        return {
            "provider": "SearXNG (self-hosted AGPLv3 JSON)",
            "query": q,
            "retrieved_at_utc": utc_now_iso(),
            "results": results,
            "citations": citations,
        }

    ddg_url = "https://api.duckduckgo.com/?" + urllib.parse.urlencode(
        {"q": q, "format": "json", "no_html": 1, "skip_disambig": 1}
    )
    ddg, _ = safe_fetch_json(ddg_url, timeout=10.0)
    results = []
    citations = []
    if ddg.get("AbstractText") and ddg.get("AbstractURL"):
        results.append(
            {
                "title": ddg.get("Heading") or q,
                "url": ddg.get("AbstractURL"),
                "snippet": sanitize_text(str(ddg.get("AbstractText")), 600),
                "source": ddg.get("AbstractSource"),
            }
        )
        citations.append(ddg["AbstractURL"])
    for topic in (ddg.get("RelatedTopics") or []):
        if len(results) >= lim:
            break
        if isinstance(topic, dict) and topic.get("FirstURL") and topic.get("Text"):
            results.append(
                {
                    "title": sanitize_text(str(topic.get("Text")), 120),
                    "url": topic["FirstURL"],
                    "snippet": sanitize_text(str(topic.get("Text")), 280),
                }
            )
            citations.append(topic["FirstURL"])
    return {
        "provider": "DuckDuckGo Instant Answer API (Keyless)",
        "query": q,
        "retrieved_at_utc": utc_now_iso(),
        "results": results,
        "citations": citations,
    }
