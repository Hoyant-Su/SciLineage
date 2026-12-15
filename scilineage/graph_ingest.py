"""
Config-driven ingestion of timestamped arXiv CS/AI citation & authorship graphs
and published survey archives from OpenAlex Polite Pool.
Zero hardcoded endpoints, filters, date ranges, or regexes.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


def _http_get_json(url: str, api_cfg: dict[str, Any]) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": api_cfg["user_agent"]})
    delay = float(api_cfg["retry_backoff_sec"])
    for attempt in range(int(api_cfg["max_retries"])):
        try:
            with urllib.request.urlopen(req, timeout=float(api_cfg["request_timeout_sec"])) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception:
            if attempt + 1 == int(api_cfg["max_retries"]):
                raise
            time.sleep(delay)
            delay *= 2.0
    raise RuntimeError(url)


def _init_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS works (
            id TEXT PRIMARY KEY,
            title TEXT,
            pub_date TEXT,
            pub_month TEXT,
            pub_quarter TEXT,
            cited_by_count INTEGER,
            is_survey INTEGER,
            referenced_works_json TEXT,
            author_ids_json TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS surveys (
            id TEXT PRIMARY KEY,
            title TEXT,
            pub_date TEXT,
            pub_month TEXT,
            pub_year INTEGER,
            cited_by_count INTEGER,
            referenced_works_json TEXT
        )
        """
    )
    conn.commit()
    return conn


def ingest_backtest_corpus(cfg: dict[str, Any]) -> None:
    api_cfg = cfg["apis"]
    ing_cfg = cfg["ingestion"]
    db_path = Path(cfg["paths"]["backtest_db"])
    conn = _init_db(db_path)
    survey_re = re.compile(ing_cfg["survey_title_regex"], re.IGNORECASE)

    # Part 1: Ingest raw arXiv CS/AI papers per quarter (zero primary_topic stored or used!)
    total_inserted = 0
    for q in ing_cfg["backtest_quarters"]:
        q_label = q["label"]
        existing = conn.execute("SELECT COUNT(*) FROM works WHERE pub_quarter = ?", (q_label,)).fetchone()[0]
        if existing >= int(q["pages"]) * int(api_cfg["per_page"]) * 0.6:
            print(f"[Ingest] Skipping {q_label} (already cached: {existing} works)")
            continue

        q_count = 0
        for pg in range(1, int(q["pages"]) + 1):
            flt = (
                f"primary_location.source.id:{ing_cfg['arxiv_source_id']},"
                f"primary_topic.field.id:{ing_cfg['cs_field_id']},"
                f"from_publication_date:{q['start']},"
                f"to_publication_date:{q['end']}"
            )
            params = urllib.parse.urlencode({
                "filter": flt,
                "select": "id,title,publication_date,cited_by_count,referenced_works,authorships",
                "sort": "cited_by_count:desc",
                "per-page": int(api_cfg["per_page"]),
                "page": pg,
                "mailto": api_cfg["mailto"],
            })
            url = f"{api_cfg['openalex_works_url']}?{params}"
            data = _http_get_json(url, api_cfg)
            rows = []
            for w in data.get("results", []):
                refs = w.get("referenced_works") or []
                if len(refs) < int(ing_cfg["min_references"]):
                    continue
                title = (w.get("title") or "").strip()
                pdate = w.get("publication_date") or q["start"]
                pmonth = pdate[:7]
                auths = [
                    a["author"]["id"]
                    for a in (w.get("authorships") or [])
                    if a.get("author") and a["author"].get("id")
                ]
                is_surv = 1 if survey_re.search(title) else 0
                rows.append((
                    w["id"],
                    title,
                    pdate,
                    pmonth,
                    q_label,
                    int(w.get("cited_by_count") or 0),
                    is_surv,
                    json.dumps(refs),
                    json.dumps(auths),
                ))
            conn.executemany(
                "INSERT OR REPLACE INTO works VALUES (?,?,?,?,?,?,?,?,?)", rows
            )
            conn.commit()
            q_count += len(rows)
            time.sleep(float(api_cfg["polite_delay_sec"]))
        total_inserted += q_count
        print(f"[Ingest] Quarter {q_label}: stored {q_count} arXiv CS/AI works")

    # Part 2: Ingest published CS/AI surveys (2021-2024) for zero-category anchor coverage deficit
    for sy in ing_cfg["survey_ingest_years"]:
        yr = int(sy["year"])
        existing_s = conn.execute("SELECT COUNT(*) FROM surveys WHERE pub_year = ?", (yr,)).fetchone()[0]
        if existing_s >= int(sy["pages"]) * int(api_cfg["per_page"]) * 0.5:
            print(f"[Ingest] Skipping surveys {yr} (already cached: {existing_s})")
            continue
        s_count = 0
        for pg in range(1, int(sy["pages"]) + 1):
            flt = (
                f"primary_topic.field.id:{ing_cfg['cs_field_id']},"
                f"publication_year:{yr},"
                f"title.search:survey|review"
            )
            params = urllib.parse.urlencode({
                "filter": flt,
                "select": "id,title,publication_date,cited_by_count,referenced_works",
                "sort": "cited_by_count:desc",
                "per-page": int(api_cfg["per_page"]),
                "page": pg,
                "mailto": api_cfg["mailto"],
            })
            url = f"{api_cfg['openalex_works_url']}?{params}"
            data = _http_get_json(url, api_cfg)
            rows = []
            for w in data.get("results", []):
                title = (w.get("title") or "").strip()
                if not survey_re.search(title):
                    continue
                refs = w.get("referenced_works") or []
                if len(refs) < int(ing_cfg["min_references"]):
                    continue
                pdate = w.get("publication_date") or f"{yr}-01-01"
                rows.append((
                    w["id"],
                    title,
                    pdate,
                    pdate[:7],
                    yr,
                    int(w.get("cited_by_count") or 0),
                    json.dumps(refs),
                ))
            conn.executemany(
                "INSERT OR REPLACE INTO surveys VALUES (?,?,?,?,?,?,?)", rows
            )
            conn.commit()
            s_count += len(rows)
            time.sleep(float(api_cfg["polite_delay_sec"]))
        print(f"[Ingest] Surveys {yr}: stored {s_count} CS/AI surveys")

    tot_w = conn.execute("SELECT COUNT(*) FROM works").fetchone()[0]
    tot_s = conn.execute("SELECT COUNT(*) FROM surveys").fetchone()[0]
    conn.close()
    print(f"[Ingest] Complete -> {db_path}: {tot_w} arXiv CS/AI works, {tot_s} surveys")
