# C03 — Embeddings, Vector Search and Retrieval

## 1. Objective

This experiment investigates how dense vector retrieval behaves when searching synthetic enterprise MFT/EDI troubleshooting runbooks.

The primary objective is not simply to retrieve semantically similar documents, but to examine whether semantic similarity corresponds to operational relevance.

Three questions guide the experiment:

1. Can vector retrieval identify relevant incidents described using different terminology?
2. Can it distinguish operational failures with similar symptoms but different root causes?
3. When does an irrelevant document rank above the expected troubleshooting runbook?

This is a controlled, local learning experiment, not a production retrieval service or complete RAG application.

## 2. Experimental Design

| Parameter | Configuration |
|---|---|
| Document corpus | 60 synthetic MFT/EDI runbooks |
| Evaluation queries | 15 predefined queries |
| Retrieval engine | Chroma |
| Embedding model | Chroma default ONNX `all-MiniLM-L6-v2` |
| Distance metric | Cosine distance |
| Retrieval depth | Top 5 |
| Retrieval unit | One complete runbook |
| Chunking | None |
| Evaluation metrics | Hit@1, Hit@3, Hit@5, MRR |
| Output | CSV |
| Execution | Local Python |

### Corpus design

The 60 synthetic records are organized into three experimental groups:

| Group | Documents | Purpose |
|---|---:|---|
| Distinct incidents | 20 | Test retrieval of comparatively unambiguous operational failures |
| Semantically equivalent descriptions | 20 | Test differently worded descriptions of the same underlying issue |
| Confusable incidents | 20 | Test similar symptom terminology describing different underlying failures |

The corpus contains synthetic troubleshooting records involving enterprise file transfer, connectivity, authentication, certificates, acknowledgments and related operational scenarios.

Each runbook includes an ID, protocol, title, symptoms, root cause and resolution, along with experimental metadata.

### Embedding strategy

Each complete runbook is converted into one embedding input containing:

- Title
- Protocol
- Symptoms
- Root cause
- Resolution

Experiment-specific classification fields and diagnostic labels are excluded from embedding input to avoid directly introducing evaluation annotations into retrieval.

No document chunking is performed. Chunking and ingestion strategies are addressed in later roadmap cycles.

### Ground truth

The 15 test queries were defined before executing retrieval.

Each query includes one or more expected relevant document IDs and an explanation of their relevance.

Queries concerning equivalent incident descriptions may have multiple correct documents.

Relevance judgments are based on the operational meaning of each query and runbook, rather than Chroma similarity scores.

## 3. Architecture

The experiment follows a simple local execution path:

```text
Synthetic runbooks (JSON)
         |
         v
Corpus validation
         |
         v
Embedding model
         |
         v
Persistent Chroma collection
         |
         |
Predefined queries (JSON)
         |
         v
Query embedding + Top-5 retrieval
         |
         v
Ranked document IDs and distances
         |
         v
Ground-truth comparison
         |
         v
Hit@k and MRR calculation
         |
         v
CSV result files
```

### Component responsibilities

| Component | Responsibility |
|---|---|
| `main.py` | Orchestrates the experiment |
| `retrieval.py` | Validates documents, initializes Chroma and retrieves ranked results |
| `evaluation.py` | Evaluates rankings and exports CSV evidence |
| `data/mft_runbooks.json` | Synthetic source corpus |
| `data/test_queries.json` | Queries and predefined relevance labels |
| `tests/test_evaluation.py` | Deterministic evaluation unit tests |

The retrieval implementation does not access ground-truth relevance labels. Evaluation is handled separately.

### Index lifecycle

The experiment uses one persistent Chroma collection containing 60 documents.

The existing implementation initializes the collection when empty and reuses a populated collection with the expected document count.

There is no incremental synchronization, automatic refresh or document-update workflow.

The existing implementation does not verify content equality when reusing an index. Consequently, a new corpus with the same document count could produce stale results unless the old collection is deliberately cleared.

This limitation is acceptable for the fixed initial experiment but must be addressed when conducting experiments with modified documents.

## 4. Reproducing the Experiment

### Prerequisites

- Python environment compatible with the pinned Chroma dependency
- Dependencies from the repository-level `requirements.txt`
- Internet access for the initial download of the local embedding model, if it is not already cached

