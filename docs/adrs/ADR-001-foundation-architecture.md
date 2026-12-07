# ADR-001 - Adopt a shared, installable and reproducible local RAG foundation

**Status** - Accepted

## Context and decision drivers

C05 ingestion and C06 question answering shared fixture and index contracts. Their cross-directory application imports and pre-existing store dependencies made clean reproduction and review harder. The foundation needed maintainable shared code, explicit resource ownership and reproducible fixture verification while preserving historical experiments, data contracts and evaluation evidence. Hosted evaluation adds provider, credential and cost dependencies. The local workflow needed a credential-free verification path.

## Alternatives considered

| Alternative | Trade-off |
|---|---|
| Keep shared utilities in numbered cycles, with path-based imports or duplicated implementations | Preserves the original layout but leaves import-order coupling or allows equivalent behavior to drift between consumers. |
| Keep independently supplied Chroma path and client, with a consistency check | Smaller interface change. Callers still supply two pieces of resource identity and need an explicit ownership convention. |
| Let retrieval always create its own client | Clear reader ownership, but the build-to-query path needs a reliable close-and-reopen boundary. The recorded same-process settings conflict shows why opening a second client for the same store requires care. |
| Repeat hosted evaluation as the main regression check | Would provide new semantic measurements under comparable settings, with provider and cost dependencies. Offline checks can directly exercise contracts, failure paths and fixture behavior. |

## Decision

- Install reusable code as the root `enterprise-rag` package. Keep the numbered CLIs, policies, data and historical experiments in the checkout. Version `0.1.0` is packaging metadata. Verification covers local installations.
- Let application entry points own `ChromaStore`. The writer and retrieval borrow it. Bind the canonical path and client at construction, use the local default namespace, and close explicitly. Keep separate build and existing-index modes.
- Centralize the fixture-specific index contract. Keep chunking and embedding behavior, query ranking, and runtime settings with their respective owners. Validate expected collection metadata and stored lineage before retrieval.
- Derive the offline plan and retrieval source map from one validated corpus snapshot. Reproduce with exact dependency pins, cached model assets and a fresh disposable index.
- Preserve the historical hosted semantic baseline and verify current behavior with deterministic functional evidence. Keep failed disposable builds isolated. Preserve the historical C05 in-place rebuild command and defer atomic publication, rollback and distributed coordination.

## Consequences and evidence

The shared package removes cross-cycle application import manipulation. The resource API binds SQLite validation and Chroma access to the same store. The full regression suites can run without historical stores, and disposable outputs keep verification away from historical evidence. The checkout and cached assets remain prerequisites. Existing-index validation does not guarantee unchanged database bytes, and historical in-place replacement can leave an incomplete index after failure.

The accepted evidence records 91 regression tests, 107 matching chunk identities, all 25 cases resolving, and one cross-process reopen with an exact reference-probe match. The historical hosted baseline retains two runs at 22/25 accepted each. Editable and regular package installations were verified. Complete offline real-model execution using a regular package installation remains unverified and is deferred beyond C08. [Consolidated baseline v1.1](../../evals/c08-foundation-baseline.md) - [Persistence check](../../evals/c08-t04-v1.1-cross-process-persistence.json)

## Residual risks and revisit triggers

- Revisit resource shutdown and persistence if default-settings reopen failures recur or a workflow requires immediate exclusive Windows file access. The evidence includes one intermittent same-process HNSW failure and a `WinError 32` after closure.
- Revisit publication and rollback if the system needs concurrent readers, managed updates or recovery guarantees. Existing-index mode and the Python audit guard provide limited application-level controls.
- Revisit the evaluation baseline when changing the corpus, retrieval configuration, model, prompts or policy, or when making a hosted semantic quality claim. Historical embedding-revision provenance remains unverified, and one probe does not establish full retrieval equivalence.
- Revisit deployment and portability claims when independent fresh-clone or cross-platform evidence exists.

[Earlier C04 retrieval ADR](../../02-abstraction-comparison/ADR.md)
