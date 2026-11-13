# Enterprise RAG — Engineering Portfolio

Hands-on engineering projects exploring Retrieval-Augmented Generation (RAG), from vector retrieval fundamentals to application architecture and evaluation.

The repository focuses on reproducible implementations, measurable results, architectural trade-offs and failure analysis, drawing on my enterprise B2Bi/EDI and MFT engineering background.

## Engineering Projects

| Cycle | Topic | Key Evidence | Details |
|---|---|---|---|
| C03 | Embeddings, Vector Search & Retrieval | 60 synthetic runbooks, 15 queries, Hit@1: 93.33%, MRR: 0.967; documented ranking failure | [01-retrieval](01-retrieval/README.md) |
| C04 | LangChain Abstractions & Trade-offs | Native Chroma vs LangChain over the same C03 collection; 15 queries, matching aggregate retrieval metrics, 8/8 C04 tests passed; framework overhead and compatibility analysis | [02-abstraction-comparison](02-abstraction-comparison/README.md) · [ADR](02-abstraction-comparison/ADR.md) |

Further projects will be added as implementation and review evidence becomes available.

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
└── 02-abstraction-comparison/
    ├── README.md
    ├── ADR.md
    ├── native_retriever.py
    ├── langchain_retriever.py
    ├── evaluate.py
    └── tests/
```

Each cycle documents its implementation, tests, observed results, architectural decisions, and limitations. C04 reuses C03’s synthetic corpus and local persisted Chroma collection; the collection is Git-ignored and can be reconstructed using the C03 instructions.

Shared Python dependencies are maintained at the repository root.

## Engineering Approach

**Design → Implement → Test → Evaluate → Document**

Results reflect the stated experimental conditions. Synthetic experiments are not presented as evidence of production readiness.
