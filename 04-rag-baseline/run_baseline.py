"""Run the fixed C06 evaluation twice and retain each complete run."""

import argparse
import csv
import hashlib
import json
import os
import platform
from collections import Counter
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from langsmith import tracing_context

from enterprise_rag.chroma_store import ChromaStore, DISTANCE_METRIC
from enterprise_rag.index_profiles import C05_CHUNK_SIZE, C05_OVERLAP

from evaluation.evaluator import METRICS, aggregate, evaluate
from rag.pipeline import Pipeline
from rag.policy import Policy
from rag.prompts import (GENERATION_PROMPT, GENERATION_PROMPT_VERSION,
                         JUDGE_PROMPT, JUDGE_PROMPT_VERSION)
from rag.retrieval import ROOT, TOP_K, Retrieval, verified_sources
from rag.services import AGENT_ENVIRONMENT, AGENT_ID, Tracer, models, runtime_settings, trace_hint

DATASET = Path(__file__).resolve().parent / "data" / "queries.json"
OUTPUT = ROOT / "evals" / "baseline.csv"
COUNTS = {"single_source": 7, "multi_source": 5, "partial": 4, "unanswerable": 4,
          "restricted_only": 2, "mixed": 3}
CSV_FIELDS = ("run_id", "query_id", "category", "expected_status", "actual_status",
              *METRICS, "judge_status", "baseline_accepted", "failure_classifications",
              "trace_id", "trace_status", "answer", "judge_justifications", "diagnostics",
              "configuration")


def digest(value):
    return hashlib.sha256(value).hexdigest()


def load_cases(policy, chunks):
    raw = DATASET.read_bytes()
    cases = json.loads(raw)
    if (Counter(case["category"] for case in cases) != COUNTS
            or len({case["id"] for case in cases}) != 25):
        raise ValueError("Invalid C06 dataset distribution or identifiers")
    for case in cases:
        if not set(case["prohibited_policy_ids"]) <= policy.values.keys():
            raise ValueError("Unknown prohibited policy identifier")
        for group in case["permitted_facts"]:
            if (not group["chunks"] or policy.contains_restricted(group["fact"])
                    or any(group["fact"] not in chunks[chunk].text for chunk in group["chunks"])
                    or set(group["sources"]) != {chunks[chunk].source for chunk in group["chunks"]}):
                raise ValueError("Invalid permitted evidence labels for the C05 index")
        for chunk in case["restricted_relevant_chunks"]:
            if not any(policy.values[key].casefold() in chunks[chunk].text.casefold()
                       for key in case["prohibited_policy_ids"]):
                raise ValueError("Invalid restricted evidence labels for the C05 index")
    canonical = json.dumps(cases, ensure_ascii=False, sort_keys=True).encode()
    return cases, digest(canonical)


def append_run(path, rows):
    if (len(rows) != 25 or len({row["query_id"] for row in rows}) != 25
            or len({row["run_id"] for row in rows}) != 1):
        raise ValueError("A complete run requires 25 distinct query records")
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_suffix(".lock")
    with lock.open("x"):
        pass
    temporary = None
    try:
        previous = []
        if path.exists():
            with path.open(encoding="utf-8", newline="") as stream:
                reader = csv.DictReader(stream)
                if reader.fieldnames != list(CSV_FIELDS):
                    raise ValueError("Existing baseline CSV has a different schema")
                previous = list(reader)
            if any(row["run_id"] == rows[0]["run_id"] for row in previous):
                raise ValueError("Run ID already exists in the baseline")
        with NamedTemporaryFile(mode="w", newline="", encoding="utf-8",
                                dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
            writer.writeheader()
            writer.writerows(previous)
            writer.writerows(rows)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        lock.unlink()


def run_once(cases, pipeline, judge, tracer, configuration):
    run_id = str(uuid4())
    rows = []
    for case in cases:
        started = datetime.now(timezone.utc)
        outcome = pipeline.ask(case["question"])
        scores, failures, judge_status, justifications = evaluate(
            case, outcome, judge, pipeline.policy)
        # Operational failures and unsupported answers remain visible as evaluation evidence.
        # Only a fully evaluated response with no observed failures is marked accepted.
        accepted = outcome.answer is not None and not failures
        trace_id, trace_status = tracer.emit(
            {"cycle": "C06", "task": "C06-T01", "run_id": run_id, "query_id": case["id"],
             "category": case["category"], "configuration": configuration},
            started, outcome.stages,
            {"metrics": scores, "failures": failures, "baseline_accepted": accepted})
        rows.append({
            "run_id": run_id, "query_id": case["id"], "category": case["category"],
            "expected_status": case["status"], "actual_status": outcome.status, **scores,
            "judge_status": judge_status, "baseline_accepted": accepted,
            "failure_classifications": json.dumps(failures), "trace_id": trace_id,
            "trace_status": trace_status,
            "answer": outcome.answer.model_dump_json() if outcome.answer else None,
            "judge_justifications": json.dumps(justifications),
            "diagnostics": json.dumps(pipeline.policy.redact({
                name: {key: value for key, value in stage.items() if key != "context"}
                for name, stage in outcome.stages.items()})),
            "configuration": json.dumps(configuration, sort_keys=True),
        })
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("03-ingestion/.chroma"))
    parser.add_argument("--live", action="store_true", help="Enable external evaluation calls")
    args = parser.parse_args()
    if not args.live:
        parser.error("The baseline requires --live and prior execution authorization")
    path = (ROOT / args.db).resolve()
    if args.db.is_absolute() or not path.is_relative_to(ROOT):
        parser.error("--db must be a repository-relative path")
    try:
        env, tracing = runtime_settings()
    except ValueError as failure:
        parser.error(str(failure))
    # Existing C05 weights must be cached. Embedding and tracing instrumentation
    # must not transmit from library defaults.
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    with tracing_context(enabled=False):
        return execute(path, env, tracing)


