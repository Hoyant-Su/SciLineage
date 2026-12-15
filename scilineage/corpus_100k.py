"""Macro-scale (107,998-paper) annual AI corpus analysis: bottleneck pressure, velocity, and citation lag."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

DB_PATH = Path("data/corpus_100k.sqlite")
OUT_PATH = Path("data/experiments/macro_100k_analysis.json")

# Bottleneck & resolution lexical markers in scientific titles (measuring epistemic pressure vs surface hype)
BOTTLENECK_RE = re.compile(
    r"\b(hallucinat|verif|ground|scal|efficien|cost|latenc|robust|safe|align|reason|"
    r"long[- ]?horizon|memory|self[- ]?evolv|self[- ]?improv|adapt|generaliz|continual|"
    r"multi[- ]?agent|tool[- ]?use|gui|computer[- ]?use|test[- ]?time|reinforcement|"
    r"distill|quantiz|prun|compress|sparse|causal|interpret|privacy|unlearn|watermark)\w*",
    re.IGNORECASE,
)

FRONTIER_PATTERNS = {
    "Test-Time Scaling & Reasoning": re.compile(r"(test[- ]?time|reasoning model|chain[- ]?of[- ]?thought|verifier|grpo|process reward|inference[- ]?time scal)", re.I),
    "Self-Evolving & Continual Agents": re.compile(r"(self[- ]?evolv|self[- ]?improv|self[- ]?play|continual agent|agentic memory|episodic memory|workflow evol)", re.I),
    "GUI & Computer-Use Agents": re.compile(r"(gui agent|computer[- ]?use|web agent|os agent|mobile agent|screen grounding|desktop agent)", re.I),
    "Agentic RAG & Knowledge Grounding": re.compile(r"(agentic rag|retrieval[- ]?augmented|graphrag|knowledge grounding|citation verif)", re.I),
    "Multimodal & World Models": re.compile(r"(world model|video generation|vision[- ]?language[- ]?action|embodied agent|multimodal reasoning)", re.I),
    "AI Safety, Alignment & Governance": re.compile(r"(alignment|red[- ]?team|jailbreak|unlearning|guardrail|mechanistic interpretability|safety eval)", re.I),
}


def analyze_100k_corpus(db_path: Path = DB_PATH) -> Dict:
    conn = sqlite3.connect(db_path)
    total_papers = conn.execute("SELECT COUNT(*) FROM works").fetchone()[0]
    months = [r[0] for r in conn.execute("SELECT DISTINCT pub_month FROM works WHERE pub_month != '' ORDER BY pub_month").fetchall()]

    monthly_totals: Dict[str, int] = {}
    monthly_cites: Dict[str, List[int]] = defaultdict(list)
    monthly_bottleneck_rate: Dict[str, float] = {}
    frontier_monthly: Dict[str, Dict[str, int]] = {k: defaultdict(int) for k in FRONTIER_PATTERNS}
    frontier_cites: Dict[str, List[int]] = defaultdict(list)
    topic_monthly: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
    topic_bottleneck: Dict[str, int] = Counter()
    topic_total: Dict[str, int] = Counter()

    cur = conn.execute("SELECT title, pub_month, cited_by_count, primary_topic FROM works")
    for title, pmonth, cites, ptopic in cur:
        if not pmonth:
            continue
        monthly_totals[pmonth] = monthly_totals.get(pmonth, 0) + 1
        monthly_cites[pmonth].append(int(cites or 0))
        has_bn = bool(BOTTLENECK_RE.search(title or ""))
        if ptopic:
            topic_monthly[ptopic][pmonth] += 1
            topic_total[ptopic] += 1
            if has_bn:
                topic_bottleneck[ptopic] += 1
        for fname, pat in FRONTIER_PATTERNS.items():
            if pat.search(title or ""):
                frontier_monthly[fname][pmonth] += 1
                frontier_cites[fname].append(int(cites or 0))
        if has_bn:
            monthly_bottleneck_rate[pmonth] = monthly_bottleneck_rate.get(pmonth, 0.0) + 1.0

    for m in months:
        tot = max(1, monthly_totals.get(m, 1))
        monthly_bottleneck_rate[m] = round(monthly_bottleneck_rate.get(m, 0.0) / tot, 4)

    # Citation lag diagnostic: mean citations & % zero-cited papers by age (months since publication)
    citation_lag = []
    for idx, m in enumerate(months):
        c_list = monthly_cites[m]
        n = max(1, len(c_list))
        zero_pct = sum(1 for c in c_list if c == 0) / n
        mean_c = sum(c_list) / n
        ge5_pct = sum(1 for c in c_list if c >= 5) / n
        citation_lag.append({
            "month": m,
            "papers": len(c_list),
            "age_months": len(months) - idx,
            "mean_citations": round(mean_c, 3),
            "zero_cited_frac": round(zero_pct, 4),
            "ge5_cited_frac": round(ge5_pct, 4),
            "bottleneck_title_frac": monthly_bottleneck_rate[m],
        })

    # Compute emerging vs mature topic acceleration (H2 2026 vs H1 2026)
    h1_months = set(months[:6])
    h2_months = set(months[6:])
    topic_dynamics = []
    for tname, tot in topic_total.items():
        if tot < 80:
            continue
        c_h1 = sum(topic_monthly[tname].get(m, 0) for m in h1_months)
        c_h2 = sum(topic_monthly[tname].get(m, 0) for m in h2_months)
        growth = (c_h2 - c_h1) / max(1, c_h1)
        bn_ratio = topic_bottleneck[tname] / max(1, tot)
        # Bottleneck-pressure emergence score combines volume, H2 acceleration, and bottleneck density
        bp_score = math.log1p(tot) * (1.0 + max(-0.5, growth)) * (0.5 + bn_ratio)
        topic_dynamics.append({
            "topic": tname,
            "total_papers": tot,
            "h1_papers": c_h1,
            "h2_papers": c_h2,
            "h2_growth_rate": round(growth, 4),
            "bottleneck_density": round(bn_ratio, 4),
            "bottleneck_pressure_score": round(bp_score, 4),
        })
    topic_dynamics.sort(key=lambda x: x["bottleneck_pressure_score"], reverse=True)

    frontier_summary = {}
    for fname in FRONTIER_PATTERNS:
        m_counts = {m: frontier_monthly[fname].get(m, 0) for m in months}
        tot_f = sum(m_counts.values())
        h1_f = sum(m_counts[m] for m in h1_months)
        h2_f = sum(m_counts[m] for m in h2_months)
        c_list = frontier_cites[fname]
        frontier_summary[fname] = {
            "total_papers": tot_f,
            "h1_papers": h1_f,
            "h2_papers": h2_f,
            "h2_vs_h1_ratio": round(h2_f / max(1, h1_f), 3),
            "zero_cited_frac": round(sum(1 for c in c_list if c == 0) / max(1, len(c_list)), 4),
            "mean_citations": round(sum(c_list) / max(1, len(c_list)), 3),
            "monthly": m_counts,
        }

    result = {
        "total_papers": total_papers,
        "num_months": len(months),
        "months": months,
        "citation_lag_by_month": citation_lag,
        "frontiers_100k": frontier_summary,
        "top_topics_by_bottleneck_pressure": topic_dynamics[:15],
        "distinct_openalex_topics": len(topic_total),
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    conn.close()
    return result


if __name__ == "__main__":
    res = analyze_100k_corpus()
    print(f"=== 100K-SCALE ANNUAL AI CORPUS ANALYSIS (N={res['total_papers']:,} papers) ===")
    print(f"Months: {res['months'][0]} .. {res['months'][-1]} | Distinct Topics: {res['distinct_openalex_topics']:,}")
    print("\n--- Citation Lag by Month ---")
    for row in res["citation_lag_by_month"]:
        print(
            f"  {row['month']} (age={row['age_months']:2d}m) | N={row['papers']:,} | "
            f"mean_cites={row['mean_citations']:.2f} | zero_cited={row['zero_cited_frac']*100:5.1f}% | "
            f"bn_frac={row['bottleneck_title_frac']*100:4.1f}%"
        )
    print("\n--- Tracked Frontiers in 107,998-Paper Corpus ---")
    for fn, fv in res["frontiers_100k"].items():
        print(
            f"  {fn:34s} | N={fv['total_papers']:4d} (H1={fv['h1_papers']:4d}, H2={fv['h2_papers']:4d}, "
            f"ratio={fv['h2_vs_h1_ratio']:.2f}x) | zero_cited={fv['zero_cited_frac']*100:5.1f}%"
        )
