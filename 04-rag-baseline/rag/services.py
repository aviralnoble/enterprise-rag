"""Explicit Anthropic calls and redacted, manually constructed LangSmith runs."""

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

from anthropic import Anthropic, transform_schema
from dotenv import dotenv_values
from langsmith import Client, agent_address, utils as smith_errors
from langsmith.run_trees import RunTree
from pydantic import ValidationError
from requests import Session, exceptions as request_errors

from .retrieval import ROOT

AGENT_ID = "enterprise-rag"
AGENT_ENVIRONMENT = "local"
DEFAULT_MODEL = "claude-sonnet-5-5"
TIMEOUT = 60
SMITH_ENDPOINT = "https://api.smith.langchain.com"
SMITH_ENDPOINTS = {SMITH_ENDPOINT, "https://eu.api.smith.langchain.com"}

TRACE_HINTS = {
    "missing_api_key": "Set LANGSMITH_API_KEY in the repository .env or process environment.",
    "wrong_agent": "Set LANGSMITH_AGENT_ID to enterprise-rag.",
    "wrong_environment": "Set LANGSMITH_AGENT_ENVIRONMENT to local.",
    "unsupported_endpoint": "Use the US or EU LangSmith API URL for LANGSMITH_ENDPOINT.",
    "invalid_workspace": "Set LANGSMITH_WORKSPACE_ID to the existing agent's workspace UUID.",
    "endpoint_conflict": "Remove LANGSMITH_RUNS_ENDPOINTS for this single-agent destination.",
    "authentication": "Verify the API key is active and matches the LangSmith region.",
    "workspace_required": "Set LANGSMITH_WORKSPACE_ID for the organization-scoped key.",
    "permission_denied": "Verify the key has access to the existing agent and workspace.",
    "not_found": "Check the enterprise-rag agent and Local environment in the key's region and workspace.",
    "conflict": "Check that the existing agent is active and that legacy project settings are cleared.",
    "tls": "Check the certificate trust chain used by Python or the corporate proxy.",
    "proxy": "Check the Python process proxy settings and LangSmith access.",
    "timeout": "Check proxy and firewall access to the LangSmith API, then retry the probe.",
    "connection": "Check DNS, network connectivity and access to the configured LangSmith region.",
    "rate_limit": "Wait for the LangSmith limit to reset before retrying the probe.",
    "server_error": "Check LangSmith service availability before retrying the probe.",
    "invalid_response": "Check the LangSmith endpoint and SDK response compatibility.",
    "invalid_request": "Check the LangSmith client settings and request configuration.",
    "client_error": "Verify the installed LangSmith SDK and client environment.",
    "unexpected": "Verify client environment and SDK compatibility with a synthetic probe.",
}


def repository_environment():
    env = dotenv_values(ROOT / ".env", interpolate=False)
    env.update(os.environ)
    return env


def runtime_settings():
    env = repository_environment()
    if not env.get("ANTHROPIC_API_KEY"):
        raise ValueError("ANTHROPIC_API_KEY is required")
    tracing = (env.get("LANGSMITH_TRACING") or "").lower() in {"true", "1"}
    if tracing and not env.get("LANGSMITH_API_KEY"):
        raise ValueError("LANGSMITH_API_KEY is required when tracing is enabled")
    return env, tracing


