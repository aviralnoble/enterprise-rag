from copy import deepcopy

import pytest
from fastapi.exceptions import ResponseValidationError
from fastapi.testclient import TestClient

from app import main
from app.services.backend import TRANSACTIONS
from app.config import RateLimitSettings
from app.main import app
from app.core.rate_limit import SlidingWindowRateLimiter


@pytest.mark.parametrize(
    ("transaction_id", "protocol", "partner", "status", "error_code"),
    [
        ("TXN001", "AS2", "Partner_A", "FAILED", "MDN_TIMEOUT"),
        ("TXN002", "SFTP", "Partner_B", "SUCCESS", None),
        ("TXN003", "AS2", "Partner_C", "FAILED", "CONNECTION_ERROR"),
        ("TXN004", "SFTP", "Partner_A", "SUCCESS", None),
        ("TXN005", "AS2", "Partner_B", "FAILED", "SIGNATURE_ERROR"),
    ],
)
def test_query_returns_transaction(client, transaction_id, protocol, partner, status, error_code):
    response = client.post("/query", json={"transaction_id": transaction_id})

    assert response.status_code == 200
    assert response.json() == {
        "transaction_id": transaction_id,
        "protocol": protocol,
        "partner": partner,
        "status": status,
        "error_code": error_code,
    }


@pytest.mark.parametrize("transaction_id", ["TXN999", "txn001", "?" * 64, " TXN001 "])
def test_query_rejects_unknown_transaction(client, transaction_id):
    response = client.post("/query", json={"transaction_id": transaction_id})

    assert response.status_code == 404
    assert response.json() == {"detail": "Transaction not found"}


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"transaction_id": 123},
        {"transaction_id": True},
        {"transaction_id": None},
        {"transaction_id": ["TXN001"]},
        {"transaction_id": {"value": "TXN001"}},
        {"transaction_id": ""},
        {"transaction_id": " \t\n"},
        {"transaction_id": "x" * 65},
        {"transaction_id": "TXN001", "unexpected": True},
        ["TXN001"],
    ],
)
def test_query_rejects_invalid_body(client, body):
    response = client.post("/query", json=body)
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list)


def test_query_rejects_malformed_json(client):
    response = client.post(
        "/query", content='{"transaction_id":', headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 422


def test_query_is_read_only(client, monkeypatch):
    # This test queries every fixture twice in the same window.
    monkeypatch.setattr(main, "rate_limiter", SlidingWindowRateLimiter(RateLimitSettings(10, 10, 60)))
    original = deepcopy(TRANSACTIONS)

    for transaction_id in original:
        body = {"transaction_id": transaction_id}
        first = client.post("/query", json=body)
        second = client.post("/query", json=body)
        assert first.status_code == second.status_code == 200
        assert first.json() == second.json()

    assert TRANSACTIONS == original


def test_swagger_ui_is_available(client):
    assert client.get("/docs").status_code == 200


def test_invalid_backend_status_fails_response_validation(client, auth_headers, monkeypatch):
    async def invalid_lookup(_, **_simulation):
        return {**TRANSACTIONS["TXN001"], "status": "INVALID"}

    monkeypatch.setattr(main, "lookup_transaction", invalid_lookup)
    body = {"transaction_id": "TXN001"}

    with pytest.raises(ResponseValidationError) as error:
        client.post("/query", json=body)
    assert error.value.errors()[0]["loc"] == ("response", "status")

    with TestClient(app, headers=auth_headers, raise_server_exceptions=False) as http_client:
        response = http_client.post("/query", json=body)
        assert response.status_code == 500
        assert response.json() == {"detail": "Internal server error"}


def test_openapi_documents_query(client):
    response = client.get("/openapi.json")

    assert response.status_code == 200
    document = response.json()
    operation = document["paths"]["/query"]["post"]
    schemas = document["components"]["schemas"]
    request_body = operation["requestBody"]
    responses = operation["responses"]

    assert request_body["required"] is True
    assert request_body["content"]["application/json"]["schema"]["$ref"].endswith("/QueryRequest")
    request = schemas["QueryRequest"]
    assert set(request["properties"]) == {"transaction_id"}
    assert request["required"] == ["transaction_id"]
    assert request["additionalProperties"] is False
    identifier = request["properties"]["transaction_id"]
    assert identifier["type"] == "string"
    assert identifier["minLength"] == 1
    assert identifier["maxLength"] == 64
    assert "4096 bytes" in operation["description"]

    for code, model in (
        ("200", "QueryResponse"),
        ("404", "ErrorResponse"),
        ("413", "ErrorResponse"),
        ("422", "HTTPValidationError"),
        ("429", "ErrorResponse"),
        ("500", "ErrorResponse"),
        ("503", "ErrorResponse"),
    ):
        assert responses[code]["content"]["application/json"]["schema"]["$ref"].endswith(f"/{model}")

    result = schemas["QueryResponse"]
    assert set(result["required"]) == {"transaction_id", "partner", "protocol", "status", "error_code"}
    status_schema = result["properties"]["status"]["$ref"].rsplit("/", 1)[-1]
    assert set(schemas[status_schema]["enum"]) == {"SUCCESS", "FAILED"}
    assert {option["type"] for option in result["properties"]["error_code"]["anyOf"]} == {
        "string", "null"
    }
    assert schemas["ErrorResponse"]["required"] == ["detail"]
    assert schemas["ErrorResponse"]["properties"]["detail"]["type"] == "string"
    assert schemas["HTTPValidationError"]["properties"]["detail"]["type"] == "array"
