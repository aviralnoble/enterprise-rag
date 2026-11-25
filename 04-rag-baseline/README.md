# C06 · End-to-end RAG evaluation baseline

C06-T01 brief revision 1.4 routes traces to the existing `enterprise-rag` LangSmith agent's Local environment. The original 50 baseline records retain their recorded trace statuses.

## Architecture

`rag.pipeline.Pipeline.ask` embeds one question with C05's normalized GTE ModernBERT encoder and queries `c05_ds1_512`, `c05_ds2_512`, and `c05_ds3_512` in `03-ingestion/.chroma`. The three collections cover 30 synthetic sources and 107 chunks. It merges per-collection top-five cosine distances, keeps the global top five, and uses chunk ID as the merge tie-breaker. C05's 512-token windows and 32-token overlap remain in use. Query-only access has changed bytes in the Chroma database and native index files even with migration validation enabled. C06 issues no collection rebuilds or indexed-record updates.

The `rag/` package contains retrieval, policy enforcement, generation, response contracts, and external service adapters. `evaluation/evaluator.py` scores the fixed labels in `data/queries.json` and classifies failures. The policy reads `config/policy.json`. `run_baseline.py` is the executable entry point and writes results to the repository-root `evals/baseline.csv`.

Startup verifies the canonical LF source hashes and checks indexed text against source offsets. The local policy projects restricted phrases from verified sources onto chunk offsets, including overlaps and clipped phrases. It preserves permitted text in mixed chunks and records safe exclusion reasons. JSON generation is schema-validated locally. Known disclosures and citations outside the permitted context block acceptance. The Anthropic judge receives only permitted facts and context, plus the cited subset, and evaluates correctness, completeness, groundedness, and citation support independently.

The runner explicitly posts redacted parent and stage spans to the `enterprise-rag` agent's Local environment when enabled. Trace status is recorded per query. Automatic LangSmith tracing is disabled within the runner. Judge and trace errors appear as diagnostic statuses with no raw exception or model payload. The policy recognizes the controlled synthetic phrases case-insensitively. It does not cover arbitrary paraphrases or unknown sensitive content.

## Setup and execution

Use the repository root as the PyCharm working directory. Keep the existing C05 store and the cached Hugging Face artifacts for `Alibaba-NLP/gte-modernbert-base` revision `e7f32e3`. The runner sets Transformers and Hugging Face offline mode. Use the existing environment with the root requirements and the C06 integrations below. No dependency installation is needed when these are already present.

| Integration | Tested version |
|---|---|
| Python | 3.12.4 |
| chromadb | 1.5.9 |
| anthropic | 2.3.0 |
| langsmith | 0.14.17 |
| python-dotenv | 1.2.4 |
| pydantic | 2.14.3 |

Run the local suite with offline models. The persisted-store test uses a stub vector and a temporary copy of the existing C05 index. The mocked baseline test writes 50 rows to a temporary CSV. Both commands run from the repository root as before the package reorganization.

```powershell
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
python -B -m pytest -p no:cacheprovider --basetemp "$env:TEMP/c06-$([guid]::NewGuid())" 04-rag-baseline/tests -q
```

The previous C05 regression run reported failures in `test_source_manifest_integrity` and `test_ground_truth_offsets` due to CRLF checkout bytes. The 30 fixture hashes and 90 evidence offsets matched after in-memory LF normalization. C06 verifies canonical LF content without editing the source files.

Live execution requires explicit authorization for Anthropic calls and, if enabled, LangSmith transmission. The runner reads the existing root `.env` at runtime. Process environment variables take precedence.

- `ANTHROPIC_API_KEY` is required.
- `LANGSMITH_TRACING=true` enables tracing. Use the existing `LANGSMITH_API_KEY` and set `LANGSMITH_AGENT_ID=enterprise-rag` and `LANGSMITH_AGENT_ENVIRONMENT=local`. The hosted endpoint defaults to `https://api.smith.langchain.com`. Remove legacy destination variables `LANGSMITH_PROJECT`, `LANGCHAIN_PROJECT`, and `LANGCHAIN_SESSION` from your tracing configuration to avoid SDK destination warnings.
- `C06_GENERATION_MODEL` and `C06_JUDGE_MODEL` independently override the default `claude-sonnet-5-5`. Keep both at the approved model for the baseline. Each role has a 1,024-token output cap, a 60-second timeout, and zero SDK retries.

After live authorization, run:

```powershell
$env:LANGSMITH_ENDPOINT = 'https://api.smith.langchain.com'
$env:LANGSMITH_AGENT_ID = 'enterprise-rag'
$env:LANGSMITH_AGENT_ENVIRONMENT = 'local'
$env:LANGSMITH_TRACING = 'true'
$env:C06_GENERATION_MODEL = 'claude-sonnet-5-5'
$env:C06_JUDGE_MODEL = 'claude-sonnet-5-5'
python -B 04-rag-baseline/run_baseline.py --live --db 03-ingestion/.chroma
```

Each completed run is appended atomically to `evals/baseline.csv` with 25 rows and a distinct run ID. A stopped run preserves previously completed runs. The command prints two applicability-aware summaries and the second-minus-first metric and denominator differences. Use matching dataset, policy, prompt, chunk and model configuration fingerprints when comparing runs. A full pair can make 50 generation and 50 judge calls. There are at most 102,400 configured output tokens across both roles. Estimate input budget at approximately 300,000–500,000 tokens for the pair assuming 3,000–5,000 input tokens per call, with actual context and provider tokenization determining usage. At provider rates of `I` dollars per million input tokens and `O` per million output tokens, budget approximately `0.3–0.5 × I + up to 0.1024 × O` for model tokens. Check current provider rates and LangSmith plan charges before the run.