@dataclass(frozen=True)
class Model:
    client: Anthropic
    identifier: str
    max_tokens: int

    def config(self):
        return {"model": self.identifier, "max_tokens": self.max_tokens,
                "timeout_seconds": TIMEOUT, "max_retries": 0,
                "structured_output": "json_schema"}

    def __call__(self, prompt, payload, schema):
        message = self.client.messages.create(
            model=self.identifier, max_tokens=self.max_tokens, system=prompt,
            messages=[{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
            output_config={"format": {"type": "json_schema", "schema": transform_schema(schema)}},
        )
        raw = "".join(block.text for block in message.content if block.type == "text")
        return raw, {"input_tokens": message.usage.input_tokens,
                     "output_tokens": message.usage.output_tokens}


def models(env):
    client = Anthropic(api_key=env["ANTHROPIC_API_KEY"], base_url="https://api.anthropic.com",
                       timeout=TIMEOUT, max_retries=0)
    return (Model(client, env.get("C06_GENERATION_MODEL") or DEFAULT_MODEL, 1024),
            Model(client, env.get("C06_JUDGE_MODEL") or DEFAULT_MODEL, 1024))


def trace_diagnostic(error):
    """Classify failures without copying exception text, headers, or response bodies."""
    seen = set()
    cause = error
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if isinstance(cause, request_errors.HTTPError) and cause.response is not None:
            response = cause.response
            if response.status_code == 403:
                try:
                    body = response.json()
                except ValueError:
                    body = None
                if (isinstance(body, Mapping)
                        and body.get("error") == "org_scoped_key_requires_workspace"):
                    return "workspace_required"
                return "permission_denied"
            code = {400: "invalid_request", 401: "authentication", 404: "not_found",
                    408: "timeout", 409: "conflict", 429: "rate_limit"}.get(response.status_code)
            if code:
                return code
            if response.status_code >= 500:
                return "server_error"
        if isinstance(cause, request_errors.SSLError):
            return "tls"
        if isinstance(cause, request_errors.ProxyError):
            return "proxy"
        if isinstance(cause, (request_errors.Timeout, TimeoutError)):
            return "timeout"
        if isinstance(cause, (ValidationError, json.JSONDecodeError)):
            return "invalid_response"
        cause = cause.__cause__ or cause.__context__
    for error_type, code in (
        (smith_errors.LangSmithAuthError, "authentication"),
        (smith_errors.LangSmithNotFoundError, "not_found"),
        (smith_errors.LangSmithConflictError, "conflict"),
        (smith_errors.LangSmithRequestTimeout, "timeout"),
        (smith_errors.LangSmithConnectionError, "connection"),
        (smith_errors.LangSmithRateLimitError, "rate_limit"),
        (smith_errors.LangSmithAPIError, "server_error"),
        (smith_errors.LangSmithUserError, "invalid_request"),
    ):
        if isinstance(error, error_type):
            return code
    return "unexpected"


def trace_hint(status):
    return TRACE_HINTS.get(status.rsplit(":", 1)[-1], TRACE_HINTS["unexpected"])


def surface_trace_conflict(response, **_):
    # The SDK treats run-create conflicts as duplicate IDs and suppresses them.
    # Agent ingestion can also return 409 for an archived destination.
    if response.status_code == 409:
        raise RuntimeError("LangSmith rejected the trace with a conflict") from (
            request_errors.HTTPError(response=response))
    return response


class Tracer:
    def __init__(self, policy, client=None, state="disabled", *, address=None):
        self.policy, self.client, self.state = policy, client, state
        self.address = address

    @classmethod
    def connect(cls, policy, env, enabled):
        if not enabled:
            return cls(policy)
        api_key = env.get("LANGSMITH_API_KEY")
        if not api_key or not api_key.strip():
            return cls(policy, state="configuration:missing_api_key")
        agent = (env.get("LANGSMITH_AGENT_ID") or "").strip()
        environment = (env.get("LANGSMITH_AGENT_ENVIRONMENT") or "").strip().lower()
        if agent != AGENT_ID:
            return cls(policy, state="configuration:wrong_agent")
        if environment != AGENT_ENVIRONMENT:
            return cls(policy, state="configuration:wrong_environment")
        if env.get("LANGSMITH_RUNS_ENDPOINTS"):
            return cls(policy, state="configuration:endpoint_conflict")
        endpoint = (env.get("LANGSMITH_ENDPOINT") or env.get("LANGCHAIN_ENDPOINT")
                    or SMITH_ENDPOINT).strip().rstrip("/")
        if endpoint not in SMITH_ENDPOINTS:
            return cls(policy, state="configuration:unsupported_endpoint")
        workspace = (env.get("LANGSMITH_WORKSPACE_ID") or "").strip()
        if workspace:
            try:
                workspace = str(UUID(workspace))
            except ValueError:
                return cls(policy, state="configuration:invalid_workspace")
        try:
            address = agent_address(agent, environment)
            session = Session()
            session.hooks["response"].append(surface_trace_conflict)
            client = Client(api_key=api_key.strip(), api_url=endpoint,
                            workspace_id=workspace or None,
                            session=session, auto_batch_tracing=False, timeout_ms=5000,
                            omit_traced_runtime_info=True, tracing_mode="langsmith",
                            tracing_sampling_rate=1.0)
        except Exception as failure:
            code = trace_diagnostic(failure)
            return cls(policy, state=f"client_setup:{'client_error' if code == 'unexpected' else code}")
        return cls(policy, client, "ready", address=address)

    def emit(self, metadata, started, stages, outputs):
        if self.client is None:
            return None, self.state
        if self.address is None:
            return None, "configuration:wrong_agent"
        tags = ["C06", "C06-T01", "rag-baseline", self.policy.redact(metadata["category"])]
        metadata = self.policy.redact(metadata)
        try:
            parent = RunTree(name="C06 query evaluation", project_name=None,
                             address=self.address, ls_client=self.client,
                             start_time=started, tags=tags, inputs={},
                             extra={"metadata": metadata}, outputs=self.policy.redact(outputs),
                             end_time=datetime.now(timezone.utc))
            parent.post()
        except Exception as failure:
            return None, f"parent_send_error:{trace_diagnostic(failure)}"
        begin = started
        first_failure = None
        for name, stage in stages.items():
            end = begin + timedelta(seconds=stage["latency_seconds"])
            try:
                child = parent.create_child(
                    name, start_time=begin, end_time=end,
                    inputs={}, outputs=self.policy.redact(stage),
                    extra={"metadata": metadata}, tags=tags)
                child.post()
            except Exception as failure:
                if first_failure is None:
                    first_failure = trace_diagnostic(failure)
            begin = end
        return str(parent.id), f"stage_send_error:{first_failure}" if first_failure else "sent"
