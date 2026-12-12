"""
bridges/mcp-inputs/symon-public-intel/providers_science.py
============================================================
Scientific, geospatial, and macroeconomic keyless public adapters:
  - arXiv Atom API, Crossref DOIs, OpenAlex works, PubMed E-utilities
  - NOAA NWS (forecasts/alerts), Open-Meteo current conditions, USGS Earthquakes, OSM Nominatim
  - World Bank Indicators & US SEC EDGAR company submissions
"""

from __future__ import annotations

import urllib.parse
from typing import Any

from common import (
    safe_fetch_bytes,
    safe_fetch_json,
    sanitize_text,
    utc_now_iso,
)


def science_papers_search(query: str, source: str = "all", limit: int = 4) -> dict[str, Any]:
    q = (query or "").strip()
    if not q:
        raise ValueError("query is required")
    lim = max(1, min(int(limit or 4), 8))
    src = (source or "all").strip().lower()
    out: dict[str, Any] = {"query": q, "retrieved_at_utc": utc_now_iso(), "citations": []}

    if src in ("all", "arxiv"):
        import defusedxml.ElementTree as ET  # type: ignore

        au = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode(
            {"search_query": f"all:{q}", "start": 0, "max_results": lim}
        )
        raw, _ct, _fu = safe_fetch_bytes(au, timeout=12.0, max_bytes=400_000)
        root = ET.fromstring(raw.decode("utf-8", errors="replace"))
        ns = {"a": "http://www.w3.org/2005/Atom"}
        papers = []
        for entry in root.findall("a:entry", ns)[:lim]:
            eid = (entry.findtext("a:id", default="", namespaces=ns) or "").strip()
            papers.append(
                {
                    "title": sanitize_text(entry.findtext("a:title", default="", namespaces=ns) or "", 220),
                    "published": entry.findtext("a:published", default="", namespaces=ns),
                    "authors": [
                        (au_el.findtext("a:name", default="", namespaces=ns) or "").strip()
                        for au_el in entry.findall("a:author", ns)[:5]
                    ],
                    "summary": sanitize_text(entry.findtext("a:summary", default="", namespaces=ns) or "", 420),
                    "url": eid,
                }
            )
            if eid:
                out["citations"].append(eid)
        out["arxiv"] = papers

    if src in ("all", "crossref"):
        cu = "https://api.crossref.org/works?" + urllib.parse.urlencode({"query": q, "rows": lim})
        try:
            cr, _ = safe_fetch_json(cu, timeout=10.0)
            works = []
            for it in ((cr.get("message") or {}).get("items") or [])[:lim]:
                doi = it.get("DOI") or ""
                durl = f"https://doi.org/{doi}" if doi else (it.get("URL") or "")
                works.append(
                    {
                        "title": sanitize_text(" ".join(it.get("title") or []), 220),
                        "doi": doi,
                        "publisher": it.get("publisher"),
                        "url": durl,
                    }
                )
                if durl:
                    out["citations"].append(durl)
            out["crossref"] = works
        except Exception as exc:
            out["crossref_error"] = str(exc)

    if src in ("all", "pubmed"):
        pm_u = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?" + urllib.parse.urlencode(
            {"db": "pubmed", "term": q, "retmax": lim, "retmode": "json"}
        )
        try:
            pm, _ = safe_fetch_json(pm_u, timeout=10.0)
            ids = ((pm.get("esearchresult") or {}).get("idlist") or [])[:lim]
            pm_list = [{"pmid": pid, "url": f"https://pubmed.ncbi.nlm.nih.gov/{pid}/"} for pid in ids]
            out["pubmed_ids"] = pm_list
            out["citations"].extend(x["url"] for x in pm_list)
        except Exception as exc:
            out["pubmed_error"] = str(exc)

    if src == "openalex":
        oa_u = "https://api.openalex.org/works?" + urllib.parse.urlencode({"search": q, "per-page": lim})
        oa, _ = safe_fetch_json(oa_u, timeout=10.0)
        oa_items = []
        for w in (oa.get("results") or [])[:lim]:
            wid = str(w.get("doi") or w.get("id") or "")
            oa_items.append(
                {
                    "title": sanitize_text(str(w.get("title") or ""), 220),
                    "publication_year": w.get("publication_year"),
                    "cited_by_count": w.get("cited_by_count"),
                    "url": wid,
                }
            )
            if wid:
                out["citations"].append(wid)
        out["openalex"] = oa_items

    return out


