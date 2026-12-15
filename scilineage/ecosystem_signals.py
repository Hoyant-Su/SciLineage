"""
Config-driven Multi-Pool Open-Science Signal Collector (Rate-Limit-Polite).
Queries 4 complementary public open-science pools beyond OpenAlex/arXiv:
  1. HuggingFace Hub API (top-30 models & datasets downloads/likes)
  2. GitHub Public Search API (repo count & top-5 stars, strict 6.5s polite pacing)
  3. HackerNews Algolia Public Search API (developer/practitioner early discussions & points)
  4. OpenReview Public API v2 (peer-reviewed conference submission signal)
Zero hardcoded URLs, queries, or delays; all parameters come from configs/scilineage.json.
"""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from scilineage.config import load_config


def _get_json(url: str, ua: str, timeout: float) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def collect_multipool_signals(cfg: dict[str, Any]) -> dict[str, Any]:
    mp_cfg = cfg["multipool_apis"]
    ua = cfg["apis"]["user_agent"]
    timeout = float(mp_cfg["timeout_sec"])
    delay = float(mp_cfg["polite_delay_sec"])
    gh_delay = float(mp_cfg["github_delay_sec"])

    # Fetch 1 polite batch of OpenReview ICLR submissions once (cached locally in memory) to count peer-review density
    or_titles: list[str] = []
    try:
        or_url = f"{mp_cfg['openreview_notes_url']}?invitation={urllib.parse.quote(mp_cfg['openreview_venue_invitation'])}&limit=1000"
        or_data = _get_json(or_url, ua, timeout)
        for note in or_data.get("notes", []):
            t = note.get("content", {}).get("title", {})
            if isinstance(t, dict):
                t = t.get("value", "")
            if t:
                or_titles.append(str(t).lower())
        print(f"[MultiPool] OpenReview fetched {len(or_titles)} public conference submissions")
    except Exception as e:
        print(f"[MultiPool] OpenReview polite skip: {e}")

    results = []
    for dom in mp_cfg["live_domain_queries"]:
        rec: dict[str, Any] = {"id": dom["id"], "label": dom["label"]}

        # 1. HuggingFace Models & Datasets
        try:
            q_hf = urllib.parse.quote(dom["hf_query"])
            models = _get_json(f"{mp_cfg['hf_models_url']}?search={q_hf}&sort=downloads&direction=-1&limit=30", ua, timeout)
            time.sleep(delay)
            datasets = _get_json(f"{mp_cfg['hf_datasets_url']}?search={q_hf}&sort=downloads&direction=-1&limit=30", ua, timeout)
            rec["hf_model_downloads"] = sum(int(m.get("downloads", 0) or 0) for m in models)
            rec["hf_model_likes"] = sum(int(m.get("likes", 0) or 0) for m in models)
            rec["hf_dataset_downloads"] = sum(int(d.get("downloads", 0) or 0) for d in datasets)
            rec["hf_models_found"] = len(models)
            rec["hf_datasets_found"] = len(datasets)
        except Exception as e:
            print(f"  [warn] HF failed for {dom['label']}: {e}")
            rec["hf_model_downloads"] = 0
            rec["hf_dataset_downloads"] = 0
        time.sleep(delay)

        # 2. HackerNews Algolia Public Search (developer community early signal)
        try:
            q_hn = urllib.parse.quote(dom["query"])
            hn = _get_json(f"{mp_cfg['hn_search_url']}?query={q_hn}&tags=story&hitsPerPage=30", ua, timeout)
            hits = hn.get("hits", [])
            rec["hn_stories"] = int(hn.get("nbHits", len(hits)))
            rec["hn_top30_points"] = sum(int(h.get("points", 0) or 0) for h in hits)
        except Exception as e:
            print(f"  [warn] HN failed for {dom['label']}: {e}")
            rec["hn_stories"] = 0
            rec["hn_top30_points"] = 0
        time.sleep(delay)

        # 3. GitHub Public Search API (strict 6.5s polite pacing -> <10 req/min)
        try:
            q_gh = urllib.parse.quote(dom["gh_query"])
            gh = _get_json(f"{mp_cfg['github_repos_url']}?q={q_gh}&sort=stars&order=desc&per_page=10", ua, timeout)
            items = gh.get("items", [])
            rec["gh_total_repos"] = int(gh.get("total_count", len(items)))
            rec["gh_top10_stars"] = sum(int(it.get("stargazers_count", 0) or 0) for it in items)
        except Exception as e:
            print(f"  [warn] GitHub failed for {dom['label']}: {e}")
            rec["gh_total_repos"] = 0
            rec["gh_top10_stars"] = 0
        time.sleep(gh_delay)

        # 4. OpenReview submission match density
        kws = [w.lower() for w in dom["query"].split() if len(w) > 3]
        rec["openreview_matches_per_1k"] = sum(
            1 for t in or_titles if sum(1 for k in kws if k in t) >= min(2, len(kws))
        )

        print(
            f"[MultiPool] {dom['label']:<26} | HF_mod={rec['hf_model_downloads']:>9,} HF_ds={rec['hf_dataset_downloads']:>8,} "
            f"| GH_repos={rec['gh_total_repos']:>5,} GH_stars={rec['gh_top10_stars']:>7,} "
            f"| HN={rec['hn_stories']:>5,} (pts={rec['hn_top30_points']:>5,}) | OR={rec['openreview_matches_per_1k']}"
        )
        results.append(rec)

    out = {"openreview_sample_size": len(or_titles), "domains": results}
    out_path = Path(cfg["paths"]["multipool_report"])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"[MultiPool] Saved {out_path}")
    return out


if __name__ == "__main__":
    collect_multipool_signals(load_config("configs/scilineage.json"))