### Install dependencies

From the `enterprise-rag` repository root:

```powershell
python -m pip install -r requirements.txt
```

### Run unit tests

From `01-retrieval`:

```powershell
python -m unittest discover -s tests -v
```

### Run the retrieval experiment

From `01-retrieval`:

```powershell
python main.py
```

For the initial experiment, use an empty Chroma collection. The generated `chroma_db/` directory is excluded from Git.

The experiment generates:

- `results/retrieval_results.csv`
- `results/evaluation_summary.csv`

These files preserve observed retrieval evidence and are included in version control after review.

## 5. Evaluation Methodology

### Hit@k

Hit@k indicates whether at least one relevant document appears in the first k retrieved results.

\[
\operatorname{Hit@k}(q)=
\begin{cases}
1 & \text{if a relevant document appears within top }k\\
0 & \text{otherwise}
\end{cases}
\]

The experiment evaluates Hit@1, Hit@3 and Hit@5.

### Reciprocal Rank

Reciprocal Rank measures the position of the first relevant document:

\[
RR(q)=\frac{1}{r_q}
\]

where \(r_q\) is the rank of the first relevant document. If no relevant document is returned in the top five, RR is recorded as zero.

### Mean Reciprocal Rank

\[
MRR=\frac{1}{N}\sum_{q=1}^{N} RR(q)
\]

where \(N=15\) evaluation queries.

**Important limitation:** Hit@k and MRR measure whether a relevant document is retrieved and how early the first relevant document appears. They do not measure whether every relevant document was retrieved.

## 6. Observed Results

### Unit testing

Eight deterministic evaluation tests were executed successfully.

```text
Ran 8 tests in 0.013s

OK
```

These tests cover ranking calculations, multiple relevant documents, missing relevant documents, invalid expected IDs, aggregate metrics and CSV export.

### End-to-end execution

The experiment successfully loaded 60 documents, initialized the Chroma collection, executed all 15 queries and generated the expected CSV outputs.

The application exited with code 0.

### Aggregate retrieval metrics

| Metric | Observed result |
|---|---:|
| Hit@1 | 0.9333 |
| Hit@3 | 1.0000 |
| Hit@5 | 1.0000 |
| MRR | 0.9667 |

Fourteen queries retrieved a relevant document at rank 1.

For the remaining query, Q03, the first relevant document appeared at rank 2.

All 15 queries retrieved at least one relevant document within the first three results.

These findings describe the observed synthetic experiment only and cannot be generalized to production retrieval performance.

## 7. Retrieval Failure Analysis — Q03

### Query

> After our partner refreshed its SSH server fingerprint, our previously successful secure file connection warns of an unexpected server identity.

The expected relevant document was `D-006`, describing an SFTP host-key rotation.

### Observed rankings

| Rank | Document ID | Cosine distance | Relevant |
|---:|---|---:|---|
| 1 | E-05-B | 0.402947 | No |
| 2 | D-006 | 0.456586 | Yes |
| 3 | E-05-A | 0.492273 | No |
| 4 | C-04-A | 0.503937 | No |
| 5 | E-01-B | 0.528398 | No |

### Why rank 1 was operationally incorrect

`E-05-B` concerns an outdated client authentication credential rejected during SSH login.

`D-006` concerns a changed remote server host key that no longer matches the fingerprint trusted by the client.

Although both involve SSH identity and credentials, they represent different security mechanisms.

The query explicitly describes a changed server identity, making `D-006` the relevant troubleshooting resource.

### Interpretation

The higher-ranked irrelevant document had a lower cosine distance than the expected relevant document.

A plausible explanation is that their shared SSH and credential-related terminology influenced the embedding similarity more strongly than the distinction between client authentication and remote host verification.

This interpretation is based on observed ranking behaviour; the experiment does not establish the embedding model's internal reasoning.

### Architectural implication

**Semantic similarity is not equivalent to operational correctness.**

If an automated workflow selected only the first document, it could recommend rotating client authentication credentials when the actual issue concerned server host-key verification.

A downstream consumer examining the first three results would encounter the expected runbook.

The appropriate retrieval depth therefore depends partly on how the retrieved documents will be consumed.