def realtime_earth_weather(
    kind: str = "weather",
    location: str = "",
    latitude: float | None = None,
    longitude: float | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    k = (kind or "weather").strip().lower()
    citations: list[str] = []
    out: dict[str, Any] = {"kind": k, "retrieved_at_utc": utc_now_iso(), "citations": citations}

    if k in ("geocode", "osm", "weather", "noaa") and (latitude is None or longitude is None):
        if location.strip():
            nu = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
                {"q": location.strip(), "format": "json", "limit": 2}
            )
            geo, geo_u = safe_fetch_json(nu, timeout=10.0)
            if geo:
                out["geocoded"] = {
                    "display_name": sanitize_text(str(geo[0].get("display_name") or ""), 200),
                    "lat": float(geo[0]["lat"]),
                    "lon": float(geo[0]["lon"]),
                    "osm_url": f"https://www.openstreetmap.org/{geo[0].get('osm_type', 'node')}/{geo[0].get('osm_id', '')}",
                }
                latitude = float(geo[0]["lat"])
                longitude = float(geo[0]["lon"])
                citations.append("https://www.openstreetmap.org/")
            if k in ("geocode", "osm"):
                out["matches"] = [
                    {
                        "display_name": sanitize_text(str(item.get("display_name") or ""), 200),
                        "lat": item.get("lat"),
                        "lon": item.get("lon"),
                        "type": item.get("type"),
                    }
                    for item in (geo or [])[:3]
                ]
                return out

    if k in ("weather", "open_meteo") and latitude is not None and longitude is not None:
        om_u = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(
            {
                "latitude": round(float(latitude), 4),
                "longitude": round(float(longitude), 4),
                "current_weather": "true",
                "temperature_unit": "fahrenheit",
                "windspeed_unit": "mph",
            }
        )
        om, fu = safe_fetch_json(om_u, timeout=10.0)
        out["open_meteo"] = {
            "latitude": om.get("latitude"),
            "longitude": om.get("longitude"),
            "current_weather": om.get("current_weather"),
            "units": om.get("current_weather_units"),
        }
        citations.append("https://open-meteo.com/")
        # Best-effort NOAA forecast for US coordinates
        try:
            pts_u = f"https://api.weather.gov/points/{round(float(latitude), 4)},{round(float(longitude), 4)}"
            pts, _ = safe_fetch_json(pts_u, timeout=6.0)
            fc_url = (pts.get("properties") or {}).get("forecast")
            if fc_url:
                fc, _ = safe_fetch_json(fc_url, timeout=8.0)
                periods = (fc.get("properties") or {}).get("periods") or []
                out["noaa_periods"] = [
                    {
                        "name": p.get("name"),
                        "temperature": f"{p.get('temperature')} {p.get('temperatureUnit')}",
                        "shortForecast": p.get("shortForecast"),
                    }
                    for p in periods[:4]
                ]
                citations.append("https://api.weather.gov/")
        except Exception:
            pass
        return out

    if k in ("earthquakes", "usgs"):
        lim = max(1, min(int(limit or 5), 10))
        qu = "https://earthquake.usgs.gov/fdsnws/event/1/query?" + urllib.parse.urlencode(
            {"format": "geojson", "limit": lim, "orderby": "time"}
        )
        qg, fu = safe_fetch_json(qu, timeout=10.0)
        quakes = []
        for feat in (qg.get("features") or [])[:lim]:
            props = feat.get("properties") or {}
            quakes.append(
                {
                    "title": props.get("title"),
                    "mag": props.get("mag"),
                    "place": props.get("place"),
                    "tsunami": props.get("tsunami"),
                    "url": props.get("url"),
                }
            )
            if props.get("url"):
                citations.append(props["url"])
        out["earthquakes"] = quakes
        citations.append("https://earthquake.usgs.gov/")
        return out

    raise ValueError("Provide location or latitude/longitude for weather/geocode, or kind='earthquakes'.")


def macro_sec_edgar_lookup(kind: str = "worldbank", identifier: str = "USA", indicator: str = "NY.GDP.MKTP.CD") -> dict[str, Any]:
    k = (kind or "worldbank").strip().lower()
    if k == "sec_edgar":
        cik_digits = "".join(ch for ch in str(identifier or "") if ch.isdigit())
        if not cik_digits:
            raise ValueError("For sec_edgar, provide numeric 10-digit CIK identifier (e.g. 0001045810 for NVIDIA)")
        cik = cik_digits.zfill(10)
        u = f"https://data.sec.gov/submissions/CIK{cik}.json"
        data, final_u = safe_fetch_json(
            u,
            timeout=12.0,
            headers={"User-Agent": "SyMoNeuRaL OpenMCP gateway@symoneural.com"},
        )
        recent = (data.get("filings") or {}).get("recent") or {}
        forms = recent.get("form") or []
        dates = recent.get("filingDate") or []
        acc = recent.get("accessionNumber") or []
        docs = []
        for idx in range(min(5, len(forms))):
            docs.append(
                {
                    "form": forms[idx],
                    "filingDate": dates[idx] if idx < len(dates) else "",
                    "accessionNumber": acc[idx] if idx < len(acc) else "",
                }
            )
        return {
            "source": "SEC EDGAR Public Submissions API (Public Domain)",
            "cik": cik,
            "name": data.get("name"),
            "tickers": data.get("tickers"),
            "sicDescription": data.get("sicDescription"),
            "recent_filings": docs,
            "citations": [f"https://www.sec.gov/edgar/browse/?CIK={cik}", final_u],
            "retrieved_at_utc": utc_now_iso(),
        }

    country = "".join(ch for ch in (identifier or "USA").upper() if ch.isalnum())[:8] or "USA"
    ind = (indicator or "NY.GDP.MKTP.CD").strip()
    u = f"https://api.worldbank.org/v2/country/{urllib.parse.quote(country)}/indicator/{urllib.parse.quote(ind)}?format=json&per_page=5"
    data, final_u = safe_fetch_json(u, timeout=12.0)
    rows = data[1] if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list) else []
    series = [
        {"country": (r.get("country") or {}).get("value"), "date": r.get("date"), "value": r.get("value")}
        for r in rows[:5]
    ]
    return {
        "source": "World Bank Open Data API (CC BY 4.0)",
        "indicator": ind,
        "series": series,
        "citations": [f"https://data.worldbank.org/indicator/{urllib.parse.quote(ind)}", final_u],
        "retrieved_at_utc": utc_now_iso(),
    }