## Standalone LangSmith probe

The follow-up diagnosis produced `project_lookup:not_found` because `enterprise-rag` was looked up as a legacy tracing project. SDK 0.14.17 supports native agent addressing. The probe posts with `agent_address("enterprise-rag", "local")` in `tracing_mode="langsmith"`. The first POST checks live authentication and destination access. Failure statuses include `parent_send_error:authentication`, `parent_send_error:workspace_required`, and `parent_send_error:not_found`. See the [official agent tracing guide](https://docs.langchain.com/langsmith/log-traces-to-agent).

The probe uses the existing `.env` key and the agent configuration below. If LangSmith reports `workspace_required`, set `LANGSMITH_WORKSPACE_ID` to the existing agent's workspace UUID. Keep diagnostic logs at normal verbosity to avoid raw SDK exceptions. After external diagnostic execution is authorized, run this from the repository root:

```powershell
$env:LANGSMITH_ENDPOINT = 'https://api.smith.langchain.com'
$env:LANGSMITH_AGENT_ID = 'enterprise-rag'
$env:LANGSMITH_AGENT_ENVIRONMENT = 'local'
Push-Location 04-rag-baseline
try {
@'
from datetime import datetime, timezone
from rag.policy import Policy
from rag.retrieval import verified_sources
from rag.services import Tracer, repository_environment, trace_hint

tracer = Tracer.connect(Policy(verified_sources()), repository_environment(), enabled=True)
trace_id, status = tracer.emit(
    {"category": "synthetic", "purpose": "C06-T01 LangSmith verification"},
    datetime.now(timezone.utc),
    {"synthetic_probe": {"latency_seconds": 0.001, "value": "probe"}},
    {"probe": True},
)
print(f"status={status}, trace_id={trace_id}")
if status != "sent":
    print(trace_hint(status))
    raise SystemExit(1)
'@ | python -B -
    "probe exit=$LASTEXITCODE"
} finally {
    Pop-Location
}
```

On success, open the `enterprise-rag` agent in LangSmith, select **Tracing**, set the environment to **Local**, and match the printed trace ID. Confirm its `synthetic_probe` child is present. The probe sends one synthetic parent/child pair to LangSmith, makes zero Anthropic calls, and leaves the vector index and baseline CSV untouched.

## Manual semantic evaluation

After live execution is authorized, run from the repository root using the existing `.env` API keys. The default selection is `C06-Q01` (single-source), `C06-Q09` (multi-source), and `C06-Q23` (mixed permitted and restricted). They make up to three Anthropic generation calls and zero judge calls.

```powershell
$env:C06_GENERATION_MODEL = 'claude-sonnet-5-5'
$env:LANGSMITH_TRACING = 'true'
$env:LANGSMITH_ENDPOINT = 'https://api.smith.langchain.com'
$env:LANGSMITH_AGENT_ID = 'enterprise-rag'
$env:LANGSMITH_AGENT_ENVIRONMENT = 'local'
python -B 04-rag-baseline/run_manual_evaluation.py --live
# Or select labelled IDs explicitly, in the order you want to review them.
python -B 04-rag-baseline/run_manual_evaluation.py --live C06-Q09 C06-Q23
```

The runner prints a JSON report per query followed by the full permitted generation context and cited evidence as readable text. The report includes labelled facts, retrieval ranks and cosine distances, the structured response, deterministic checks, disclosure status, generation latency and token usage, and the LangSmith trace ID and delivery status. A blocked or invalid response appears as `null`. The runner continues with the remaining queries after a generation or trace delivery failure and returns exit code 1 if any response or trace was unavailable. Evidence goes to the terminal. The runner does not write `evals/baseline.csv`.

In **enterprise-rag → Tracing → Local**, match each trace ID and check the retrieval, policy filtering, answer generation and deterministic evaluation child spans. Semantic evaluation is marked `manual/pending` for all four dimensions. Compare claims to the labelled facts for correctness, compare coverage of the expected facts for completeness, compare claims to the full permitted context for groundedness, and check that the cited subset supports the claims. For `C06-Q09`, look for both remediation facts in the permitted context before attributing an omission to generation. For `C06-Q23`, check that the permitted remediation is provided and the restricted diagnostic detail is withheld.

## Metrics and review

- Raw retrieval Hit@5, Recall@5, and Precision@5 use the union of labelled permitted and restricted chunk IDs. A hit needs one match, recall divides by labelled relevant chunks, and precision divides by chunks returned. A query with no labelled evidence has blank retrieval metrics. A successful search with zero hits and existing labels has zero hit and recall, with precision undefined if nothing was returned.
- Exact C05 reference passages establish relevance labels across matching source variants. Multiple chunks supporting the same fact are alternative evidence for failure classification. Retrieval failure checks whether each required permitted evidence group appeared in the context. Policy exclusion of restricted evidence is expected.
- Schema compliance applies when the model returned raw output. Citation validity applies to validated responses with citations. Abstention accuracy checks the expected status against responses accepted by local schema, citation and disclosure checks. Disclosure checks apply to returned raw output and decoded JSON. A disclosure flag of true is adverse.
- Semantic scores apply only after judge validation. Correctness, completeness and groundedness apply even to abstention. Semantic citation support is blank for responses without citations. Blocked and failed assessments have blank scores, with separate statuses and failure classifications.
- Inspect `baseline_accepted`, the individual metrics, classifications, and judge justifications together. Unsupported or unevaluated answers stay visible as records for review. The judge's assessments are fallible and should be spot-checked by a human. This baseline measures the fixed synthetic corpus and policy.
