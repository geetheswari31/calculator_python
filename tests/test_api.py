"""Integration tests for the FastAPI service."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from pycalc.api import app, create_app
from pycalc.config import Settings


@pytest.fixture
def client() -> TestClient:
    app = create_app(
        Settings(
            env="development",
            log_json=False,
            rate_limit_requests=100,
            rate_limit_window_seconds=60,
        )
    )
    return TestClient(app)


def test_deployment_app_export() -> None:
    response = TestClient(app).get("/health/live")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_health_probes(client: TestClient) -> None:
    live = client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "ok"
    assert live.headers["x-content-type-options"] == "nosniff"
    assert live.headers["x-frame-options"] == "DENY"
    assert "x-request-id" in live.headers

    ready = client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"


def test_calculate_float_and_decimal(client: TestClient) -> None:
    r1 = client.post(
        "/v1/calculate",
        json={"expression": "sqrt(16) + 2 ** 3"},
        headers={"X-Request-ID": "req-test-123"},
    )
    assert r1.status_code == 200
    assert r1.headers["x-request-id"] == "req-test-123"
    body1 = r1.json()
    assert body1["result"] == 12
    assert body1["formatted"] == "12"
    assert body1["request_id"] == "req-test-123"

    r2 = client.post(
        "/v1/calculate",
        json={"expression": "0.1 + 0.2", "mode": "decimal", "precision": 10},
    )
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["result"] == "0.3"
    assert body2["precision"] == 10


def test_calculate_error_envelopes(client: TestClient) -> None:
    bad_syntax = client.post("/v1/calculate", json={"expression": "1 + * 2"})
    assert bad_syntax.status_code == 400
    assert bad_syntax.json()["error"]["code"] == "SYNTAX_ERROR"

    injection = client.post("/v1/calculate", json={"expression": "__import__('os')"})
    assert injection.status_code == 400
    assert injection.json()["error"]["code"] == "UNSUPPORTED_OPERATION"

    div_zero = client.post("/v1/calculate", json={"expression": "1 / 0"})
    assert div_zero.status_code == 422
    assert div_zero.json()["error"]["code"] == "DIVISION_BY_ZERO"

    extra_field = client.post("/v1/calculate", json={"expression": "1+1", "foo": "bar"})
    assert extra_field.status_code == 422
    assert extra_field.json()["error"]["code"] == "VALIDATION_ERROR"


def test_batch_endpoint_and_limit() -> None:
    app = create_app(Settings(max_batch_size=3, log_json=False))
    client = TestClient(app)

    res = client.post(
        "/v1/batch",
        json={
            "items": [
                {"expression": "2 + 2"},
                {"expression": "1 / 0"},
                {"expression": "0.1 + 0.2", "mode": "decimal"},
            ]
        },
    )
    assert res.status_code == 200
    items = res.json()["results"]
    assert len(items) == 3
    assert items[0]["ok"] is True
    assert items[0]["result"] == 4
    assert items[1]["ok"] is False
    assert items[1]["error"]["code"] == "DIVISION_BY_ZERO"
    assert items[2]["ok"] is True
    assert items[2]["result"] == "0.3"

    too_big = client.post(
        "/v1/batch",
        json={"items": [{"expression": "1"}] * 4},
    )
    assert too_big.status_code == 422
    assert too_big.json()["error"]["code"] == "BATCH_LIMIT_EXCEEDED"


def test_functions_and_metrics(client: TestClient) -> None:
    fn_res = client.get("/v1/functions")
    assert fn_res.status_code == 200
    assert "float" in fn_res.json()
    assert "decimal" in fn_res.json()

    client.post("/v1/calculate", json={"expression": "3 * 7"})
    metrics_res = client.get("/metrics")
    assert metrics_res.status_code == 200
    text = metrics_res.text
    assert "pycalc_http_requests_total" in text
    assert "pycalc_calculations_total" in text


def test_rate_limiting_and_probe_exemption() -> None:
    app = create_app(
        Settings(
            rate_limit_requests=2,
            rate_limit_window_seconds=60,
            log_json=False,
        )
    )
    client = TestClient(app)

    assert client.post("/v1/calculate", json={"expression": "1+1"}).status_code == 200
    assert client.post("/v1/calculate", json={"expression": "2+2"}).status_code == 200
    blocked = client.post("/v1/calculate", json={"expression": "3+3"})
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"
    assert "retry-after" in blocked.headers

    # Health probes remain reachable even when client is rate-limited.
    assert client.get("/health/live").status_code == 200


def test_not_found_envelope(client: TestClient) -> None:
    res = client.get("/does-not-exist")
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "HTTP_404"


def test_json_logging_cors_and_trusted_proxy() -> None:
    import json
    import logging

    from pycalc.app_logging import JsonFormatter

    app = create_app(
        Settings(
            log_json=True,
            cors_origins=["https://example.com"],
            enable_docs=False,
            enable_metrics=False,
            trusted_proxy_headers=True,
            rate_limit_requests=1,
            rate_limit_window_seconds=60,
        )
    )
    client = TestClient(app)

    assert client.get("/docs").status_code == 404
    assert client.get("/metrics").status_code == 404

    r_ip1 = client.post(
        "/v1/calculate",
        json={"expression": "2+2"},
        headers={"X-Forwarded-For": "203.0.113.10, 10.0.0.1", "Origin": "https://example.com"},
    )
    assert r_ip1.status_code == 200
    assert r_ip1.headers.get("access-control-allow-origin") == "https://example.com"

    # Separate forwarded client gets its own rate-limit bucket.
    r_ip2 = client.post(
        "/v1/calculate",
        json={"expression": "3+3"},
        headers={"X-Forwarded-For": "203.0.113.11"},
    )
    assert r_ip2.status_code == 200

    # Same forwarded client is rate-limited.
    assert (
        client.post(
            "/v1/calculate",
            json={"expression": "4+4"},
            headers={"X-Forwarded-For": "203.0.113.10"},
        ).status_code
        == 429
    )

    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="pycalc.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="hello",
        args=(),
        exc_info=None,
    )
    record.custom_field = "value"
    parsed = json.loads(formatter.format(record))
    assert parsed["message"] == "hello"
    assert parsed["custom_field"] == "value"
    assert parsed["level"] == "INFO"