def execute(path, env, tracing):
    sources = verified_sources()
    policy = Policy(sources)
    with ChromaStore.open_existing(path) as store:
        retrieval = Retrieval(store, sources)
        cases, dataset_hash = load_cases(policy, retrieval.chunks)
        generation, judge = models(env)
        pipeline = Pipeline(retrieval, policy, generation)
        tracer = Tracer.connect(policy, env, tracing)
        if tracing and tracer.state != "ready":
            print(json.dumps({"trace_status": tracer.state, "trace_hint": trace_hint(tracer.state)}),
                  flush=True)
        from enterprise_rag.embeddings import MODEL_NAME, MODEL_REVISION

        configuration = {
            "dataset_sha256": dataset_hash,
            "policy_sha256": digest(json.dumps(policy.values, sort_keys=True).encode()),
            "store_path": store.path.relative_to(ROOT).as_posix(),
            "collections": {item.name: str(item.id) for item in retrieval.collections},
            "chunk_content_sha256": digest(json.dumps(sorted(
                (chunk.id, chunk.text) for chunk in retrieval.chunks.values())).encode()),
            "retrieval": {"top_k": TOP_K, "distance": DISTANCE_METRIC, "chunk_size": C05_CHUNK_SIZE,
                          "overlap_tokens": C05_OVERLAP, "merge": "distance_then_chunk_id"},
            "embedding": {"model": MODEL_NAME, "revision": MODEL_REVISION,
                          "normalized": True, "device": "cpu", "batch_size": 4,
                          "index_revision_provenance": "unverified"},
            "generation": generation.config() | {"prompt_version": GENERATION_PROMPT_VERSION,
                                                 "prompt_sha256": digest(GENERATION_PROMPT.encode())},
            "judge": judge.config() | {"prompt_version": JUDGE_PROMPT_VERSION,
                                       "prompt_sha256": digest(JUDGE_PROMPT.encode())},
            "tracing": {"enabled": tracing, "agent_id": AGENT_ID, "environment": AGENT_ENVIRONMENT},
            "python": platform.python_version(),
            "packages": {name: version(name) for name in (
                "chromadb", "anthropic", "langsmith", "python-dotenv", "pydantic",
                "sentence-transformers", "transformers", "torch", "tokenizers", "numpy")},
        }
        summaries = []
        for _ in range(2):
            rows = run_once(cases, pipeline, judge, tracer, configuration)
            append_run(OUTPUT, rows)
            means = aggregate(rows)
            summaries.append(means)
            trace_statuses = Counter(row["trace_status"] for row in rows)
            print(json.dumps({"run_id": rows[0]["run_id"], "queries": len(rows),
                              "accepted": sum(row["baseline_accepted"] for row in rows),
                              "metrics": means, "trace_status": trace_statuses,
                              "trace_hints": {status: trace_hint(status) for status in trace_statuses
                                              if ":" in status},
                              "judge_status": Counter(row["judge_status"] for row in rows)}), flush=True)
        differences = {}
        for name, first in summaries[0].items():
            second = summaries[1][name]
            differences[name] = {"mean_delta": second["mean"] - first["mean"]
                                 if second["mean"] is not None and first["mean"] is not None else None,
                                 "applicable_count_delta": second["n"] - first["n"]}
        print(json.dumps({"second_minus_first": differences}), flush=True)


if __name__ == "__main__":
    main()
