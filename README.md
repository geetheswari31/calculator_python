# pycalc

Production-ready, deployable calculator built with Python 3.12, featuring:

- **Safe AST evaluation engine** (`pycalc.engine`) with zero `eval()`/`exec()` usage and strict DoS guardrails (length, AST depth, node count, exponent, factorial, integer digit limits).
- **Dual precision modes**:
  - `float`: scientific math (`sin`, `cos`, `tan`, `log`, `ln`, `log2`, `log10`, `exp`, `sqrt`, `factorial`, `gcd`, `lcm`, `hypot`, `pi`, `e`, `tau`, etc.)
  - `decimal`: exact arbitrary-precision arithmetic (up to 100 significant digits by default, e.g. `0.1 + 0.2 == "0.3"`).
- **CLI** (`pycalc`): single expression, exact decimal mode, JSON output, stdin piping, and interactive REPL.
- **FastAPI REST service** (`pycalc.api`): request validation, consistent error envelopes, request ID tracing, structured JSON logs, security headers, sliding-window rate limiting, Prometheus metrics, and liveness/readiness probes.
- **Deployment ready**: multi-stage non-root `Dockerfile`, hardened `docker-compose.yml`, `.env.example`, `Makefile`, and GitHub Actions CI.

## Project Structure

```text
pycalc/
├── pyproject.toml
├── Dockerfile
├── docker-compose.yml
├── .env.example
├── Makefile
├── .github/workflows/ci.yml
├── src/pycalc/
│   ├── __init__.py
│   ├── __main__.py
│   ├── api.py        # FastAPI app factory, middleware, probes, metrics, endpoints
│   ├── cli.py        # CLI & interactive REPL
│   ├── config.py     # PYCALC_* environment configuration
│   ├── engine.py     # Safe AST expression evaluator (float & decimal)
│   ├── errors.py     # Typed domain exceptions
│   └── app_logging.py # Structured JSON logger with request_id context
└── tests/
    ├── test_engine.py
    ├── test_security.py
    ├── test_cli.py
    └── test_api.py
```

## Quick Start

### Install locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### CLI usage

```bash
pycalc "2 + 3 * 4"
# 14

pycalc --decimal "0.1 + 0.2"
# 0.3

pycalc --precision 50 "pi"
# 3.1415926535897932384626433832795028841971693993751

pycalc --json "sqrt(144)"
# {"expression": "sqrt(144)", "result": 12, "formatted": "12", "mode": "float", "precision": null}

pycalc --functions
echo -e "2+2\n3*5" | pycalc
pycalc   # interactive REPL
```

### Run the API server

```bash
uvicorn --factory pycalc.api:create_app --host 0.0.0.0 --port 8000 --workers 2
```

Interactive OpenAPI docs are available at `/docs` (disable in hardened environments with `PYCALC_ENABLE_DOCS=false`).

## API Endpoints

| Method | Path | Description |
| ------ | ---- | ----------- |
| `POST` | `/v1/calculate` | Evaluate a single expression |
| `POST` | `/v1/batch` | Evaluate up to `PYCALC_MAX_BATCH_SIZE` expressions |
| `GET` | `/v1/functions` | List supported functions and constants per mode |
| `GET` | `/health/live` | Liveness probe |
| `GET` | `/health/ready` | Readiness probe (runs engine self-check) |
| `GET` | `/metrics` | Prometheus metrics exposition |

### Example requests

```bash
curl -sS -X POST http://localhost:8000/v1/calculate \
  -H "Content-Type: application/json" \
  -d '{"expression": "0.1 + 0.2", "mode": "decimal", "precision": 28}'
```

Response:

```json
{
  "expression": "0.1 + 0.2",
  "result": "0.3",
  "formatted": "0.3",
  "mode": "decimal",
  "precision": 28,
  "request_id": "..."
}
```

Batch request:

```bash
curl -sS -X POST http://localhost:8000/v1/batch \
  -H "Content-Type: application/json" \
  -d '{"items": [{"expression": "2**10"}, {"expression": "1/0"}]}'
```

Error envelope (consistent across `400`, `404`, `422`, `429`, `500`):

```json
{
  "error": {
    "code": "DIVISION_BY_ZERO",
    "message": "Division or modulo by zero.",
    "position": null,
    "request_id": "..."
  }
}
```

## Configuration

All settings are configured through `PYCALC_*` environment variables (see `.env.example`):

| Variable | Default | Description |
| -------- | ------- | ----------- |
| `PYCALC_ENV` | `production` | `development`, `staging`, or `production` |
| `PYCALC_HOST` | `0.0.0.0` | Bind host |
| `PYCALC_PORT` | `8000` | Bind port |
| `PYCALC_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `PYCALC_LOG_JSON` | `true` | Emit single-line JSON logs |
| `PYCALC_MAX_EXPRESSION_LENGTH` | `256` | Max characters per expression |
| `PYCALC_MAX_AST_DEPTH` | `25` | Max AST nesting depth |
| `PYCALC_MAX_AST_NODES` | `100` | Max AST nodes |
| `PYCALC_MAX_EXPONENT` | `1000` | Max exponent magnitude |
| `PYCALC_MAX_FACTORIAL_INPUT` | `1000` | Max `factorial(n)` input |
| `PYCALC_MAX_BATCH_SIZE` | `50` | Max items per `/v1/batch` request |
| `PYCALC_DEFAULT_DECIMAL_PRECISION` | `28` | Default Decimal precision |
| `PYCALC_MAX_DECIMAL_PRECISION` | `100` | Max allowed Decimal precision |
| `PYCALC_CORS_ORIGINS` | `[]` | JSON list of allowed CORS origins |
| `PYCALC_ENABLE_DOCS` | `true` | Expose `/docs`, `/redoc`, `/openapi.json` |
| `PYCALC_ENABLE_METRICS` | `true` | Expose `/metrics` |
| `PYCALC_RATE_LIMIT_REQUESTS` | `120` | Requests per client IP per window |
| `PYCALC_RATE_LIMIT_WINDOW_SECONDS` | `60` | Sliding window duration in seconds |
| `PYCALC_TRUSTED_PROXY_HEADERS` | `false` | Trust `X-Forwarded-For` when behind a reverse proxy |

## Docker Deployment

```bash
docker build -t pycalc-service:1.0.0 .
docker compose up --build -d
```

The container runs as non-root UID `10001`, uses a read-only root filesystem, drops all Linux capabilities, enforces `no-new-privileges`, and includes a built-in healthcheck against `/health/live`.

### Multi-replica / Kubernetes Notes

- Configure `livenessProbe` on `GET /health/live` and `readinessProbe` on `GET /health/ready`.
- Scrape Prometheus metrics on `GET /metrics`.
- The built-in rate limiter protects each worker/instance in memory. For multi-replica production clusters, also enforce global rate limits at your ingress/API gateway (or swap in Redis).
- Set `PYCALC_TRUSTED_PROXY_HEADERS=true` **only** when traffic arrives through a trusted reverse proxy that sanitizes `X-Forwarded-For`.

## Verification

```bash
make check         # ruff check + ruff format --check + mypy + pytest --cov
make docker-build  # verify production container image builds cleanly
```
