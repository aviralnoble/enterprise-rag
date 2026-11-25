# Enterprise RAG — Engineering Portfolio

Hands-on engineering projects exploring Retrieval-Augmented Generation (RAG), from vector retrieval fundamentals to ingestion, application architecture and evaluation.

The repository focuses on reproducible implementations, measurable results, architectural trade-offs and failure analysis, drawing on my enterprise B2Bi/EDI and MFT engineering background. Each numbered directory is an **independent learning cycle**, not a component of a single evolving application.

## Engineering Projects

| Cycle | Topic | Key Evidence | Details |
|---|---|---|---|
| C03 | Embeddings, Vector Search & Retrieval | 60 synthetic runbooks, 15 queries, Hit@1: 93.33%, MRR: 0.967; documented ranking failure | [01-retrieval](01-retrieval/README.md) |
| C04 | LangChain Abstractions & Trade-offs | Native Chroma vs LangChain over the same C03 collection; 15 queries, matching aggregate retrieval metrics, 8/8 C04 tests passed; framework overhead and compatibility analysis | [02-abstraction-comparison](02-abstraction-comparison/README.md) · [ADR](02-abstraction-comparison/ADR.md) |
| C05 | RAG Ingestion, Chunking & Source Lineage | 30 synthetic Markdown documents, 90 passage-labelled questions, nine Chroma collections; compared 256/512/1024-token chunks; 8 tests passed, deterministic rebuild and aggregate retrieval metrics reproduced; investigated a passage-retrieval failure | [03-ingestion](03-ingestion/README.md) |
| C06 | End-to-End RAG & Evaluation | 25 labelled queries across six categories, 22/25 accepted in each of two baseline runs (88%), 50 automated tests passed | [04-rag-baseline](04-rag-baseline/README.md) · [Baseline CSV](evals/baseline.csv) |

Further learning cycles will be added as implementation and review evidence becomes available.

## C06 — End-to-End RAG & Evaluation

`Question → vector retrieval → policy filtering → generation → response validation`

C06 embeds each question once with C05's GTE ModernBERT encoder. It searches three persisted 512-token Chroma collections and merges their cosine distances into a global top five. Before Claude sees the context, the policy removes restricted spans and preserves permitted text from the same chunks. After generation, the pipeline checks the response schema, verifies citation IDs against the permitted context, and blocks known restricted-value disclosures. Responses can be full answers, partial answers, or abstentions.

Deterministic Python checks measure retrieval, schema compliance, citation ID validity, response status and known disclosures. An LLM judge separately scores correctness, completeness, groundedness and semantic citation support. The manual runner presents the same evidence for human review with the judge bypassed. Redacted parent and stage traces are routed to the existing `enterprise-rag` LangSmith agent's Local environment.

Across both baseline runs, the disclosure check detected no known restricted values. Three representative queries were subsequently evaluated manually with successful live tracing. The [baseline CSV](evals/baseline.csv) preserves the original tracing failures. Multi-source retrieval misses can leave answers incomplete. Exact-span redaction can miss paraphrases and sensitive content outside the configured fixtures.

Run the local suite from the repository root:

```powershell
python -B -m pytest -p no:cacheprovider --basetemp "$env:TEMP/c06-$([guid]::NewGuid())" 04-rag-baseline/tests -q
```

Use the live commands after authorization with the credentials and agent settings in the [C06 README](04-rag-baseline/README.md):

```powershell
python -B 04-rag-baseline/run_baseline.py --live --db 03-ingestion/.chroma
python -B 04-rag-baseline/run_manual_evaluation.py --live
```

## Repository Structure

```text
enterprise-rag/
├── README.md
├── requirements.txt
├── .gitignore
├── 01-retrieval/
│   ├── README.md
│   ├── main.py
│   ├── retrieval.py
│   ├── evaluation.py
│   ├── data/
│   ├── tests/
│   └── results/
├── 02-abstraction-comparison/
│   ├── README.md
│   ├── ADR.md
│   ├── native_retriever.py
│   ├── langchain_retriever.py
│   ├── evaluate.py
│   └── tests/
├── 03-ingestion/
│   ├── README.md
│   ├── data/
│   │   ├── ds1-short/
│   │   ├── ds2-medium/
│   │   ├── ds3-long/
│   │   ├── manifest.json
│   │   └── questions.json
│   ├── src/
│   │   ├── ingest.py
│   │   ├── chunking.py
│   │   ├── embeddings.py
│   │   ├── preflight.py
│   │   └── evaluate.py
│   ├── tests/
│   └── results/
├── 04-rag-baseline/
│   ├── README.md
│   ├── rag/
│   ├── evaluation/
│   ├── config/
│   ├── data/
│   ├── tests/
│   ├── run_baseline.py
│   └── run_manual_evaluation.py
└── evals/
    └── baseline.csv
```

Each cycle documents its own implementation, tests, observed results, architectural decisions and limitations. C04 intentionally reuses C03's synthetic corpus and local persisted Chroma collection. C05 is self-contained and uses a separate synthetic corpus, embedding model and nine isolated collections. Persisted vector indexes and model caches are generated locally rather than treated as source artifacts.

Shared Python dependencies are maintained in the repository root; the local `.env` is not committed. Cycle-specific instructions and evaluation results belong in each cycle's README.

## Engineering Approach

**Design → Implement → Test → Evaluate → Document**

Results reflect the stated experimental conditions. In particular, C05's passage-containment retrieval metrics come from a small, repetitive synthetic corpus and a fixed top-five retrieval budget; they do not establish an optimal chunk size for production RAG. Synthetic experiments are not presented as evidence of production readiness.