No reranking or alternative retrieval mechanism was introduced in this experiment.

## 8. Secondary Observation — Equivalent Descriptions

Queries Q06–Q10 each had two predefined relevant documents.

Their observed relevant-document ranks were:

| Query | Relevant document ranks |
|---|---|
| Q06 | 1 and 5 |
| Q07 | 1 and 3 |
| Q08 | 1 and 2 |
| Q09 | 1 and 2 |
| Q10 | 1 and 2 |

All ten expected relevant documents appeared within the top-five results.

Q06 is noteworthy because its second relevant description appeared at rank 5 despite describing the same underlying operational issue as the first relevant document.

This illustrates that operational equivalence does not necessarily produce adjacent rankings in embedding space.

Under the experiment's Hit@k definition, Q06 remains successful at rank 1 because at least one relevant document was retrieved first.

## 9. Architectural Decisions and Trade-offs

| Decision | Rationale | Limitation |
|---|---|---|
| Dense retrieval only | Isolates vector retrieval behaviour | No comparison with lexical retrieval |
| Complete-document embeddings | Preserves diagnostic context | Additional text may dilute query-relevant signals |
| Fixed synthetic corpus | Enables controlled, repeatable evaluation | Limited real-world representativeness |
| Top-five retrieval | Exposes ranking position and distractors | Relevant documents may exist beyond top five |
| Local Chroma persistence | Simple local experimentation | No concurrent-user or distributed-operation testing |
| Predefined relevance labels | Prevents post-hoc adjustment of expectations | Human judgments can still contain errors |
| CSV evidence | Supports transparent analysis and reproducibility | Does not replace model/index configuration tracking |

The experiment intentionally avoids APIs, LLM-generated answers, cloud services, hybrid retrieval and ingestion orchestration.

## 10. Security, Reliability and Operational Considerations

### Security

All runbooks and queries are synthetic. No production customer files, credentials, private keys or proprietary incident logs are required.

The experiment does not implement authentication or tenant authorization because it operates locally on a single synthetic corpus.

Consequently, it provides no evidence of secure multi-tenant retrieval.

### Reliability

The implementation validates corpus size, required document fields, unique document IDs, query structure and relevance references.

Deterministic tests verify core evaluation calculations.

Index content freshness is not verified when an existing collection has the expected document count. This is a documented limitation.

### Reproducibility

The source corpus, query fixtures, evaluation code and CSV results are retained in Git.

The Chroma database and cached embedding-model artifacts are excluded.

Reproduction requires compatible dependencies and the same embedding model and configuration. The current experiment did not measure ranking stability across different package versions or model versions.

### Operational scope

No concurrency, availability, scaling, backup/recovery, latency benchmark or cost benchmark was performed.

The local experiment does not establish production readiness.

## 11. Limitations

1. The corpus contains only 60 synthetic documents.
2. Queries and documents were manually constructed for a controlled experiment.
3. Ground-truth labels were predefined but were not independently adjudicated by multiple reviewers.
4. No keyword, hybrid or reranking baseline was used.
5. No chunking experiment was performed.
6. The experiment uses Chroma's configured vector index without separately measuring ANN recall against exact nearest-neighbor search.
7. Hit@k and MRR do not fully characterize relevance when multiple documents are relevant.
8. No performance, scalability or cross-version reproducibility benchmark was conducted.
9. The existing index-reuse logic does not validate source-content freshness.

These limitations define the boundaries of the evidence rather than invalidate the experiment.

## 12. Conclusion

The C03 experiment demonstrated successful local indexing and retrieval of 60 synthetic MFT/EDI runbooks.

Across 15 predefined queries, Hit@1 was 93.33%, Hit@3 and Hit@5 were 100%, and MRR was approximately 0.967.

The most significant finding was Q03, where Chroma ranked a semantically related but operationally incorrect SSH authentication runbook above the correct server host-key troubleshooting document.

The experiment demonstrates why vector similarity scores must not be interpreted as guarantees of factual or operational relevance.

**The architectural lesson is that retrieval quality must be evaluated against the downstream task, not inferred from vector distance alone.**

The findings establish a foundational retrieval baseline for subsequent RAG engineering cycles, without claiming production-level reliability or retrieval generalizability.
