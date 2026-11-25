import json
import warnings
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from langsmith import Client
from requests import Response, Session, exceptions
from requests.hooks import dispatch_hook

from rag.services import AGENT_ENVIRONMENT, AGENT_ID, Tracer, trace_hint


class SyntheticPolicy:
    def redact(self, value):
        return value


def emit(tracer, stages=None):
    return tracer.emit({"category": "synthetic"}, datetime.now(timezone.utc),
                       stages or {}, {"probe": True})


@pytest.fixture
def settings(monkeypatch):
    for name in ("LANGSMITH_ENDPOINT", "LANGCHAIN_ENDPOINT", "LANGSMITH_RUNS_ENDPOINTS",
                 "LANGSMITH_WORKSPACE_ID", "LANGSMITH_PROJECT", "LANGSMITH_AGENT_ID",
                 "LANGSMITH_AGENT_ENVIRONMENT", "LANGSMITH_TRACING_MODE"):
        monkeypatch.delenv(name, raising=False)
    return {"LANGSMITH_API_KEY": "lsv2_mock_credential", "LANGSMITH_AGENT_ID": AGENT_ID,
            "LANGSMITH_AGENT_ENVIRONMENT": AGENT_ENVIRONMENT}


def mock_response(url, status, payload):
    response = Response()
    response.url = url
    response.status_code = status
    response._content = json.dumps(payload).encode()
    return response


@pytest.mark.parametrize(("status", "body", "result"), [
    (401, {"error": "invalid token"}, "authentication"),
    (403, {"error": "org_scoped_key_requires_workspace"}, "workspace_required"),
    (403, {"error": "access denied"}, "permission_denied"),
    (404, {"error": "no route"}, "not_found"),
    (409, {"error": "archived"}, "conflict"),
])
def test_agent_errors_through_installed_sdk(monkeypatch, settings, status, body, result):
    def request(self, method, url, **kwargs):
        assert method == "POST" and url == "https://api.smith.langchain.com/runs"
        assert kwargs["headers"]["x-api-key"] == settings["LANGSMITH_API_KEY"]
        response = mock_response(url, status, {"private": "synthetic secret", **body})
        return dispatch_hook("response", self.hooks, response)

    monkeypatch.setattr(Session, "request", request)
    tracer = Tracer.connect(SyntheticPolicy(), settings, True)
    assert tracer.state == "ready"
    trace_id, diagnostic = emit(tracer)
    assert trace_id is None and diagnostic == f"parent_send_error:{result}"
    assert settings["LANGSMITH_API_KEY"] not in trace_hint(diagnostic)
    assert "synthetic secret" not in trace_hint(diagnostic)


def test_installed_sdk_routes_parent_and_child_to_agent(monkeypatch, settings):
    workspace_id = str(uuid4())
    settings.update(LANGSMITH_ENDPOINT="https://api.smith.langchain.com/",
                    LANGSMITH_WORKSPACE_ID=workspace_id, LANGSMITH_PROJECT="stale-project",
                    LANGSMITH_AGENT_ENVIRONMENT="LOCAL")
    requests = []

    def request(self, method, url, **kwargs):
        requests.append((method, url, kwargs))
        return mock_response(url, 201, {})

    monkeypatch.setattr(Session, "request", request)

    with warnings.catch_warnings():
        warnings.filterwarnings("error", category=FutureWarning, message=".*otel_enabled.*")
        tracer = Tracer.connect(SyntheticPolicy(), settings, True)
    assert tracer.state == "ready"
    assert isinstance(tracer.client, Client)
    trace_id, status = emit(tracer, {"probe": {"latency_seconds": 0.001}})
    assert status == "sent"
    assert [(method, url) for method, url, _ in requests] == [
        ("POST", "https://api.smith.langchain.com/runs"),
        ("POST", "https://api.smith.langchain.com/runs"),
    ]
    assert requests[0][2]["headers"]["X-Tenant-Id"] == workspace_id
    parent, child = [json.loads(args["data"]) for _, _, args in requests]
    assert parent["id"] == trace_id and child["parent_run_id"] == trace_id
    for row in (parent, child):
        assert row["trace_id"] == trace_id
        assert row["address"] == "lrn:agents/enterprise-rag/environments/local"
        assert row.get("session_id") is None and row.get("session_name") is None


@pytest.mark.parametrize(("overrides", "status"), [
    ({"LANGSMITH_API_KEY": " "}, "missing_api_key"),
    ({"LANGSMITH_AGENT_ID": ""}, "wrong_agent"),
    ({"LANGSMITH_AGENT_ID": "another-agent"}, "wrong_agent"),
    ({"LANGSMITH_AGENT_ENVIRONMENT": ""}, "wrong_environment"),
    ({"LANGSMITH_AGENT_ENVIRONMENT": "production"}, "wrong_environment"),
    ({"LANGSMITH_ENDPOINT": "https://unapproved.example"}, "unsupported_endpoint"),
    ({"LANGSMITH_WORKSPACE_ID": "invalid"}, "invalid_workspace"),
    ({"LANGSMITH_RUNS_ENDPOINTS": "unapproved"}, "endpoint_conflict"),
])
def test_invalid_configuration_stops_before_client(monkeypatch, settings, overrides, status):
    def no_client(**_):
        pytest.fail("Configuration attempted to create a client")

    monkeypatch.setattr("rag.services.Client", no_client)
    tracer = Tracer.connect(None, settings | overrides, True)
    assert tracer.state == f"configuration:{status}"


def test_transport_failure_redacts_sdk_exception(monkeypatch, settings):
    class Unavailable:
        def create_run(self, **_):
            raise exceptions.SSLError("private certificate detail")

    monkeypatch.setattr("rag.services.Client", lambda **_: Unavailable())
    tracer = Tracer.connect(SyntheticPolicy(), settings, True)
    assert emit(tracer) == (None, "parent_send_error:tls")
    assert "private certificate detail" not in trace_hint("parent_send_error:tls")
