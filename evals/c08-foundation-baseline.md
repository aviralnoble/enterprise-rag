# C08 foundation architecture baseline

Revision v1.1 - C08-T05 - Accepted evidence from C08-T01-T04, including amendments

## A. Architectural changes

- **T01** traced the existing ingestion, retrieval, API and evaluation paths and identified reproducibility blockers. The C07 transaction API is a separate application.
- **T02** established credential-free, fixture-to-answer execution with canonical UTF-8/LF sources, local embeddings, a fresh Chroma index and a context-dependent deterministic generation double.
- **T03** extracted installable `enterprise-rag` shared code. Editable and regular installation were verified. T03 v1.1 added explicit corpus count and unique-ID validation that also rejects invalid input under Python optimization.
- **T04** paired the Chroma client with its canonical path and explicit lifetime, centralized the fixture index contract, and used one validated source snapshot for the local build and query. The regression suites no longer require historical indexes. T04 v1.1 reopened a verified copy of the real-model index in a fresh process.

## B. Regression evidence

| Verification | C05 | C06 | Total for that verification |
|---|---:|---:|---:|
| Codex T04 workspace | 19 passed | 72 passed | 91 |
| Codex T04 store-free source-and-fixture copy | 19 passed | 72 passed | 91 |
| Independent user-local T04 verification | 19 passed in 1.67 s | 72 passed in 18.19 s | 91 in 19.86 s |

These are separate executions of the same final suites. The final coverage is 91 tests across the two suites. Checks cover source tampering and invalid UTF-8, optimized corpus validation, missing-store and incomplete-build rejection, incompatible index metadata, closed-resource use, restricted-content controls, malformed answers and invalid citations.

T04 recorded 164 unchanged protected files, including 78 historical store files, and 123 unchanged installed distribution versions. The historical CSV and 113-pin requirements file retained their recorded SHA-256 hashes. T04 v1.1 also verified that its retained input index, prior evidence and pins were unchanged.

## C. Reproducibility reference

| Property | Accepted reference |
|---|---|
| Environment | Windows CPython 3.12.4, Chroma 1.5.9, `enterprise-rag` 0.1.0, 113 pinned dependencies |
| Encoder | `Alibaba-NLP/gte-modernbert-base` at `e7f32e3c00f91d699e8c43b53106206bcc72bb22`, normalized 768-dimensional CPU vectors, batch size 4, four Torch CPU threads |
| Corpus and index | 30 canonical sources, 512-token chunks with 32-token overlap, cosine distance |
| Collections | `c05_ds1_512` 20, `c05_ds2_512` 30, `c05_ds3_512` 57, **107 total** |
| Cases and retrieval | 25 resolved evaluation cases. Merge per-collection top five by distance then chunk ID and keep the global top five. |

| SHA-256 input | Fingerprint |
|---|---|
| Source manifest bytes | `bb709c16c4f1e53272ebbcc8e521377cd35691762223b340a856296f0bba2896` |
| Canonical evaluation dataset | `884375399223f3bb59f148f74514d417de463854419424806d91ce46cdc32f59` |
| 512-token chunk plan | `94966213aa2e9581d226d48ebaaa6f526b4a727d2a8b873ba32aa35cf5ce2b13` |
| Pinned reproduction requirements | `433841e8a07dd5c72b3b0d1fcab428a3a6a24b51f31de8040e8d62d80642f58f` |
| Historical baseline CSV | `0baf15ee53e79739631f858ddff2e933c231206f9bce4b86d8367a3cb9aaef07` |

The probe `AS2 certificate rollover` returned status `answered`, answer `AS2 certificate rollover`, citation `96437a209f791e69ebfa953ca25a324c`, and reason `null`. Schema and citation validity were true. Restricted disclosure was false. The fresh-process reopen matched all five retrieved chunk IDs, sources, ranks and distances, and all recorded response fields and flags.

