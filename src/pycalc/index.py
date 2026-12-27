"""Production FastAPI service exposing the pycalc engine."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteHTTPException

from pycalc import __version__
from pycalc.config import Settings, get_settings
from pycalc.engine import (
    CalculatorEngine,
    EngineConfig,
    Mode,
    available_capabilities,
)
from pycalc.errors import (
    CalculatorError,
    DivisionByZeroError,
    ExpressionLimitError,
    ExpressionSyntaxError,
    MathDomainError,
    OverflowResultError,
    UnsupportedOperationError,
)
from pycalc.app_logging import configure_logging, request_id_var

logger = logging.getLogger("pycalc.api")

_MAX_RATE_LIMIT_CLIENTS = 10_000


class CalculateRequest(BaseModel):
    """Request payload for single expression evaluation."""

    model_config = ConfigDict(extra="forbid")

    expression: str = Field(..., min_length=1, description="Mathematical expression to evaluate.")
    mode: Mode = Field(default="float", description="Evaluation mode: 'float' or 'decimal'.")
    precision: int | None = Field(
        default=None,
        ge=1,
        le=200,
        description="Significant digits for 'decimal' mode (ignored in 'float' mode).",
    )


class CalculateResponse(BaseModel):
    """Successful calculation response."""

    expression: str
    result: int | float | str
    formatted: str
    mode: Mode
    precision: int | None
    request_id: str


class ErrorDetail(BaseModel):
    """Structured error information."""

    code: str
    message: str
    position: int | None = None
    request_id: str


class ErrorEnvelope(BaseModel):
    """Consistent error response envelope."""

    error: ErrorDetail


class BatchRequest(BaseModel):
    """Request payload for evaluating multiple expressions."""

    model_config = ConfigDict(extra="forbid")

    items: list[CalculateRequest] = Field(..., min_length=1)


class BatchItemResult(BaseModel):
    """Per-item result inside a batch evaluation response."""

    ok: bool
    expression: str
    result: int | float | str | None = None
    formatted: str | None = None
    mode: Mode | None = None
    precision: int | None = None
    error: ErrorDetail | None = None


class BatchResponse(BaseModel):
    """Batch evaluation response."""

    results: list[BatchItemResult]
    request_id: str


class HealthResponse(BaseModel):
    """Liveness/readiness probe response."""

    status: str
    version: str


class _SlidingWindowRateLimiter:
    """Thread-safe, bounded in-memory sliding-window rate limiter.

    Provides per-instance protection. For multi-replica production deployments,
    enforce global limits at the ingress/API gateway or with Redis.
    """

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}
        self._last_prune = time.monotonic()

    def allow(self, client_key: str) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            if (
                now - self._last_prune >= self.window_seconds
                or len(self._buckets) > _MAX_RATE_LIMIT_CLIENTS
            ):
                self._prune(cutoff)
                self._last_prune = now

            bucket = self._buckets.get(client_key)
            if bucket is None:
                bucket = deque()
                self._buckets[client_key] = bucket

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_requests:
                retry_after = max(1, int(bucket[0] + self.window_seconds - now) + 1)
                return False, retry_after

            bucket.append(now)
            return True, 0

    def _prune(self, cutoff: float) -> None:
        stale_keys = [k for k, dq in self._buckets.items() if not dq or dq[-1] <= cutoff]
        for key in stale_keys:
            del self._buckets[key]
        if len(self._buckets) > _MAX_RATE_LIMIT_CLIENTS:
            # Drop oldest entries if still over bound.
            sorted_keys = sorted(
                self._buckets.keys(),
                key=lambda k: self._buckets[k][-1] if self._buckets[k] else 0.0,
            )
            excess = len(self._buckets) - _MAX_RATE_LIMIT_CLIENTS
            for key in sorted_keys[:excess]:
                del self._buckets[key]


def _status_for_calculator_error(exc: CalculatorError) -> int:
    if isinstance(exc, (ExpressionSyntaxError, UnsupportedOperationError)):
        return status.HTTP_400_BAD_REQUEST
    if isinstance(exc, ExpressionLimitError):
        return status.HTTP_422_UNPROCESSABLE_CONTENT
    if isinstance(exc, (DivisionByZeroError, MathDomainError, OverflowResultError)):
        return status.HTTP_422_UNPROCESSABLE_CONTENT
    return status.HTTP_400_BAD_REQUEST


def _client_ip(request: Request, *, trust_proxy: bool) -> str:
    if trust_proxy:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _error_response(
    *,
    http_status: int,
    code: str,
    message: str,
    position: int | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    req_id = request_id_var.get()
    payload = ErrorEnvelope(
        error=ErrorDetail(
            code=code,
            message=message,
            position=position,
            request_id=req_id,
        )
    )
    return JSONResponse(status_code=http_status, content=payload.model_dump(), headers=headers)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure a FastAPI application instance."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level, json_format=cfg.log_json)

    engine = CalculatorEngine(
        EngineConfig(
            max_expression_length=cfg.max_expression_length,
            max_ast_depth=cfg.max_ast_depth,
            max_ast_nodes=cfg.max_ast_nodes,
            max_exponent=cfg.max_exponent,
            max_factorial_input=cfg.max_factorial_input,
            default_decimal_precision=cfg.default_decimal_precision,
            max_decimal_precision=cfg.max_decimal_precision,
        )
    )
    rate_limiter = _SlidingWindowRateLimiter(
        max_requests=cfg.rate_limit_requests,
        window_seconds=cfg.rate_limit_window_seconds,
    )

    registry = CollectorRegistry()
    http_requests_total = Counter(
        "pycalc_http_requests_total",
        "Total HTTP requests handled by pycalc.",
        labelnames=("method", "path", "status"),
        registry=registry,
    )
    http_request_duration_seconds = Histogram(
        "pycalc_http_request_duration_seconds",
        "HTTP request latency in seconds.",
        labelnames=("method", "path"),
        registry=registry,
    )
    calculations_total = Counter(
        "pycalc_calculations_total",
        "Total expression evaluations.",
        labelnames=("mode", "outcome"),
        registry=registry,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "service_starting",
            extra={"env": cfg.env, "version": __version__, "port": cfg.port},
        )
        yield
        logger.info("service_stopping", extra={"env": cfg.env, "version": __version__})

    app = FastAPI(
        title="pycalc API",
        version=__version__,
        description="Production-ready, safe AST-based scientific and exact decimal calculator API.",
        docs_url="/docs" if cfg.enable_docs else None,
        redoc_url="/redoc" if cfg.enable_docs else None,
        openapi_url="/openapi.json" if cfg.enable_docs else None,
        lifespan=lifespan,
    )

    app.state.settings = cfg
    app.state.engine = engine

    if cfg.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cfg.cors_origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["Content-Type", "X-Request-ID"],
        )

    @app.middleware("http")
    async def observability_and_guardrails(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        incoming_id = request.headers.get("x-request-id", "").strip()
        req_id = incoming_id[:64] if incoming_id else uuid.uuid4().hex
        token = request_id_var.set(req_id)
        start = time.perf_counter()

        try:
            # Never rate-limit probes or metrics scraping.
            path = request.url.path
            is_infra_path = path in {"/health/live", "/health/ready", "/metrics"}
            if not is_infra_path:
                ip = _client_ip(request, trust_proxy=cfg.trusted_proxy_headers)
                allowed, retry_after = rate_limiter.allow(ip)
                if not allowed:
                    response: Response = _error_response(
                        http_status=status.HTTP_429_TOO_MANY_REQUESTS,
                        code="RATE_LIMITED",
                        message="Too many requests. Please slow down and retry.",
                        headers={"Retry-After": str(retry_after)},
                    )
                else:
                    response = await call_next(request)
            else:
                response = await call_next(request)

            duration = time.perf_counter() - start
            route = request.scope.get("route")
            metric_path = getattr(route, "path", "unmatched")

            http_requests_total.labels(
                method=request.method,
                path=metric_path,
                status=str(response.status_code),
            ).inc()
            http_request_duration_seconds.labels(
                method=request.method,
                path=metric_path,
            ).observe(duration)

            response.headers["X-Request-ID"] = req_id
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Cache-Control"] = "no-store"

            if not is_infra_path:
                logger.info(
                    "http_request",
                    extra={
                        "method": request.method,
                        "path": path,
                        "status_code": response.status_code,
                        "duration_ms": round(duration * 1000, 3),
                        "client_ip": _client_ip(request, trust_proxy=cfg.trusted_proxy_headers),
                    },
                )
            return response
        finally:
            request_id_var.reset(token)

    @app.exception_handler(CalculatorError)
    async def handle_calculator_error(
        _request: Request,
        exc: CalculatorError,
    ) -> JSONResponse:
        return _error_response(
            http_status=_status_for_calculator_error(exc),
            code=exc.code,
            message=exc.message,
            position=exc.position,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        details = "; ".join(
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()
        )
        return _error_response(
            http_status=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="VALIDATION_ERROR",
            message=details or "Invalid request payload.",
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(
        _request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        return _error_response(
            http_status=exc.status_code,
            code=f"HTTP_{exc.status_code}",
            message=str(exc.detail),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(
        _request: Request,
        exc: Exception,
    ) -> JSONResponse:
        logger.exception("unhandled_exception", exc_info=exc)
        return _error_response(
            http_status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="INTERNAL_ERROR",
            message="An unexpected internal error occurred.",
        )

    @app.get("/health/live", response_model=HealthResponse, tags=["health"])
    async def health_live() -> HealthResponse:
        return HealthResponse(status="ok", version=__version__)

    @app.get("/health/ready", response_model=HealthResponse, tags=["health"])
    async def health_ready() -> HealthResponse:
        # Lightweight self-check confirming the engine evaluates properly.
        check = engine.evaluate("1 + 1")
        if check.result != 2:
            raise RuntimeError("Engine readiness self-check failed.")
        return HealthResponse(status="ready", version=__version__)

    if cfg.enable_metrics:

        @app.get("/metrics", include_in_schema=False)
        async def metrics() -> Response:
            return Response(content=generate_latest(registry), media_type=CONTENT_TYPE_LATEST)

    @app.get("/v1/functions", tags=["calculator"])
    async def list_functions() -> dict[str, dict[str, list[str]]]:
        return available_capabilities()

    @app.post(
        "/v1/calculate",
        response_model=CalculateResponse,
        responses={
            400: {"model": ErrorEnvelope},
            422: {"model": ErrorEnvelope},
            429: {"model": ErrorEnvelope},
        },
        tags=["calculator"],
    )
    async def calculate(payload: CalculateRequest) -> CalculateResponse:
        try:
            calc = engine.evaluate(
                payload.expression,
                mode=payload.mode,
                precision=payload.precision,
            )
        except CalculatorError as exc:
            calculations_total.labels(mode=payload.mode, outcome=exc.code).inc()
            raise

        calculations_total.labels(mode=calc.mode, outcome="success").inc()
        return CalculateResponse(
            expression=calc.expression,
            result=calc.result,
            formatted=calc.formatted,
            mode=calc.mode,
            precision=calc.precision,
            request_id=request_id_var.get(),
        )

    @app.post(
        "/v1/batch",
        response_model=BatchResponse,
        responses={
            422: {"model": ErrorEnvelope},
            429: {"model": ErrorEnvelope},
        },
        tags=["calculator"],
    )
    async def calculate_batch(payload: BatchRequest) -> BatchResponse | JSONResponse:
        if len(payload.items) > cfg.max_batch_size:
            return _error_response(
                http_status=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code="BATCH_LIMIT_EXCEEDED",
                message=f"Batch size exceeds maximum of {cfg.max_batch_size} items.",
            )

        req_id = request_id_var.get()
        results: list[BatchItemResult] = []
        for item in payload.items:
            try:
                calc = engine.evaluate(
                    item.expression,
                    mode=item.mode,
                    precision=item.precision,
                )
            except CalculatorError as exc:
                calculations_total.labels(mode=item.mode, outcome=exc.code).inc()
                results.append(
                    BatchItemResult(
                        ok=False,
                        expression=item.expression,
                        error=ErrorDetail(
                            code=exc.code,
                            message=exc.message,
                            position=exc.position,
                            request_id=req_id,
                        ),
                    )
                )
            else:
                calculations_total.labels(mode=calc.mode, outcome="success").inc()
                results.append(
                    BatchItemResult(
                        ok=True,
                        expression=calc.expression,
                        result=calc.result,
                        formatted=calc.formatted,
                        mode=calc.mode,
                        precision=calc.precision,
                    )
                )

        return BatchResponse(results=results, request_id=req_id)

    return app


app = create_app()
