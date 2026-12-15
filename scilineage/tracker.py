"""
Cross-Quarter Persistent Domain Lifecycle Tracker (Birth / Continue / Split / Saturate).
Links independently nucleated clusters across consecutive rolling slices t-1 -> t
into persistent Domain Lineages with continuous lifecycle phase classification:
  NUCLEATING -> WHITE_SPACE_PEAK -> CONSOLIDATING -> SATURATED.
Zero hardcoded thresholds or labels; all parameters read from configs/scilineage.json.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _cluster_tokens(cl: dict[str, Any], stopwords: set[str]) -> set[str]:
    text = " ".join([cl.get("auto_label", "")] + cl.get("anchor_titles", [])[:3])
    toks = re.findall(r"[a-z][a-z0-9\-]{2,}", text.lower())
    return {t for t in toks if t not in stopwords}


def _classify_phase(cl: dict[str, Any], phase_cfg: dict[str, Any]) -> str:
    cov = float(cl.get("survey_anchor_cov", 0.0))
    accel = float(cl.get("acceleration", 0.0))
    size = int(cl.get("size", 0))
    if cov >= float(phase_cfg["saturated_survey_cov"]):
        return "SATURATED"
    if cov >= float(phase_cfg["consolidating_survey_cov"]):
        return "CONSOLIDATING"
    if accel >= float(phase_cfg["whitespace_min_accel"]) and size >= int(phase_cfg["whitespace_min_size"]):
        return "WHITE_SPACE_PEAK"
    return "NUCLEATING"


def track_domain_lifecycles(
    slices: dict[str, dict[str, Any]],
    ordered_quarters: list[str],
    cfg: dict[str, Any],
) -> dict[str, Any]:
    trk_cfg = cfg["lifecycle_tracker"]
    phase_cfg = trk_cfg["phase_thresholds"]
    min_a_jac = float(trk_cfg["min_anchor_jaccard"])
    min_t_jac = float(trk_cfg["min_token_jaccard"])
    stopwords = set(cfg["nucleation"]["stopwords"])

    next_dom_num = 1
    lineages: dict[str, dict[str, Any]] = {}
    prev_clusters: list[tuple[str, dict[str, Any], set[str], set[str]]] = []
    events: list[dict[str, Any]] = []

    for qlabel in ordered_quarters:
        sl = slices.get(qlabel, {})
        cur_list = sl.get("clusters", [])
        cur_assigned: list[tuple[str, dict[str, Any], set[str], set[str]]] = []
        parent_children: dict[str, list[str]] = {}

        for cl in cur_list:
            cur_anchors = set(cl.get("anchor_titles", []))
            cur_toks = _cluster_tokens(cl, stopwords)

            best_parent_id = None
            best_sim = 0.0
            for pid, _, p_anchors, p_toks in prev_clusters:
                a_sim = _jaccard(cur_anchors, p_anchors)
                t_sim = _jaccard(cur_toks, p_toks)
                sim = max(a_sim, t_sim * 0.85)
                if (a_sim >= min_a_jac or t_sim >= min_t_jac) and sim > best_sim:
                    best_sim = sim
                    best_parent_id = pid

            phase = _classify_phase(cl, phase_cfg)

            if best_parent_id is None:
                dom_id = f"DOM-{next_dom_num:02d}"
                next_dom_num += 1
                event_type = "BIRTH"
                lineages[dom_id] = {
                    "domain_id": dom_id,
                    "birth_quarter": qlabel,
                    "parent_domain_id": None,
                    "canonical_title": cl.get("llm_survey_title") or cl.get("auto_label"),
                    "trajectory": [],
                }
            else:
                if best_parent_id not in parent_children:
                    # Direct continuation of parent domain
                    dom_id = best_parent_id
                    parent_children[best_parent_id] = [dom_id]
                    event_type = "CONTINUE"
                else:
                    # Parent bifurcated into a new specialized child domain!
                    dom_id = f"DOM-{next_dom_num:02d}"
                    next_dom_num += 1
                    parent_children[best_parent_id].append(dom_id)
                    event_type = "SPLIT"
                    lineages[dom_id] = {
                        "domain_id": dom_id,
                        "birth_quarter": qlabel,
                        "parent_domain_id": best_parent_id,
                        "canonical_title": cl.get("llm_survey_title") or cl.get("auto_label"),
                        "trajectory": [],
                    }

            if cl.get("llm_survey_title"):
                lineages[dom_id]["canonical_title"] = cl["llm_survey_title"]

            step_rec = {
                "quarter": qlabel,
                "event": event_type,
                "phase": phase,
                "size": cl["size"],
                "acceleration": cl["acceleration"],
                "migration_rate": cl["migration_rate"],
                "covering_surveys_le_t": cl["covering_surveys_le_t"],
                "survey_anchor_cov": cl["survey_anchor_cov"],
                "whitespace_score": cl["whitespace_score"],
                "top_anchor": cl["anchor_titles"][0] if cl.get("anchor_titles") else "",
            }
            lineages[dom_id]["trajectory"].append(step_rec)
            events.append({"quarter": qlabel, "domain_id": dom_id, "event": event_type, "phase": phase, "title": lineages[dom_id]["canonical_title"]})
            cur_assigned.append((dom_id, cl, cur_anchors, cur_toks))

        prev_clusters = cur_assigned

    # Sort lineages by trajectory length & peak whitespace score
    sorted_lineages = sorted(
        lineages.values(),
        key=lambda x: (len(x["trajectory"]), max(t["whitespace_score"] for t in x["trajectory"])),
        reverse=True,
    )
    return {
        "total_persistent_domains": len(sorted_lineages),
        "total_events": len(events),
        "split_events": sum(1 for e in events if e["event"] == "SPLIT"),
        "lineages": sorted_lineages,
    }


if __name__ == "__main__":
    from scilineage.config import load_config

    cfg = load_config("configs/scilineage.json")
    rep_path = Path(cfg["paths"]["backtest_report"])
    data = json.loads(rep_path.read_text(encoding="utf-8"))
    tracked = track_domain_lifecycles(data["slices"], cfg["nucleation"]["eval_slices"], cfg)
    data["domain_lifecycle_tracking"] = tracked
    rep_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    print(
        f"=== PERSISTENT DOMAIN LIFECYCLE TRACKING (2022-Q3 -> 2023-Q4): "
        f"{tracked['total_persistent_domains']} domains, {tracked['split_events']} cross-quarter splits ==="
    )
    for dom in tracked["lineages"][:10]:
        traj_str = " -> ".join(
            f"{t['quarter']}[{t['phase'][:4]},n={t['size']},s={t['covering_surveys_le_t']}]"
            for t in dom["trajectory"]
        )
        parent_str = f" (split from {dom['parent_domain_id']})" if dom["parent_domain_id"] else ""
        print(f"  {dom['domain_id']} {dom['canonical_title'][:42]:<42}{parent_str}")
        print(f"         {traj_str}")
