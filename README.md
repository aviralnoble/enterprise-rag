# Enterprise RAG

Enterprise RAG helps developers and architectural reviewers ask questions about synthetic B2Bi/EDI and managed file transfer (MFT) runbooks and evaluate the evidence behind the answers. It is an engineering portfolio built around reproducible retrieval, source lineage and failure analysis, drawing on my enterprise B2Bi/EDI and MFT experience.

## What it does

- Verifies a synthetic Markdown corpus against its manifest and builds token-bounded chunks with stable IDs and source offsets.
- Embeds documents and queries locally and searches embedded Chroma collections.
- Filters known restricted fixture phrases before constructing generation context. Validates structured answers, status and citations against the permitted context.
- Evaluates labelled cases with deterministic checks and, in the historical hosted path, a separate semantic judge. The offline path uses a context-dependent generation double to exercise the answer contract.

## Architecture

C05 validates and chunks source documents, produces local embeddings, and writes to an application-owned Chroma store. C06 merges cosine results across three 512-token collections, keeps the global top five, applies policy, and validates the resulting answer and citations. The offline verifier builds a disposable index and queries it from the same validated source snapshot. The hosted runners use Anthropic for generation and, in automated evaluation, for judging. LangSmith receives redacted traces when configured for the hosted workflow.

[C4 system context](docs/architecture/c4-context.md) - [ADR-001: Foundation architecture](docs/adrs/ADR-001-foundation-architecture.md)

## Repository organization

| Location | Purpose |
|---|---|
| [01-retrieval](01-retrieval/README.md) - C03 | Whole-document retrieval over 60 synthetic runbooks and 15 labelled queries. |
| [02-abstraction-comparison](02-abstraction-comparison/README.md) - C04 | Native Chroma and LangChain comparison using the C03 corpus and index. [C04 retrieval ADR](02-abstraction-comparison/ADR.md) |
| [03-ingestion](03-ingestion/README.md) - C05 | Ingestion and lineage for a separate 30-document corpus. Historical experiments compare three chunk sizes across nine collections. |
| [04-rag-baseline](04-rag-baseline/README.md) - C06 | RAG pipeline, hosted evaluation runners and offline verification. Consumes three C05 collections. |
| [src/enterprise_rag](src/enterprise_rag/__init__.py) | Shared installable source-integrity, chunking, embedding, ingestion and Chroma ownership code. |
| [05-fastapi-service-boundaries](05-fastapi-service-boundaries/README.md) - C07 | Standalone synthetic transaction lookup API, outside the RAG system. |
| [evals](evals/c08-foundation-baseline.md) | Historical hosted results and the accepted C08 functional baseline. |

## Getting started

The verified environment is **Windows x64 CPython 3.12.4** with Chroma **1.5.9** and the [113-pin dependency set](04-rag-baseline/requirements-reproduction.txt). From the repository root, prepare the selected Python environment and install the shared package using the [C06 setup commands](04-rag-baseline/README.md#shared-package-installation). The scripts, fixtures and policy files are used from the checkout. The model cache must contain the tokenizer and weights for `Alibaba-NLP/gte-modernbert-base` at revision `e7f32e3c00f91d699e8c43b53106206bcc72bb22`. See the [cache and offline setup instructions](04-rag-baseline/README.md#c08-t02-local-verification) for first-time preparation.

With those prerequisites available, use the selected interpreter from the repository root:

```powershell
$env:OMP_NUM_THREADS = '4'
$out = Join-Path $env:TEMP "c08-local-$([guid]::NewGuid())"
python -B 04-rag-baseline/run_local_verification.py --output $out
Get-Content -LiteralPath (Join-Path $out 'verification.json')
```

The runner enables offline model loading and requires a new output directory. No hosted credentials are needed. Expect 30 validated sources, 107 chunks, 25 resolved cases and an `answered` fixture probe. Editable and regular package installations were verified. Complete offline real-model execution using a regular package installation remains unverified and is deferred beyond C08.

## Testing and evaluation

Use the prepared environment and cached tokenizer. The full C06 suite builds a disposable index for storage and retrieval coverage, using stub vectors. The selected setup needs no historical store.

```powershell
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:ANONYMIZED_TELEMETRY = 'False'
python -B -m pytest -p no:cacheprovider 03-ingestion/tests -q
python -B -m pytest -p no:cacheprovider 04-rag-baseline/tests -q
```

- **Historical C06 hosted semantic evaluation:** two runs, each with **22/25 accepted cases**. [Historical CSV](evals/baseline.csv)
- **Current C08 functional verification:** **91 unique regression tests** across C05 and C06, plus deterministic fixture-to-answer execution with real local embeddings and retrieval. The reference probe also matched after one cross-process reopen. [Consolidated baseline](evals/c08-foundation-baseline.md)

## Security and limitations

The fixture policy masks known restricted phrases, and local validation rejects malformed answers, invalid citations and known restricted output. These controls cover the synthetic policy cases. The offline runner guards selected Python socket operations. OS-level network isolation and general-purpose disclosure prevention are outside that coverage.

Existing-index mode validates Chroma migrations. It does not guarantee unchanged database bytes or filesystem-level read-only access. Historical C05 rebuilds replace collections in place. Atomic publication, rollback and distributed coordination remain deferred. The evidence records an intermittent same-process HNSW reopen failure and an exclusive Windows file-open failure immediately after closure.

The corpus is synthetic. Post-refactoring hosted semantic quality, retrieval equivalence across all queries, historical embedding-revision provenance, fresh-clone reproduction, cross-platform reproduction and production readiness remain unverified. [Baseline limitations](evals/c08-foundation-baseline.md#f-known-limitations)
