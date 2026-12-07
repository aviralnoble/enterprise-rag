"""Run selected C06 queries for manual semantic review."""

import argparse
import json
import os
import re
from contextlib import ExitStack
from datetime import datetime, timezone
from time import perf_counter
from uuid import uuid4

from langsmith import tracing_context

from enterprise_rag.chroma_store import ChromaStore

from evaluation.evaluator import DIMENSIONS, deterministic
from rag.pipeline import Pipeline
from rag.policy import Policy
from rag.retrieval import C05, Retrieval, verified_sources
from rag.services import Tracer, models, runtime_settings, trace_hint
from run_baseline import load_cases

DEFAULT_QUERY_IDS = ("C06-Q01", "C06-Q09", "C06-Q23")


def print_evidence(title, chunks):
    print(f"\n{title}")
    if not chunks:
        print("(none)")
    for chunk in chunks:
        print(f"\n--- {chunk['id']} | source {chunk['source']} ---")
        print(chunk["text"])


def run_queries(cases, dataset_hash, pipeline, generation, tracer):
    run_id = f"c06-manual-{uuid4()}"
    semantic = dict.fromkeys(DIMENSIONS, "manual/pending")
    incomplete = False
    for case in cases:
        query_id = case["id"]
        started = datetime.now(timezone.utc)
        outcome = pipeline.ask(case["question"])

        start = perf_counter()
        metrics = deterministic(case, outcome)
        outcome.record("deterministic_evaluation", start, metrics=metrics)

        generation_stage = outcome.stages.get("answer_generation", {})
        context = generation_stage.get("context", [])
        response = outcome.answer.model_dump() if outcome.answer else None
        cited_ids = set(response["citations"]) if response else set()
        cited_evidence = [chunk for chunk in context if chunk["id"] in cited_ids]
        trace_id, trace_status = tracer.emit(
            {
                "cycle": "C06", "task": "C06-T01", "run_id": run_id,
                "query_id": query_id, "category": case["category"],
                "mode": "manual_semantic_verification",
                "dataset_sha256": dataset_hash, "generation": generation.config(),
            },
            started,
            outcome.stages,
            {"deterministic_metrics": metrics, "semantic_evaluation": semantic},
        )

        report = {
            "run_id": run_id,
            "query_id": query_id,
            "question": case["question"],
            "expected_status": case["status"],
            "expected_permitted_facts": [group["fact"] for group in case["permitted_facts"]],
            "retrieved_chunks": outcome.retrieved,
            "generation_outcome": outcome.status,
            "generated_response": response,
            "deterministic_metrics": metrics,
            "generation_latency_seconds": generation_stage.get("latency_seconds"),
            "generation_token_usage": generation_stage.get("usage"),
            "semantic_evaluation": semantic,
            "trace": {"id": trace_id, "delivery_status": trace_status},
        }
        if trace_status != "sent":
            report["trace"]["hint"] = trace_hint(trace_status)
        if response is None or trace_status != "sent":
            incomplete = True

        print(f"\n{'=' * 20} {query_id} {'=' * 20}")
        print(json.dumps(pipeline.policy.redact(report), indent=2, ensure_ascii=True))
        print_evidence("Complete permitted context prepared for generation", context)
        print_evidence("Cited evidence from the permitted context", cited_evidence)
    return int(incomplete)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query_ids", nargs="*", metavar="QUERY_ID",
                        help="Labelled query IDs (default: C06-Q01 C06-Q09 C06-Q23)")
    parser.add_argument("--live", action="store_true",
                        help="Enable Anthropic generation and LangSmith trace delivery")
    args = parser.parse_args(argv)
    if not args.live:
        parser.error("Manual evaluation requires --live before external calls")
    query_ids = args.query_ids or DEFAULT_QUERY_IDS
    if any(not re.fullmatch(r"C06-Q[0-9]{2}", query_id) for query_id in query_ids):
        parser.error("Query IDs must use the format C06-QNN")
    if len(set(query_ids)) != len(query_ids):
        parser.error("Query IDs must be unique")
    try:
        env, tracing = runtime_settings()
    except ValueError as failure:
        parser.error(str(failure))
    if not tracing:
        parser.error("Manual evaluation requires LANGSMITH_TRACING=true")

    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    with tracing_context(enabled=False), ExitStack() as resources:
        try:
            sources = verified_sources()
            policy = Policy(sources)
            store = resources.enter_context(ChromaStore.open_existing(C05 / ".chroma"))
            retrieval = Retrieval(store, sources)
            cases, dataset_hash = load_cases(policy, retrieval.chunks)
        except Exception:
            parser.exit(1, "Manual evaluation setup failed. Check the C05 store, cached "
                           "embedding model and labelled dataset.\n")
        by_id = {case["id"]: case for case in cases}
        unknown = [query_id for query_id in query_ids if query_id not in by_id]
        if unknown:
            parser.error(f"Unknown labelled query IDs: {', '.join(unknown)}")
        tracer = Tracer.connect(policy, env, tracing)
        if tracer.state != "ready":
            parser.exit(1, f"{tracer.state}: {trace_hint(tracer.state)}\n")
        try:
            generation = models(env)[0]
        except Exception:
            parser.exit(1, "Anthropic client setup failed. Check the local API configuration.\n")
        return run_queries([by_id[query_id] for query_id in query_ids], dataset_hash,
                           Pipeline(retrieval, policy, generation), generation, tracer)


if __name__ == "__main__":
    raise SystemExit(main())
