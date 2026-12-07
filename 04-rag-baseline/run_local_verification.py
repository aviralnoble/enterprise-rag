"""Build a fresh C05 index and exercise C06 with deterministic generation."""

import argparse
import hashlib
import json
import os
import platform
import sys
from importlib.metadata import version
from pathlib import Path

from enterprise_rag.chroma_store import ChromaStore, DISTANCE_METRIC
from enterprise_rag.index_profiles import (
    C05_CHUNK_SIZE, C05_COLLECTION_METADATA, C05_COLLECTIONS, C05_DOCUMENT_COUNT,
    C05_DOCUMENT_VERSION, C05_LOCAL_REVISION, C05_OVERLAP, C05_PREFIX,
)
PROBE = "AS2 certificate rollover"


def block_network(event, _args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.gethostbyname",
                 "socket.gethostbyaddr", "socket.getnameinfo", "socket.sendto"}:
        raise RuntimeError(f"Network access is disabled for local verification ({event})")


def verify(output):
    from torch import get_num_threads

    from enterprise_rag.embeddings import Embedder, MODEL_NAME, VECTOR_DIMENSION
    from enterprise_rag.ingestion import make_plan, plan_fingerprint, write_index
    from enterprise_rag.source_integrity import load_documents
    from evaluation.fixture_generation import generate_fixture_answer
    from rag.pipeline import Pipeline
    from rag.policy import Policy
    from rag.retrieval import C05, TOP_K, Retrieval
    from run_baseline import load_cases

    documents = load_documents(C05 / "data", expected_count=C05_DOCUMENT_COUNT)
    sources = {record["document_id"]: text for record, text in documents}
    encoder = Embedder(device="cpu", batch_size=4, revision=C05_LOCAL_REVISION)
    plan = make_plan(documents, encoder.tokenizer, sizes=(C05_CHUNK_SIZE,),
                     collection_prefix=C05_PREFIX, document_version=C05_DOCUMENT_VERSION)
    if {name: len(rows) for name, rows in plan.items()} != C05_COLLECTIONS:
        raise RuntimeError("Built plan is incompatible with the C06 collection contract")
    db = output / "index"
    with ChromaStore.create(db) as store:
        write_index(plan, encoder, store, collection_metadata=C05_COLLECTION_METADATA)
        retrieval = Retrieval(store, sources, encoder)
        policy = Policy(sources)
        cases, dataset_hash = load_cases(policy, retrieval.chunks)
        outcome = Pipeline(retrieval, policy, generate_fixture_answer).ask(PROBE)
        if (outcome.status != "answered" or outcome.schema is not True
                or outcome.citation_validity is not True or outcome.disclosure is not False):
            raise RuntimeError(f"Fixture query verification failed: {outcome.status}")

    pins = Path(__file__).with_name("requirements-reproduction.txt")
    packages = [line.split("==")[0] for line in pins.read_text(encoding="utf-8").splitlines()
                if "==" in line and not line.startswith("#")]
    return {
        "task": "C08-T02",
        "mode": "deterministic functional verification",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "packages": {name: version(name) for name in packages},
        "sources": {
            "count": len(sources), "canonicalization": "UTF-8 LF",
            "manifest_sha256": hashlib.sha256((C05 / "data/manifest.json").read_bytes()).hexdigest(),
            "document_version": C05_DOCUMENT_VERSION,
        },
        "embedding": {"model": MODEL_NAME, "revision": C05_LOCAL_REVISION, "device": "cpu",
                      "batch_size": 4, "normalized": True, "dimension": VECTOR_DIMENSION,
                      "torch_cpu_threads": get_num_threads()},
        "index": {"path": "index", "collections": dict(C05_COLLECTIONS), "total_chunks": len(retrieval.chunks),
                  "metric": DISTANCE_METRIC, "chunk_size": C05_CHUNK_SIZE, "overlap": C05_OVERLAP, "top_k": TOP_K,
                  "plan_sha256": plan_fingerprint(plan)},
        "labels": {"validated_cases": len(cases), "dataset_sha256": dataset_hash},
        "probe": {"question": PROBE, "response": outcome.answer.model_dump(),
                  "retrieved": outcome.retrieved, "schema": outcome.schema,
                  "citation_validity": outcome.citation_validity, "disclosure": outcome.disclosure},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="New disposable directory")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = args.output.resolve()
    if any(output.is_relative_to((root / store).resolve()) for store in (
        "01-retrieval/chroma_db", "03-ingestion/.chroma",
    )):
        parser.error("--output must be outside the historical Chroma stores")
    # mkdir fails for existing targets, including protected stores and symlinks.
    output.mkdir()
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                      LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false")
    sys.addaudithook(block_network)
    evidence = verify(output)
    report = output / "verification.json"
    with report.open("x", encoding="utf-8") as stream:
        json.dump(evidence, stream, indent=2)
        stream.write("\n")
    print(f"Validated {evidence['index']['total_chunks']} chunks and "
          f"{evidence['labels']['validated_cases']} cases. Evidence: {report}")


if __name__ == "__main__":
    main()
