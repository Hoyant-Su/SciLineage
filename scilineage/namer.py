"""
Config-driven Open-Vocabulary LLM Concept Synthesizer (Layer I Cognitive Core).
Reads top recent anchor papers and recent member titles of a structurally nucleated
cluster and synthesizes a canonical academic Survey Title + 1-sentence scope boundary.
Zero hardcoded model names, prompts, or thresholds.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from signaltree.llm_backend import AgyCLIBackend


def synthesize_cluster_title(cluster: dict[str, Any], namer_cfg: dict[str, Any]) -> dict[str, str]:
    max_a = int(namer_cfg["max_anchors_in_prompt"])
    max_m = int(namer_cfg["max_members_in_prompt"])
    anchors_str = "\n".join(f"- {t}" for t in cluster.get("anchor_titles", [])[:max_a])
    members_str = "\n".join(f"- {t}" for t in cluster.get("member_titles", [])[:max_m])
    prompt = namer_cfg["prompt_template"].format(anchors=anchors_str, members=members_str)

    if not namer_cfg.get("enabled", True):
        return {"survey_title": cluster.get("auto_label", ""), "scope": ""}

    try:
        backend = AgyCLIBackend(model=namer_cfg["model"])
        parsed = backend.generate_json(prompt)
        if isinstance(parsed, dict):
            title = str(parsed.get("survey_title", "")).strip()
            scope = str(parsed.get("scope", "")).strip()
            if title:
                return {"survey_title": title, "scope": scope}
    except Exception:
        pass
    return {"survey_title": cluster.get("auto_label", ""), "scope": ""}


def name_top_backtest_discoveries(cfg: dict[str, Any], top_per_slice: int = 3) -> list[dict[str, Any]]:
    report_path = Path(cfg["paths"]["backtest_report"])
    data = json.loads(report_path.read_text(encoding="utf-8"))
    namer_cfg = cfg["llm_namer"]

    seen_anchors = set()
    named_timeline = []
    for qlabel in cfg["nucleation"]["eval_slices"]:
        sl = data["slices"].get(qlabel, {})
        count = 0
        for cl in sl.get("clusters", []):
            top_a = cl["anchor_titles"][0] if cl.get("anchor_titles") else cl["auto_label"]
            if top_a in seen_anchors:
                continue
            seen_anchors.add(top_a)
            syn = synthesize_cluster_title(cl, namer_cfg)
            cl["llm_survey_title"] = syn["survey_title"]
            cl["llm_scope"] = syn["scope"]
            named_timeline.append({
                "quarter": qlabel,
                "cutoff": sl["cutoff_month"],
                "survey_title": syn["survey_title"],
                "scope": syn["scope"],
                "size": cl["size"],
                "covering_surveys_le_t": cl["covering_surveys_le_t"],
                "whitespace_score": cl["whitespace_score"],
                "top_anchor": top_a,
            })
            count += 1
            if count >= top_per_slice:
                break

    data["named_emergence_timeline"] = named_timeline
    report_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return named_timeline
