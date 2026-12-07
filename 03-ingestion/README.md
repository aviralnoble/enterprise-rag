# C05 — RAG ingestion and chunk-size experiment

An **independent learning-cycle implementation** (not an evolving product). The corpus, labels, ingestion code, and tests are self-contained under `03-ingestion/`. No changes are required to C03/C04.

## Scope and experimental contract

| Dimension | Design |
| --- | --- |
| Sources | 30 synthetic Markdown docs: 10 short, 10 medium, 10 long |
| Target length, **model content tokens** | 350–550 / 900–1300 / 2000–3000 |
| Labels | 90 predefined questions, 3 per source document; source-span offsets |
| Chunk size | 256 / 512 / 1024 **including embedding special-token allowance** |
| Overlap | 1/16: 16 / 32 / 64 **content tokens** |
| Chunker | Token-window with original character offsets; same algorithm throughout |
| Embeddings | `Alibaba-NLP/gte-modernbert-base`, explicit normalized Sentence Transformer vectors |
| Storage | One local Chroma DB, nine isolated cosine collections (`c05_ds{1,2,3}_{256,512,1024}`) |
| Evaluation | Hit@1/3/5, MRR, evidence coverage@5; same queries and top-k |
| Rebuild | Re-read SHA-256 verified sources, recreate collections, verify stored records and plan hash |

**Observed local execution:** The exact GTE ModernBERT tokenizer passed strict preflight for all 30 documents. Local CPU inference and indexing completed successfully. Results below are from the learner's reported Windows/PyCharm executions on 2026-11-18, not from the original generated package. The documents deliberately share repeated operational phrasing and therefore have limited ecological validity. Do not interpret the synthetic corpus as a realistic estimate of production retrieval quality.

## Setup on Windows / PyCharm

