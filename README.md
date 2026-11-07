# Enterprise RAG — Engineering Portfolio

Hands-on engineering projects exploring Retrieval-Augmented Generation (RAG), from vector retrieval fundamentals to application architecture and evaluation.

The repository focuses on reproducible implementations, measurable results, architectural trade-offs and failure analysis, drawing on my enterprise B2Bi/EDI and MFT engineering background.

## Engineering Projects

| Cycle | Topic | Key Evidence | Details |
|---|---|---|---|
| C03 | Embeddings, Vector Search & Retrieval | 60 synthetic runbooks, 15 queries, Hit@1: 93.33%, MRR: 0.967; documented ranking failure | [01-retrieval](01-retrieval/README.md) |

Additional projects will be included as they are implemented and reviewed.

## Repository Structure

```text
enterprise-rag/
├── README.md
├── requirements.txt
├── .gitignore
└── 01-retrieval/
    ├── README.md
    ├── main.py
    ├── retrieval.py
    ├── evaluation.py
    ├── data/
    ├── tests/
    └── results/
```

Each project contains its implementation, test fixtures, experimental evidence and detailed documentation.

Shared Python dependencies are maintained at the repository root.

## Engineering Approach

**Design → Implement → Test → Evaluate → Document**

Results reflect the stated experimental conditions. Synthetic experiments are not presented as evidence of production readiness.
