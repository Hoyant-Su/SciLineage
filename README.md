# SciLineage

**A Structural Framework for Survey Timing Audit, White Space Prediction, and Living Domain Genealogies**

[![arXiv](https://img.shields.io/badge/arXiv-2612.24627-b31b1b.svg)](https://arxiv.org/abs/2612.24627)
[![Project Page](https://img.shields.io/badge/Project%20Page-SciLineage-2563eb.svg)](https://hoyant-su.github.io/scilineage-demo/)

<p align="center">
  <img src="assets/fig1_overview.png" alt="SciLineage Architectural Overview" width="100%"/>
</p>

**SciLineage** operates above individual static surveys to address two upstream problems in scientific literature synthesis: deciding *when and where* a new survey is warranted ahead of citation lag, and maintaining a *living domain genealogy* as emerging ideas split and recombine without erasing prior taxonomy lineage.

---

## Core Capabilities

1. **Multi-Source Open Scientific Ingestion (`scilineage/graph_ingest.py`, `scilineage/corpus_100k.py`, `scilineage/ecosystem_signals.py`)**
   - Ingests time-aligned metadata, outgoing citation graphs, author migration histories, published survey archives, full preprint manuscripts, and public ecosystem signals (OpenAlex, arXiv, HuggingFace Hub, GitHub, and HackerNews).
   - Fully configuration-driven via [`configs/scilineage.json`](configs/scilineage.json) with zero hardcoded parameters or topic lists.

2. **Layer I — Macro Frontier Discovery & White Space Scoring (`scilineage/nucleation.py`, `scilineage/tracker.py`, `scilineage/namer.py`)**
   - **Bibliographic Clustering**: Weights outgoing references by recency and inverse document frequency, partitioning communities via Louvain modularity without predefined categories.
   - **Quarterly Lifecycle Tracking**: Links communities across consecutive quarters by shared reference Jaccard overlap to identify new frontier births, continuing lineages, and domain splits.
   - **White Space Scoring & Naming**: Ranks candidate domains by bibliographic bridging, researcher migration velocity, and survey supply deficit, and generates canonical titles and scope boundaries from core discriminative papers.

3. **Layer II — Living Domain Genealogy Evolution (`scilineage/genealogy_engine.py`)**
   - **Epistemic Extraction & Verbatim Grounding**: Extracts structured assumption, bottleneck, and resolution triples along with benchmark tables from full manuscripts, verifying every claim against exact source spans.
   - **Gated Local Splitting (`BIFURCATE`)**: Refines crowded leaves only when normalized coherence gain exceeds a stability penalty, preserving historical branch identifiers.
   - **Retroactive Lifting (`RETRO_LIFT`)**: Synthesizes orthogonal principles spanning disjoint branches as secondary DAG nodes while keeping every paper's original tree path intact.

4. **End-to-End Pipeline & Interactive Portal (`scilineage/pipeline.py`, `scilineage/visualize.py`, `scilineage/cli.py`)**
   - Compiles four synchronized survey views (taxonomy evolution, verbatim lineage ledger, benchmark comparison matrix, and living narrative) alongside a self-contained static HTML research portal.

---

## Quickstart

### Installation

```bash
pip install -e .
```

All endpoints, time windows, thresholds, and model settings are configured in [`configs/scilineage.json`](configs/scilineage.json). Set your LLM API key via environment variable if running open-vocabulary naming or epistemic extraction:

```bash
export OPENAI_API_KEY="your-api-key"
```

### Usage

```bash
# 1. Run macro white space scan across open scientific streams
python -m scilineage.cli scan --top 10

# 2. Run the full macro + micro pipeline and generate the interactive report
python -m scilineage.cli run --config configs/scilineage.json

# 3. Render the interactive HTML portal from cached pipeline outputs
python -m scilineage.cli visualize --config configs/scilineage.json
```

---

## Repository Structure

```text
.
├── assets/
│   └── fig1_overview.png          # System architectural overview
├── configs/
│   └── scilineage.json            # Central zero-hardcoding configuration
├── scilineage/
│   ├── cli.py                     # Command-line entrypoint
│   ├── config.py                  # Configuration loader
│   ├── corpus_100k.py             # Large-scale corpus & survey lifecycle audit
│   ├── ecosystem_signals.py       # HuggingFace, GitHub & HackerNews fusion
│   ├── genealogy_engine.py        # Layer II living genealogy (BIFURCATE + RETRO_LIFT)
│   ├── graph_ingest.py            # OpenAlex & arXiv citation graph ingestion
│   ├── namer.py                   # Unconstrained domain naming
│   ├── nucleation.py              # Layer I recency-weighted bibliographic clustering
│   ├── pipeline.py                # End-to-end orchestration pipeline
│   ├── tracker.py                 # Quarterly lineage & split tracker
│   └── visualize.py               # Static interactive HTML report generator
├── pyproject.toml
├── .gitignore
└── README.md
```

---

## Citation

If you find this work useful in your research, please cite:

```bibtex
@misc{su2026scilineagestructuralframeworksurvey,
      title={SCILINEAGE, a Structural Framework for Survey Timing Audit, White Space Prediction, and Living Domain Genealogies}, 
      author={Haoyang Su},
      year={2026},
      eprint={2612.24627},
      archivePrefix={arXiv},
      primaryClass={cs.AI},
      url={https://arxiv.org/abs/2612.24627}, 
}
```