1. In your existing `enterprise-rag` repo, create a new feature branch **before copying files**, associated with the existing C05 learning Issue. Extract the `03-ingestion` directory into the repository root.
2. Use the root requirements for the historical C05 experiment. For the version-pinned C05/C06 fixture workflow on Windows with Python 3.12.4, see [local verification](../04-rag-baseline/README.md#c08-t02-local-verification). C05 ingestion requires no credentials.

Manifest hashes and passage offsets refer to canonical UTF-8 text with LF line endings. Ingestion accepts LF, CRLF and standalone CR checkout representations and rejects invalid UTF-8 or a content hash mismatch.
3. In the PyCharm terminal (repo root), install dependencies using your existing virtual environment:

```powershell
python -m pip install -r requirements.txt
```

Install the shared package from the repository root before running the C05 scripts or tests. The local build requires the pinned setuptools backend already installed. The verified C05/C06 environment is Windows CPython 3.12.4. See the [shared package setup](../04-rag-baseline/README.md#shared-package-installation) for editable and regular installation with the reproduction pins.

```powershell
python -m pip --disable-pip-version-check install --no-build-isolation --no-deps -e .
```

The installed package supplies the reusable code. These commands still use fixture, configuration and result paths in the checkout.

4. Run dependency-light tests, then check actual model token lengths:

```powershell
python -m pytest 03-ingestion/tests -q
python 03-ingestion/src/preflight.py --strict
```

5. If all 30 sources pass token-length preflight, build the nine indexes and evaluate:

```powershell
python 03-ingestion/src/ingest.py --device cpu --batch-size 4
python 03-ingestion/src/evaluate.py --device cpu --batch-size 4
```

First run will download model artifacts from Hugging Face. CPU inference on a 16 GB laptop may be slow; try `--batch-size 1` if memory-constrained. The NVIDIA GTX 1650 is optional, not required. The model weights and `.chroma` index are local and ignored by Git.

## Experiment execution and evidence

- `data/manifest.json`: source IDs, file paths, file hashes and approximate whitespace word counts.
- `data/questions.json`: each query, its parent source, the exact supporting quote and source-character offsets.
- `src/preflight.py`: **actual tokenizer** token-range verification before evaluation.
- `src/ingest.py`: builds nine isolated Chroma collections; checks stored IDs, content and metadata. `results/last_build.json` records the deterministic plan fingerprint and counts.
- `src/evaluate.py`: exports `results/per_question.csv` (270 rows) and `results/summary.csv` (9 aggregate rows).
- `tests/`: content-integrity, deterministic chunking, relevance and evaluation utility checks. An optional Chroma integration test runs when Chroma is installed.

**Two-run rebuild check:** Run ingestion twice from unchanged fixtures and environment, comparing `plan_sha256`, collection counts, retrieved IDs and metadata. `plan_sha256` hashes the deterministic *content + metadata* plan, not numeric vectors. Numerical embedding equality is not guaranteed across environments. Record the model revision, Python/package versions and execution device in your final evidence.

**Known trade-offs:** Tokens are split at the model tokenizer's original offsets, not semantic section boundaries. Fixed top-k measures rank-based retrieval but gives 1024-token chunks a larger context budget than 256-token chunks. Therefore compare within each document set and qualify all cross-size conclusions. The `coverage5` metric measures union of retrieved evidence character spans, whereas Hit@k and MRR require a *single chunk* to contain the full labelled evidence. This is a deliberately strict sufficiency definition; it does not measure downstream generated-answer quality. Multiple evidence spans require co-location in a single chunk under the strict metric.


## Observed results (local Windows/PyCharm CPU run, 2026-11-18)

**Execution:** `python -m pytest 03-ingestion/tests -q` → 8 passed (3.32 s). `preflight.py --strict` → all 30 source documents within target token-length ranges. The observed content-token ranges were DS1 516–537, DS2 1087–1140, and DS3 2348–2520. Local embeddings: `Alibaba-NLP/gte-modernbert-base`, reported revision `e7f32e3`, CPU, batch size 4. No actual end-to-end answer generation was evaluated.

**Index build:** Nine local Chroma collections, with chunk counts:

| Document set | 256 tokens | 512 tokens | 1024 tokens |
| --- | ---: | ---: | ---: |
| DS1 — short | 30 | 20 | 10 |
| DS2 — medium | 50 | 30 | 20 |
| DS3 — long | 107 | 57 | 30 |

Total: **354 indexed chunks across nine collections** (counts include duplicate source coverage across chunk-size configurations).

**Retrieval performance:** 30 questions per set per chunk configuration; **270 question–configuration evaluations**. Metrics use *full containment of all labelled evidence spans within a single retrieved chunk* for Hit@k and MRR, and source-span union coverage for Coverage@5. Same queries and top-five retrieval in every condition.

| Set | Tokens | Hit@1 | Hit@3 | Hit@5 | MRR | Coverage@5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DS1 | 256 | 0.166667 | 0.966667 | 1.000000 | 0.573333 | 1.000000 |
| DS1 | 512 | 0.233333 | 1.000000 | 1.000000 | 0.611111 | 1.000000 |
| DS1 | 1024 | 1.000000 | 1.000000 | 1.000000 | 1.000000 | 1.000000 |
| DS2 | 256 | 0.733333 | 0.933333 | 0.966667 | 0.830556 | 0.966667 |
| DS2 | 512 | 0.833333 | 1.000000 | 1.000000 | 0.911111 | 1.000000 |
| DS2 | 1024 | 1.000000 | 1.000000 | 1.000000 | 1.000000 | 1.000000 |
| DS3 | 256 | 0.166667 | 0.700000 | 0.833333 | 0.433889 | 0.833333 |
| DS3 | 512 | 0.733333 | 0.933333 | 1.000000 | 0.838889 | 1.000000 |
| DS3 | 1024 | 0.733333 | 1.000000 | 1.000000 | 0.866667 | 1.000000 |

### Rebuild reproducibility evidence

The learner ran `ingest.py --device cpu --batch-size 4` twice without changing fixtures. Both successful builds reported the identical plan fingerprint:

`1187d15e51b17243dd208a8f730c94fbeb967cad1e9089c598c0d60fe23175d8`

PowerShell equality returned `True`, and comparison of all nine collection chunk counts returned no differences. `write_index()` verifies stored chunk IDs, text and metadata against its deterministic plan on every successful build. A second evaluation after the rebuild returned the same nine *aggregate* metric rows. This verifies reproducible chunk/content/metadata planning and stable aggregate metrics in the reported environment; it **does not prove byte-identical embedding vectors or individual per-query ranking equality across runs**.

### Representative retrieval failure — DS3-04, 256-token window

`DS3-04` describes an EDIFACT CONTRL rejection / UNH message-version scenario. Three associated questions use exact source-span labels:

| Query | Required source-character interval | At 256 tokens | At 512 tokens | At 1024 tokens |
| --- | --- | --- | --- | --- |
| DS3-04-Q1 — diagnostic signal | `[513, 661)` | Missed top five | Rank 3 | Rank 2 |
| DS3-04-Q2 — remediation | `[690, 877)` | Missed top five | Rank 2 | Rank 2 |
| DS3-04-Q3 — closure | `[903, 1071)` | Missed top five | Rank 4 | Rank 2 |

All three questions ranked the *same* DS3-04 chunk first in the 256-token collection: ID `dab28fa4cf07268213a7d3b10e46e11a`, chunk index 9, token_count 256, source-character interval `[11758, 13216)`. The recorded chunk discusses recovery confirmation, reprocessing safety, validation, the agreed message-release identifier, and partner-side acceptance. Its offsets exclude all three required passages. All three 256-token rows had `coverage5=0`, while 512- and 1024-token rows had `coverage5=1`.

**Verified interpretation:** A highly topic-relevant retrieved chunk did not contain the specifically labelled evidence. Repeated incident terms and sections plausibly create competing semantic matches; this was *not* causally isolated. The inspection **does not establish** that source evidence was dropped, that chunk boundaries alone caused the missed retrieval, or that the model misunderstood the incident. This demonstrates why document-level or topic-level relevance is insufficient for evidence-grounded RAG evaluation.

### Interpretation and limitations

- For these synthetic fixtures, 256-token chunking had the lowest Hit@1 and MRR in every document set. On DS3, both 512 and 1024 tokens achieved Hit@1=0.733333, while 1024 showed a modest MRR advantage (0.866667 versus 0.838889).
- DS1 at 1024 tokens has **one chunk per document**, so its perfect Hit@1 partly reflects a document-identification task rather than fine-grained passage localization.
- Document length, amount of repeated surrounding text, and candidate-chunk counts change together across DS1–DS3. Cross-set differences cannot be causally attributed solely to document length.
- Fixed top-k does **not** equalize retrieved token budgets; larger chunks may return substantially more context. Chunk size and proportional overlap vary together (256/16, 512/32, 1024/64), so their individual effects are not isolated.
- Exact source-span containment is deterministic but not a semantic answer-sufficiency judgment. A semantically valid alternative passage or collectively sufficient multi-chunk evidence may not satisfy the strict Hit@k definition.
- The small synthetic dataset and repeated templates limit generalization to production document collections. No downstream answer correctness, latency, cost, or production security posture was measured.

**Architectural decision:** Keep the fixed token-window chunker and local nine-collection design for C05. Section-aware splitting, reranking, and harder datasets are follow-on hypotheses, not changes warranted without a separate experiment.

**Evidence to retain in the PR:** `results/summary.csv`, `results/per_question.csv`, `results/last_build.json`, and the run/test outputs summarized here. Review tracked artifacts for sensitive or machine-specific information before committing. Do not commit `.chroma`, model caches, or temporary comparison copies `build_1.json` / `build_2.json`.

## Integrity and safety

- Inputs are explicitly fictional, with no credentials or customer records.
- Source SHA-256, source IDs, offset-mapped chunk text, and chunk hashes are checked.
- Empty or altered source content and invalid embeddings fail the build.
- A failed build can leave a partial collection; **do not evaluate until the build completes successfully**. Index construction is not transactional. A fresh successful rebuild replaces those collections.
- The current index may be deleted and rebuilt intentionally; only use a dedicated `.chroma` path for this cycle.
- There are no paid APIs, web services, agents, cloud components or auto-retry queues.

## Phase 5 review checklist

- [x] Strict model token-length preflight passed for 30 sources (reported local execution).
- [x] Nine collections built with correct counts (reported local execution).
- [x] Eight automated tests passed on the learner's environment (reported; final post-documentation run still recommended).
- [x] Rebuild repeated with matching plan hash and counts; ingestion verifies stored content/metadata on each successful build.
- [x] 270 retrieval outcomes exported; nine summary rows reviewed.
- [x] Representative passage-retrieval failure and methodological limitations documented.
- [x] README updated with *observed* metrics and evidence.
- [ ] Final local tests, `git diff --check`, artifact review, PR review and merge performed by repository owner.

## Official references

- GTE ModernBERT model/license/usage: https://huggingface.co/Alibaba-NLP/gte-modernbert-base
- Sentence Transformers: https://sbert.net/docs/quickstart.html
- Chroma collection/index configuration: https://cookbook.chromadb.dev/core/configuration/
- LangChain documentation (roadmap study resource, not a dependency): https://docs.langchain.com/oss/python/langchain/overview

### Chroma ownership and rebuilding

Ingestion owns a build-mode client and closes it after writing. Evaluation opens the existing database with migration validation and closes it after querying. Existing-index mode requires a database file before opening and is not filesystem-level read-only.

The historical ingest command replaces its collections in place. A failure during deletion, creation or batch writing can leave collections absent, empty, partially populated or mixed-version. Use a disposable store for verification and leave historical results untouched.
