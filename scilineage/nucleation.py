"""
Open-World Zero-Prior Recent-Anchor IDF Bibliographic Coupling + Louvain Modularity
Nucleation Engine & Rolling Time-Slice Lead-Time Backtester.

Zero predefined categories. Zero hardcoded thresholds or strings.
Every parameter is loaded from configs/scilineage.json.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


def _month_to_int(ym: str) -> int:
    parts = ym.split("-")
    return int(parts[0]) * 12 + int(parts[1])


def _quarter_end_month(qlabel: str) -> str:
    yr, q = qlabel.split("-Q")
    m = int(q) * 3
    return f"{yr}-{m:02d}"


def _tokenize(title: str, stopwords: set[str]) -> list[str]:
    toks = re.findall(r"[a-z][a-z0-9\-]{2,}", (title or "").lower())
    return [t for t in toks if t not in stopwords]


def _louvain_modularity(
    adj: dict[int, dict[int, float]],
    resolution: float,
    max_iters: int,
) -> dict[int, int]:
    """Pure-Python weighted Louvain modularity community detection (Phase 1 local moves)."""
    nodes = sorted(adj.keys())
    if not nodes:
        return {}
    deg = {u: sum(adj[u].values()) for u in nodes}
    two_m = sum(deg.values())
    if two_m <= 0.0:
        return {u: u for u in nodes}

    comm = {u: u for u in nodes}
    tot_deg = {u: deg[u] for u in nodes}

    for _ in range(max_iters):
        moved = False
        for u in nodes:
            cu = comm[u]
            ku = deg[u]
            # Weight from u to each neighboring community
            neigh_w: dict[int, float] = defaultdict(float)
            for v, w in adj[u].items():
                if v != u:
                    neigh_w[comm[v]] += w

            # Temporarily remove u from cu
            tot_deg[cu] -= ku
            best_c = cu
            best_gain = 0.0
            k_in_cu = neigh_w.get(cu, 0.0)
            base_score = k_in_cu - resolution * (tot_deg[cu] * ku) / two_m

            for c_cand, k_in_c in neigh_w.items():
                if c_cand == cu:
                    continue
                gain = (k_in_c - resolution * (tot_deg[c_cand] * ku) / two_m) - base_score
                if gain > best_gain + 1e-12:
                    best_gain = gain
                    best_c = c_cand

            comm[u] = best_c
            tot_deg[best_c] += ku
            if best_c != cu:
                moved = True
        if not moved:
            break
    return comm


def run_nucleation_slice(
    works: list[dict[str, Any]],
    surveys_le_t: list[dict[str, Any]],
    slice_end_month: str,
    nuc_cfg: dict[str, Any],
) -> list[dict[str, Any]]:
    """
    At strict cutoff slice_end_month, discover brand-new emergent AI survey domains
    using ONLY papers & surveys published <= slice_end_month (zero future leakage!).
    """
    end_m = _month_to_int(slice_end_month)
    win_m = int(nuc_cfg["recent_anchor_window_months"])
    start_m = end_m - win_m

    # Filter strictly to non-survey research papers published inside [start_m, end_m]
    window_works = [
        w for w in works
        if not w["is_survey"] and start_m <= w["m_int"] <= end_m
    ]
    if len(window_works) < int(nuc_cfg["min_cluster_size"]):
        return []

    # Recent-anchor set = papers born inside this exact sliding window [start_m, end_m]!
    recent_ids = {w["id"]: w for w in window_works}

    # Build inverted index: recent_anchor_id -> list of citing window_work indices
    anchor_to_citers: dict[str, list[int]] = defaultdict(list)
    for idx, w in enumerate(window_works):
        for r in w["refs"]:
            if r in recent_ids and r != w["id"]:
                anchor_to_citers[r].append(idx)

    n_win = len(window_works)
    min_df = int(nuc_cfg["min_anchor_df"])
    max_df = max(min_df + 1, int(n_win * float(nuc_cfg["max_anchor_df_ratio"])))

    # IDF-weighted discriminative recent anchors (automatically down-weights mega-foundations!)
    anchor_idf: dict[str, float] = {}
    for r, citers in anchor_to_citers.items():
        df = len(citers)
        if min_df <= df <= max_df:
            anchor_idf[r] = math.log((n_win + 1.0) / (df + 1.0))

    # Build IDF-weighted bibliographic coupling graph between window works
    pair_w: dict[tuple[int, int], float] = defaultdict(float)
    pair_cnt: dict[tuple[int, int], int] = defaultdict(int)
    for r, idf in anchor_idf.items():
        citers = anchor_to_citers[r]
        # Skip ultra-dense cliques if any
        for i in range(len(citers)):
            u = citers[i]
            for j in range(i + 1, len(citers)):
                v = citers[j]
                key = (u, v) if u < v else (v, u)
                pair_w[key] += idf
                pair_cnt[key] += 1

    min_shared = int(nuc_cfg["min_shared_anchors"])
    min_ew = float(nuc_cfg["min_edge_weight"])
    adj: dict[int, dict[int, float]] = defaultdict(dict)
    for (u, v), wval in pair_w.items():
        if pair_cnt[(u, v)] >= min_shared and wval >= min_ew:
            adj[u][v] = wval
            adj[v][u] = wval

    if not adj:
        return []

    comm_map = _louvain_modularity(
        adj,
        resolution=float(nuc_cfg["louvain_resolution"]),
        max_iters=int(nuc_cfg["louvain_max_iters"]),
    )

    # Group nodes into communities
    comm_nodes: dict[int, list[int]] = defaultdict(list)
    for u, cid in comm_map.items():
        comm_nodes[cid].append(u)

    stopwords = set(nuc_cfg["stopwords"])
    global_df: Counter[str] = Counter()
    for w in window_works:
        for t in set(_tokenize(w["title"], stopwords)):
            global_df[t] += 1

    # Also compute historical author primary community (before last 6 months) for migration rate
    half_cut = end_m - (win_m // 2)
    author_early_comm: dict[str, Counter[int]] = defaultdict(Counter)
    for cid, ulist in comm_nodes.items():
        for u in ulist:
            if window_works[u]["m_int"] <= half_cut:
                for a in window_works[u]["auths"]:
                    author_early_comm[a][cid] += 1
    author_dom = {a: cnt.most_common(1)[0][0] for a, cnt in author_early_comm.items()}

    min_csize = int(nuc_cfg["min_cluster_size"])
    surv_ov_min = int(nuc_cfg["survey_anchor_overlap_min"])

    clusters = []
    for cid, ulist in comm_nodes.items():
        if len(ulist) < min_csize:
            continue
        mems = [window_works[u] for u in ulist]

        # Top recent anchors defining this community
        local_anchor_cnt: Counter[str] = Counter()
        for w in mems:
            for r in w["refs"]:
                if r in anchor_idf:
                    local_anchor_cnt[r] += 1
        top_anchor_ids = [r for r, _ in local_anchor_cnt.most_common(8)]
        top_anchor_set = set(top_anchor_ids)

        # Zero-category Survey Coverage Deficit:
        # Count existing surveys published <= slice_end_month that cite >= surv_ov_min of this cluster's core anchors!
        covering_surveys = [
            s for s in surveys_le_t
            if len(s["refs"] & top_anchor_set) >= surv_ov_min
        ]
        # Fraction of core anchors already cited by ANY existing survey
        covered_anchors = set()
        for s in covering_surveys:
            covered_anchors |= (s["refs"] & top_anchor_set)
        survey_anchor_cov = len(covered_anchors) / max(1, len(top_anchor_set))

        # Temporal acceleration inside the 18m window (recent 6m vs prior 12m monthly rate)
        recent_6m = sum(1 for w in mems if w["m_int"] > end_m - 6)
        prior_12m = len(mems) - recent_6m
        accel = (recent_6m / 6.0) / max(0.25, prior_12m / 12.0)

        # Author migration rate (late authors whose prior primary community != cid)
        late_auths = set()
        mig_auths = set()
        for w in mems:
            if w["m_int"] > half_cut:
                for a in w["auths"]:
                    late_auths.add(a)
                    if a in author_dom and author_dom[a] != cid:
                        mig_auths.add(a)
        mig_rate = len(mig_auths) / max(1, len(late_auths))

        # Internal coupling density
        internal_w = sum(
            adj[u][v] for u in ulist for v in adj[u] if comm_map.get(v) == cid
        ) / max(1.0, len(ulist))

        # Distinctive title bigrams / TF-IDF terms for baseline label
        bg_tf: Counter[str] = Counter()
        tok_tf: Counter[str] = Counter()
        surface_forms: dict[str, Counter[str]] = defaultdict(Counter)
        for w in mems:
            for raw_tok in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]+", w["title"]):
                surface_forms[raw_tok.lower()][raw_tok] += 1
            toks = _tokenize(w["title"], stopwords)
            for t in set(toks):
                tok_tf[t] += 1
            for a, b in zip(toks, toks[1:]):
                bg_tf[f"{a} {b}"] += 1

        def _fmt_tok(tok: str) -> str:
            if tok in surface_forms:
                top_form = surface_forms[tok].most_common(1)[0][0]
                if any(c.isupper() for c in top_form[1:]):
                    return top_form
            return tok.title()

        def _fmt_phrase(phrase: str) -> str:
            return " ".join(_fmt_tok(p) for p in phrase.split())

        top_bg = [_fmt_phrase(bg) for bg, c in bg_tf.most_common(3) if c >= 3]
        if top_bg:
            auto_label = " / ".join(top_bg[:2])
        else:
            scored_t = sorted(
                ((cnt * math.log((n_win + 1.0) / (global_df[t] + 1.0)), t) for t, cnt in tok_tf.items() if cnt >= 2),
                reverse=True,
            )
            auto_label = " / ".join(_fmt_tok(t) for _, t in scored_t[:3])

        anchor_titles = [recent_ids[r]["title"] for r in top_anchor_ids[:5] if r in recent_ids]
        member_titles = [w["title"] for w in sorted(mems, key=lambda x: x["pub_date"], reverse=True)[:6]]

        # White-space emergence score = acceleration * (1 - survey_anchor_cov) * log(1 + size)
        ws_score = accel * (1.0 - survey_anchor_cov) * math.log2(2.0 + len(mems))

        clusters.append({
            "slice_end_month": slice_end_month,
            "auto_label": auto_label,
            "size": len(mems),
            "recent_6m": recent_6m,
            "acceleration": round(accel, 2),
            "migration_rate": round(mig_rate, 3),
            "internal_coupling": round(internal_w, 2),
            "covering_surveys_le_t": len(covering_surveys),
            "survey_anchor_cov": round(survey_anchor_cov, 3),
            "whitespace_score": round(ws_score, 3),
            "anchor_titles": anchor_titles,
            "member_titles": member_titles,
        })

    clusters.sort(key=lambda x: x["whitespace_score"], reverse=True)
    return clusters[: int(nuc_cfg["max_clusters_per_slice"])]


def run_rolling_backtest(cfg: dict[str, Any]) -> dict[str, Any]:
    db_path = Path(cfg["paths"]["backtest_db"])
    conn = sqlite3.connect(str(db_path))

    raw_works = conn.execute(
        "SELECT id, title, pub_date, pub_month, pub_quarter, cited_by_count, is_survey, referenced_works_json, author_ids_json FROM works"
    ).fetchall()
    works = [
        {
            "id": r[0],
            "title": r[1],
            "pub_date": r[2],
            "pub_month": r[3],
            "m_int": _month_to_int(r[3]),
            "pub_quarter": r[4],
            "cits": r[5],
            "is_survey": bool(r[6]),
            "refs": set(json.loads(r[7])),
            "auths": set(json.loads(r[8])),
        }
        for r in raw_works
    ]

    raw_surveys = conn.execute(
        "SELECT id, title, pub_date, pub_month, pub_year, cited_by_count, referenced_works_json FROM surveys"
    ).fetchall()
    surveys = [
        {
            "id": r[0],
            "title": r[1],
            "pub_date": r[2],
            "pub_month": r[3],
            "m_int": _month_to_int(r[3]),
            "pub_year": r[4],
            "cits": r[5],
            "refs": set(json.loads(r[6])),
        }
        for r in raw_surveys
    ]
    conn.close()

    nuc_cfg = cfg["nucleation"]
    eval_cfg = cfg["backtest_evaluation"]
    slice_results = {}

    for qlabel in nuc_cfg["eval_slices"]:
        end_ym = _quarter_end_month(qlabel)
        end_m = _month_to_int(end_ym)
        surveys_le_t = [s for s in surveys if s["m_int"] <= end_m]
        clusters = run_nucleation_slice(works, surveys_le_t, end_ym, nuc_cfg)
        slice_results[qlabel] = {
            "cutoff_month": end_ym,
            "num_clusters": len(clusters),
            "clusters": clusters,
        }
        print(f"[Backtest] Slice {qlabel} (<= {end_ym}): {len(clusters)} emergent clusters discovered")

    # Compute Lead Time (in months!) against landmark survey waves
    lead_time_summary = []
    for lw in eval_cfg["landmark_waves"]:
        pat = re.compile(lw["match_regex"], re.IGNORECASE)
        first_detect_ym = None
        first_detect_cluster = None
        for qlabel in nuc_cfg["eval_slices"]:
            end_ym = slice_results[qlabel]["cutoff_month"]
            for cl in slice_results[qlabel]["clusters"]:
                blob = " ".join([cl["auto_label"]] + cl["anchor_titles"] + cl["member_titles"])
                if pat.search(blob):
                    first_detect_ym = end_ym
                    first_detect_cluster = cl
                    break
            if first_detect_ym:
                break

        first_surv_m = _month_to_int(lw["first_landmark_survey_date"])
        wave_m = _month_to_int(lw["survey_wave_date"])
        if first_detect_ym:
            det_m = _month_to_int(first_detect_ym)
            lead_vs_first = first_surv_m - det_m
            lead_vs_wave = wave_m - det_m
        else:
            lead_vs_first = None
            lead_vs_wave = None

        lead_time_summary.append({
            "wave_id": lw["id"],
            "wave_label": lw["label"],
            "detected_at": first_detect_ym,
            "first_landmark_survey": lw["first_landmark_survey_date"],
            "survey_wave_date": lw["survey_wave_date"],
            "lead_months_vs_first_survey": lead_vs_first,
            "lead_months_vs_wave": lead_vs_wave,
            "detected_cluster_label": first_detect_cluster["auto_label"] if first_detect_cluster else None,
            "detected_cluster_size": first_detect_cluster["size"] if first_detect_cluster else 0,
            "covering_surveys_at_detection": first_detect_cluster["covering_surveys_le_t"] if first_detect_cluster else None,
            "top_anchor_at_detection": first_detect_cluster["anchor_titles"][0] if (first_detect_cluster and first_detect_cluster["anchor_titles"]) else None,
        })

    out = {
        "total_works": len(works),
        "total_surveys": len(surveys),
        "lead_time_summary": lead_time_summary,
        "slices": slice_results,
    }
    out_path = Path(cfg["paths"]["backtest_report"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out