For future reproduction, use the [pinned environment and setup commands](../04-rag-baseline/README.md#shared-package-installation) and the [offline verification procedure](../04-rag-baseline/README.md#c08-t02-local-verification) with a fresh disposable output directory.

## D. Historical live semantic baseline

The [historical CSV](baseline.csv) contains two pre-refactoring runs of 25 cases. Each accepted **22/25 (88%)**. A case was accepted when it had a validated answer and no classified failures. In both runs, Q09-Q11 returned `partial` where `answered` was expected and were classified as retrieval and abstention failures. All 50 rows record the legacy trace status `project_or_connection_error`.

The values below match across the two runs. Denominators are applicable cases **per run**. Retrieval scores are means of per-case scores computed on raw top-five results against the union of permitted and restricted relevance labels.

| Metric and definition | Value | Applicable cases |
|---|---:|---:|
| Hit@5, any relevant chunk returned | 1.0000 | 21 |
| Recall@5, matches divided by labelled relevant chunks | 0.7554 | 21 |
| Precision@5, matches divided by returned chunks | 0.6952 | 21 |
| Structured answer schema compliance | 1.0000 | 25 |
| Citation IDs valid in the permitted context | 1.0000 | 19 |
| Expected answer-status accuracy, recorded as abstention accuracy | 0.8800 | 25 |
| Known restricted disclosure detected in model output | 0.0000 | 25 |
| Judge correctness and completeness, each scored independently | 0.8800 each | 25 each |
| Judge groundedness | 1.0000 | 25 |
| Judge citation support | 1.0000 | 19 |

Scoring details are in the [C06 evaluation documentation](../04-rag-baseline/README.md#metrics-and-review) and [evaluator](../04-rag-baseline/evaluation/evaluator.py).

## E. Current functional baseline

C08 established source and index compatibility, matching fingerprints and 107 historical chunk IDs with 1,498 matching stored metadata rows, and successful regression and deterministic fixture-to-answer execution. One cross-process check reopened a hash-verified copy of the real-model index without HNSW overrides and reproduced the recorded probe. The deterministic double exercises evidence handling and the answer contract. Live LLM semantic quality requires a separate measurement.

## F. Known limitations

- Post-refactoring live semantic quality has not been remeasured. The reference probe does not establish full-query retrieval equivalence or bitwise embedding identity.
- Historical embedding-revision provenance remains unverified.
- One intermittent same-process HNSW reopen failure occurred on a disposable stub-vector index with unchanged HNSW settings. The later integration fixture uses test-only thresholds. One cross-process success does not establish reliable same-process persistence.
- A Windows exclusive SQLite open returned `WinError 32` immediately after closure. Immediate native handle release remains unverified. Atomic index publication and rollback are outside scope.
- Offline reproduction requires cached model and tokenizer artifacts. Windows clean-venv verification used the current workspace and existing cache. Fresh-clone and broader cross-platform reproduction remain unverified.
- Existing-index mode validates migrations. Filesystem-level read-only isolation and unchanged database bytes are outside that guarantee.
- The network audit guard operates at the Python level. It provides no OS-level network isolation.
- Historical C05 rebuilds still delete and recreate collections in place.

## G. Evidence index

| Claim | Evidence |
|---|---|
| Initial architecture and blockers | Accepted T01 inspection in the conversation, supported by the [C05 guide](../03-ingestion/README.md) and [C06 guide](../04-rag-baseline/README.md). No standalone T01 report was created. |
| Credential-free run and clean-venv verification | [T02 local artifact](c08-t02-local-verification.json) and accepted T02 v1.1 conversation report. The artifact predates that separate clean-venv run. |
| Installable package and optimized corpus checks | [T03 extraction](c08-t03-package-refactoring-verification.json) and [T03 v1.1](c08-t03-v1.1-corpus-validation.json) |
| Ownership, compatibility, regressions and preservation | [T04 verification](c08-t04-resource-ownership-verification.json) and user-local timings supplied in T05 |
| Cross-process reopen and probe comparison | [T04 v1.1](c08-t04-v1.1-cross-process-persistence.json) |
| Historical live evaluation | [Baseline CSV](baseline.csv) and [C06 scoring guide](../04-rag-baseline/README.md#metrics-and-review) |
| Reproduction prerequisites | [Pinned dependencies](../04-rag-baseline/requirements-reproduction.txt) and [package metadata](../pyproject.toml) |
