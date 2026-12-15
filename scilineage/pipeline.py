"""
Config-driven CLI pipeline for SciLineage Open-World Discovery, Lifecycle Tracking,
and Rolling Backtest. Zero hardcoded paths, thresholds, or parameters.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any

from scilineage.config import load_config
from scilineage.graph_ingest import ingest_backtest_corpus
from scilineage.namer import synthesize_cluster_title
from scilineage.nucleation import _month_to_int, _quarter_end_month, run_nucleation_slice, run_rolling_backtest
from scilineage.tracker import track_domain_lifecycles


def run_live_discovery(cfg: dict[str, Any]) -> dict[str, Any]:
    """Run the exact same zero-prior nucleation + tracker + LLM namer on the 2025-2026 live DB."""
    db_path = Path(cfg["paths"]["live_db"])
    conn = sqlite3.connect(str(db_path))

    raw_works = conn.execute(
        "SELECT id, title, publication_date, pub_month, cited_by_count, is_survey, referenced_works_json, author_ids_json FROM structural_works"
    ).fetchall()
    works = [
        {
            "id": r[0],
            "title": r[1] or "",
            "pub_date": r[2] or "",
            "pub_month": r[3] or "",
            "m_int": _month_to_int(r[3]),
            "cits": int(r[4] or 0),
            "is_survey": bool(r[5]),
            "refs": set(json.loads(r[6])) if r[6] else set(),
            "auths": set(json.loads(r[7])) if r[7] else set(),
        }
        for r in raw_works
        if r[3] and len(r[3]) >= 7
    ]

    raw_surveys = conn.execute(
        "SELECT id, title, publication_date, pub_month, pub_year, cited_by_count, referenced_works_json FROM ai_surveys"
    ).fetchall()
    surveys = [
        {
            "id": r[0],
            "title": r[1] or "",
            "pub_date": r[2] or "",
            "pub_month": r[3] or "",
            "m_int": _month_to_int(r[3]),
            "pub_year": int(r[4] or 0),
            "cits": int(r[5] or 0),
            "refs": set(json.loads(r[6])) if r[6] else set(),
        }
        for r in raw_surveys
        if r[3] and len(r[3]) >= 7
    ]
    conn.close()

    nuc_cfg = cfg["nucleation"]
    live_slices = cfg["lifecycle_tracker"]["live_eval_slices"]
    slice_results = {}
    for qlabel in live_slices:
        end_ym = _quarter_end_month(qlabel)
        end_m = _month_to_int(end_ym)
        surveys_le_t = [s for s in surveys if s["m_int"] <= end_m]
        clusters = run_nucleation_slice(works, surveys_le_t, end_ym, nuc_cfg)
        slice_results[qlabel] = {"cutoff_month": end_ym, "num_clusters": len(clusters), "clusters": clusters}
        print(f"[Live] Slice {qlabel} (<= {end_ym}): {len(clusters)} emergent clusters discovered")

    # Synthesize canonical titles for top clusters in the latest slice
    latest_q = live_slices[-1]
    namer_cfg = cfg["llm_namer"]
    for cl in slice_results[latest_q]["clusters"][:6]:
        syn = synthesize_cluster_title(cl, namer_cfg)
        cl["llm_survey_title"] = syn["survey_title"]
        cl["llm_scope"] = syn["scope"]

    tracked = track_domain_lifecycles(slice_results, live_slices, cfg)
    out = {
        "total_works": len(works),
        "total_surveys": len(surveys),
        "slices": slice_results,
        "domain_lifecycle_tracking": tracked,
    }
    out_path = Path(cfg["paths"]["live_nucleation_report"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(prog="scilineage-pipeline")
    ap.add_argument("--config", type=str, required=True, help="Path to JSON config file")
    ap.add_argument("action", choices=["ingest", "backtest", "live", "all"], help="Pipeline stage to execute")
    args = ap.parse_args()

    cfg = load_config(args.config)
    if args.action in ("ingest", "all"):
        ingest_backtest_corpus(cfg)
    if args.action in ("backtest", "all"):
        res = run_rolling_backtest(cfg)
        print("\n=== ROLLING ZERO-PRIOR LEAD-TIME BACKTEST (2022-Q2 to 2023-Q4) ===")
        for row in res["lead_time_summary"]:
            print(
                f"  {row['wave_label'][:42]:<44} detect={row['detected_at']}  lead_vs_wave={row['lead_months_vs_wave']}m  surv@det={row['covering_surveys_at_detection']}"
            )
    if args.action in ("live", "all"):
        live_res = run_live_discovery(cfg)
        print("\n=== 2026 LIVE OPEN-WORLD EMERGENT AI SURVEY DOMAINS ===")
        for dom in live_res["domain_lifecycle_tracking"]["lineages"][:8]:
            last = dom["trajectory"][-1]
            print(
                f"  {dom['domain_id']} [{last['phase']:<16}] n={last['size']:<3} surv={last['covering_surveys_le_t']:<2} ws={last['whitespace_score']:<6} | {dom['canonical_title']}"
            )


if __name__ == "__main__":
    main()

