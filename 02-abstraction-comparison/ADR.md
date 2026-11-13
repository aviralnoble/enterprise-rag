# ADR — Native Chroma versus LangChain for C04 retrieval

**Status:** Proposed for review (not yet accepted or merged)  
**Cycle:** C04 — LangChain abstractions and trade-offs

## Context and decision drivers

C04 compares direct Chroma SDK retrieval against retrieval through `langchain-chroma`, using the existing C03 persisted collection of 60 synthetic enterprise MFT/EDI runbooks and 15 labelled queries. Each retrieves the top five results and returns `rank`, `document_id`, `cosine_distance`, and `metadata`. The exercise deliberately excludes ingestion and LLM generation.

The decision is scoped to a **single Chroma backend** and emphasizes functional correctness, implementation complexity, testability, traceability, dependency burden, and maintainability. It is not a general framework-selection recommendation for every RAG system.

## Alternatives

- **A — Native Python/Chroma:** open the existing collection with Chroma's SDK and call `collection.query(query_texts=...)`.
- **B — LangChain/Chroma:** access the same collection using `langchain-chroma` and `similarity_search_with_score()`, with a custom `Embeddings` adapter for Chroma's default embedding function.

## Evidence from local execution (user-supplied, 13 November 2026)

| Measurement | Native |            LangChain |
|---|---:|---------------------:|
| Retrieval-dependent and validation tests | 4/4 passed | 4/4 passed after fix |
| Query count | 15 |                   15 |
| Hit@1 | 93.33% |               93.33% |
| Hit@3 | 100% |                 100% |
| Hit@5 | 100% |                 100% |
| MRR | 0.9667 |               0.9667 |
| Physical LOC in original supplied starter (including blanks/docstrings) | 43 |                   62 |

The C04-only suite reported **8 passed in 16.20 seconds**. A subsequent combined C03+C04 regression run passed **16/16 tests in 26.34 seconds** with a temporary `PYTHONPATH` adjustment for C03 test imports. Installed versions were Python 3.12.4, pytest 9.2.0, Chroma 1.5.9, langchain-chroma 1.1.0, and langchain-core 1.8.0; `pip check` found no broken requirements. This is total test-suite wall time, **not** a retriever latency comparison. The LOC values are from the distributed starter sources; the final LangChain local file was changed and must be recounted before publishing final LOC. Aggregate metric equality does not prove per-query ranking identity.

### Observed failure and resolution

The original LangChain integration passed query embeddings as nested lists containing `numpy.float32` scalars. Chroma rejected that input at `normalize_embeddings()`; the native implementation passed. Converting the scalar elements to native Python `float` values in the adapter resolved the error. After the fix, all eight shared tests passed and the evaluation script succeeded. This is concrete evidence of an extra library-boundary adaptation, not proof that LangChain is generally unreliable.

### Engineering interpretation

- **Testability:** Both paths pass identical integration tests against a locally persisted collection. Mock isolation and ease of writing new unit tests have not been separately measured.
- **Traceability:** The native path exposes Chroma calls directly. The observed LangChain stack includes additional integration layers. Debug time, structured tracing quality, and trace overhead have not been benchmarked.
- **Dependency/maintenance footprint:** LangChain adds `langchain-chroma` and `langchain-core` as direct declared dependencies, plus an embedding adapter. The current LangChain code uses `store._collection` (private API) for count validation, creating a version-sensitive coupling.
- **Portability:** LangChain exposes reusable interfaces, but swapping vector databases and preserving filtering, distances, metadata and ranking has not been tested. The native path is explicitly Chroma-coupled.

## Proposed decision

**Prefer A — native Python/Chroma for the current C04 retrieval workload.** Both approaches meet the tested requirements and have identical aggregate retrieval metrics, while the native implementation is smaller in the original starter source, needs fewer framework packages, and avoids the observed adapter incompatibility and private LangChain API dependency.

This is a *provisional decision pending PR review and final post-fix LOC capture*. It does not imply a measurable performance advantage, nor does it rule out LangChain for a future workload involving diverse integrations or composable pipelines.

## Consequences and limitations

- Keep C03 source and its locally persisted collection unchanged; C04 connects to the existing database and checks record count, but these checks do not guarantee byte-level read-only behavior.
- The experiment uses synthetic data only. There is no evidence here for tenant isolation, production security, availability, concurrent load, latency, or cloud cost.
- The persisted Chroma database is Git-ignored. Fresh-clone reproducibility depends on rebuilding the C03 index from its fixture corpus and documented `python main.py` procedure, then running C04.
- Installed dependency versions have been recorded. Recount final post-fix LOC before accepting the ADR, and review documentation against the final PR diff. Preserve the original failure and corrective action as troubleshooting evidence.

## Revisit conditions

Reconsider LangChain if requirements justify multiple backend integrations, significantly richer retrieval composition, measured savings in implementation/maintenance effort, or if operating constraints change. Reassess the decision using tests and actual implementation evidence rather than assumed portability.
