import json

import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import ConsumerCredentials


KEY_A_ENV = "QUERY_API_KEY_CONSUMER_A"
KEY_B_ENV = "QUERY_API_KEY_CONSUMER_B"
QUERY = {"transaction_id": "TXN001"}


@pytest.mark.parametrize("value", [None, "", " \t", "invalid-test-key", b"\xff"])
def test_unauthorized_contract_and_no_lookup(monkeypatch, value):
    async def unexpected_lookup(*args, **kwargs):
        pytest.fail("Unauthorized request reached the backend")

    monkeypatch.setattr(main, "lookup_transaction", unexpected_lookup)
    headers = {} if value is None else {"X-API-Key": value}
    response = TestClient(main.app).post("/query", json=QUERY, headers=headers)
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid or missing API key"}
    assert response.headers["WWW-Authenticate"] == "APIKey"


@pytest.mark.parametrize("name", [KEY_A_ENV, KEY_B_ENV])
@pytest.mark.parametrize("value", [None, "", " \t"])
def test_rejects_missing_or_blank_credentials(monkeypatch, auth_headers, name, value):
    marker = auth_headers["X-API-Key"]
    monkeypatch.setenv(KEY_A_ENV, marker)
    monkeypatch.setenv(KEY_B_ENV, marker)
    if value is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=name) as error:
        ConsumerCredentials.from_environment()
    assert marker not in str(error.value)


def test_rejects_duplicate_credentials_without_disclosure(monkeypatch, auth_headers):
    marker = auth_headers["X-API-Key"]
    monkeypatch.setenv(KEY_A_ENV, marker)
    monkeypatch.setenv(KEY_B_ENV, marker)
    with pytest.raises(ValueError, match="must differ") as error:
        ConsumerCredentials.from_environment()
    assert marker not in str(error.value)


def test_credentials_are_hidden_from_repr(monkeypatch, consumer_headers):
    a = consumer_headers["consumer-a"]["X-API-Key"]
    b = consumer_headers["consumer-b"]["X-API-Key"]
    monkeypatch.setenv(KEY_A_ENV, a)
    monkeypatch.setenv(KEY_B_ENV, b)
    representation = repr(ConsumerCredentials.from_environment())
    assert a not in representation and b not in representation


def test_unauthenticated_precedence():
    client = TestClient(main.app)
    headers = {"Content-Type": "application/json"}
    malformed = client.post("/query", content=b"{", headers=headers)
    oversized = client.post("/query", content=b"{" * 4097, headers=headers)
    invalid_field = client.post("/query", json={"transaction_id": 123})
    assert malformed.status_code == 422
    assert oversized.status_code == 413
    assert invalid_field.status_code == 401


def test_public_docs_and_generated_security_contract(consumer_headers):
    client = TestClient(main.app)
    docs = client.get("/docs")
    assert docs.status_code == 200
    assert "SwaggerUIBundle" in docs.text and "/openapi.json" in docs.text
    assert client.get("/redoc").status_code == 200
    response = client.get("/openapi.json")
    assert response.status_code == 200

    document = response.json()
    scheme = document["components"]["securitySchemes"]["APIKey"]
    assert scheme == {"type": "apiKey", "in": "header", "name": "X-API-Key"}
    operation = document["paths"]["/query"]["post"]
    assert operation["security"] == [{"APIKey": []}]
    responses = operation["responses"]
    assert set(responses) == {"200", "401", "404", "413", "422", "429", "500", "503"}
    for documented in responses.values():
        assert documented["headers"]["X-Request-ID"]["schema"] == {"type": "string", "format": "uuid"}
    unauthorized = responses["401"]
    assert unauthorized["headers"]["WWW-Authenticate"]["schema"]["enum"] == ["APIKey"]
    assert unauthorized["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")
    assert responses["429"]["headers"]["Retry-After"]["schema"] == {"type": "integer", "minimum": 1}
    for headers in consumer_headers.values():
        assert headers["X-API-Key"] not in json.dumps(document)
        assert headers["X-API-Key"] not in docs.text
