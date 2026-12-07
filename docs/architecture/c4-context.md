# Enterprise RAG system context

```mermaid
C4Context
    title System context for Enterprise RAG

    Person(developer, "Developer / evaluator", "Builds fixture indexes, asks runbook questions and reviews evaluation evidence.")
    System(rag, "Enterprise RAG", "Indexes synthetic B2Bi/MFT runbooks and evaluates evidence-backed answers.")
    System_Ext(anthropic, "Anthropic", "Hosted model API for answer generation and automated semantic judging.")
    System_Ext(langsmith, "LangSmith", "Hosted trace destination for redacted run and stage evidence.")

    Rel(developer, rag, "Builds indexes, submits questions and evaluates results", "Local CLI")
    Rel(rag, anthropic, "Requests answers and automated semantic judgments in hosted runs", "HTTPS")
    Rel(rag, langsmith, "Sends redacted traces when enabled for automated evaluation and for manual review", "HTTPS")
```

**Legend.** A person operates the system. The in-scope software system contains the local embedding capability, synthetic corpus and embedded Chroma persistence. External software systems are hosted integrations. Arrows show the direction of each interaction.

- The offline verifier uses cached embedding assets and a deterministic generation double. It makes no hosted inference or trace calls. Model artifact acquisition is a setup prerequisite when the cache is empty.
- The automated C06 runner calls Anthropic for generation and judging. The manual runner calls Anthropic for generation and leaves semantic review to the evaluator. LangSmith tracing is optional for automated evaluation and required by the manual runner. The arrows describe implemented integrations. The historical baseline records trace delivery errors, and the C08 evidence covers offline verification.
- The C07 transaction lookup API is a separate application outside this context.

[Repository overview](../../README.md) - [C06 execution paths](../../04-rag-baseline/README.md) - [Consolidated evidence](../../evals/c08-foundation-baseline.md)
