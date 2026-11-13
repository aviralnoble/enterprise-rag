# C04 — LangChain Abstractions and Trade-offs

## Goal and scope

Compare two implementations of the **same retrieval function** using the completed C03 retrieval experiment: (1) direct Python/Chroma SDK and (2) LangChain's Chroma integration. The comparison concerns engineering trade-offs, **not** improving relevance or implementing a full RAG pipeline. It does not include ingestion changes, generation, agents, cloud infrastructure, or other production services.

## Fixed experiment inputs

- C03 collection: `c03_mft_runbooks` in `01-retrieval/chroma_db` (60 synthetic MFT/EDI runbooks).
- C03 test fixtures: `01-retrieval/data/test_queries.json` (15 labelled queries).
- Top-k: 5; C03's Hit@1, Hit@3, Hit@5 and MRR evaluation functions.
- Common result contract: `rank`, `document_id`, `cosine_distance`, `metadata`. Cosine distance is **not** a confidence probability; smaller means closer.
- Native path: Chroma `collection.query(query_texts=...)`. LangChain path: `similarity_search_with_score()` plus Chroma-default embedding adapter.

Both use the same persisted index. The two query-embedding paths are intended to use Chroma's default model, but this lab did not independently compare the produced embedding vectors element-by-element. Identical top-k ordering is not separately required by the C04 acceptance tests.

## Setup and reproducibility

Work in the repository's Python environment. Install `requirements.txt` at repository root, retaining the existing C03 dependencies and adding `langchain-chroma` and `langchain-core`. Verified local versions (13 November 2026): Python 3.12.4; pytest 9.2.0; `chromadb==1.5.9`; `langchain-chroma==1.1.0`; `langchain-core==1.8.0`. These are observed versions, not necessarily pinned requirements.

The `chroma_db/` directory is intentionally Git-ignored. If the local C03 collection does not exist, reproduce C03 first using its README and fixture corpus: from `01-retrieval`, run `python main.py` to build and evaluate its collection. Check that it contains 60 documents before running C04; avoid modifying an existing populated collection merely for this comparison. A reproducibility check from a fresh clone has **not yet been reported**.

Run from the `enterprise-rag` repository root:

```powershell
python -m pytest 02-abstraction-comparison/tests/test_retrievers.py -v
python 02-abstraction-comparison/evaluate.py
$env:PYTHONPATH = (Resolve-Path .\01-retrieval).Path
python -m pytest 01-retrieval/tests 02-abstraction-comparison/tests -v
Remove-Item Env:PYTHONPATH
python -m pip check
```

The temporary `PYTHONPATH` setting is required for C03’s `from evaluation import ...` imports when invoking both test directories from the repository root on PowerShell. Remove the variable afterward. This workaround does not modify C03 source files. The evaluation script writes locally under `02-abstraction-comparison/results/`, which is excluded by this folder's `.gitignore`. Review and selectively preserve sanitized result evidence for the PR if needed.

## Observed C04 results — user-run environment, 13 November 2026

Environment shown in the test output: **Windows, Python 3.12.4, pytest 9.2.0**. Installed package versions were subsequently verified: `chromadb 1.5.9`, `langchain-chroma 1.1.0`, and `langchain-core 1.8.0`. `python -m pip check` reported no broken requirements.

| Metric | Native Python | LangChain |
|---|---:|---:|
| Queries | 15 | 15 |
| Hit@1 | 93.33% | 93.33% |
| Hit@3 | 100% | 100% |
| Hit@5 | 100% | 100% |
| MRR | 0.9667 | 0.9667 |
| Shared tests | 4/4 pass | 4/4 pass |

**C04 test outcome:** `8 passed in 16.20s`. **Combined C03+C04 regression outcome:** `16 passed in 26.34s` (8 C03 evaluation tests plus 8 C04 tests, under the temporary `PYTHONPATH` setting). The evaluation script completed and printed the metrics above. Aggregate metrics match; per-query result-set identity was **not** established from the supplied console output.

### Defect identified and fixed during the experiment

The first run produced `5 passed, 3 failed`. The LangChain embedding adapter passed `numpy.float32` scalar values in a nested list to Chroma. Chroma rejected this format during embedding normalization. The adapter was changed to convert scalar elements to Python `float`; the second run passed all eight tests. Native Chroma retrieval did not encounter this defect. This is an observed interface-compatibility cost, not a framework-wide reliability conclusion.

## Engineering comparison

| Criterion | Native Python/Chroma | LangChain/Chroma                                     | Assessment |
|---|---|------------------------------------------------------|---|
| Functional tests | 4/4 passed | 4/4 passed                                           | Both satisfy tested contract |
| Aggregate retrieval metrics | 93.33% Hit@1; 100% Hit@3/5; MRR 0.9667 | Same                                                 | No observed aggregate quality advantage |
| Physical LOC in **distributed starter**, including blanks/docstrings | 43 | 62                                                    | Final LangChain LOC must be recounted |
| Direct declared packages for C04 functionality | Uses existing `chromadb` | Adds `langchain-chroma`, `langchain-core`            | Additional dependency surface |
| Embedding compatibility | Native Chroma input path | Explicit adapter; scalar conversion bug corrected    | Extra boundary observed |
| Traceability | Direct database call | Additional wrapper stack                             | Structural difference; debugging time not measured |
| Testability | Passed live-collection tests | Passed same tests                                    | Mock-based testability not evaluated |
| Portability | Chroma-specific | LangChain interface with Chroma-specific limitations | No backend-swap experiment conducted |
| Maintainability | Fewer framework layers | Adapter and private `store._collection` use          | Version-sensitivity risk, not empirically quantified |

**LOC method:** The displayed numbers count physical lines of each `*_retriever.py` in the original distributed ZIP (not shared tests, `evaluate.py`, or README). The local corrected LangChain file was not supplied; do not publish the numbers as final post-fix LOC. For a final measurement, recount the two current local files with the same method and record the exact method/commit.

**Runtime performance:** The `16.20s` figure is the total test-suite wall-clock time and must not be presented as retrieval latency. Neither per-query latency nor memory/CPU cost was benchmarked.

## Proposed architectural selection

For the existing single-backend C03-derived retrieval workload, **native Chroma is provisionally preferred**: both paths pass the common tests and match on aggregate retrieval quality, while native integration has less framework-specific code and no custom LangChain adapter. The decision and its revisit triggers are recorded in [ADR.md](ADR.md). The decision is ready for engineering review, subject to final LOC verification and PR review.

## Security, reliability, and operational limits

The corpus and evaluation queries are synthetic; no real customer records or secrets are required. Keep local `chroma_db/` out of Git. Collection-count tests show neither retrieval path adds or removes records, **not** that opening the database performs zero filesystem writes. This lab did not validate authorization, multi-tenancy, production resilience, concurrent usage, full trace instrumentation, cloud costs, or fresh-clone rebuild on another machine.

## Pending evidence before C04 closure

- Recount and record final physical and nonblank LOC of both corrected local source files; do not treat starter measurements as final.
- Review saved result rows if per-query difference analysis is needed; do not infer exact ordering from aggregate scores.
- The combined C03+C04 regression is now verified (16/16 passing). Fresh-clone reconstruction on another machine has not been demonstrated; the documented C03 rebuild path is the current reproduction procedure.
- Review the ADR, implementation, and documentation in a feature-branch PR; update the repository-level README with a concise C04 entry; then complete competency, tracker, and LinkedIn closure work separately.
