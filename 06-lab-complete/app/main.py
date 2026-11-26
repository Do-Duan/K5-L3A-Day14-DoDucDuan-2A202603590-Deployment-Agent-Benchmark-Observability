"""
Production AI Agent — Part 6 Final Project

    uvicorn app.main:app --workers 2
    python check_production_ready.py

  GET  /health  liveness  — luôn 200 khi process còn chạy (không phụ thuộc Redis)
  GET  /ready   readiness — 200 khi Redis OK, 503 khi Redis mất kết nối hoặc đang tắt
  POST /ask     X-API-Key → rate limit (Redis) → cost guard (Redis) → mock LLM
"""
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import redis
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.auth import verify_api_key
from app.config import settings
from app.cost_guard import check_budget, estimate_tokens, record_cost
from app.logging_setup import get_logger
from app.rate_limiter import check_rate_limit
from app.redis_client import r, redis_healthy
from utils.mock_llm import ask as llm_ask

logger = get_logger(settings.log_level)

START_TIME = time.time()
_state = {"ready": False}


# ─────────────────────────────────────────────────────────
# Lifecycle + graceful shutdown (tiêu chí 11)
# ─────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: KHÔNG ping Redis ở đây — agent phải khởi động được kể cả khi Redis chưa lên.
    logger.info("startup", extra={"event": "startup", "env": settings.environment,
                                  "version": settings.app_version, "port": settings.port,
                                  "rate_limit_per_minute": settings.rate_limit_per_minute})
    if not settings.agent_api_key:
        logger.warning("AGENT_API_KEY is not set — /ask will reject every request",
                       extra={"event": "config_warning"})
    _state["ready"] = True
    yield
    # Shutdown: uvicorn nhận SIGTERM → ngừng nhận kết nối mới, chờ request đang chạy xong
    # (tối đa --timeout-graceful-shutdown), rồi mới chạy phần này. Ở đây chỉ còn dọn dẹp.
    _state["ready"] = False
    logger.info("shutdown", extra={"event": "shutdown",
                                   "uptime_s": round(time.time() - START_TIME, 1)})
    try:
        r.close()
    except Exception:  # pragma: no cover — đang tắt, lỗi đóng kết nối không quan trọng
        pass


app = FastAPI(title="Production AI Agent", version=settings.app_version, lifespan=lifespan,
              docs_url=None if settings.environment == "production" else "/docs",
              redoc_url=None)


# ─────────────────────────────────────────────────────────
# Middleware: log JSON cho mỗi request + request id
# ─────────────────────────────────────────────────────────
@app.middleware("http")
async def access_log(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    finally:
        logger.info("request", extra={
            "event": "request", "request_id": request_id, "method": request.method,
            "path": request.url.path, "status": status,
            "ms": round((time.perf_counter() - started) * 1000, 1),
        })


# ─────────────────────────────────────────────────────────
# Xử lý lỗi: mã lỗi rõ ràng, KHÔNG lộ stack trace ra client
# ─────────────────────────────────────────────────────────
@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    errors = []
    for e in exc.errors():
        loc = [str(p) for p in e.get("loc", ())[1:]]
        field = "body" if e.get("type") == "json_invalid" or not loc else ".".join(loc)
        errors.append({"field": field, "msg": e.get("msg", "invalid")})
    return JSONResponse(status_code=422, content={"error": "Invalid request", "details": errors})


@app.exception_handler(redis.RedisError)
async def redis_error(request: Request, exc: redis.RedisError):
    logger.error("redis unavailable", extra={"event": "redis_error", "path": request.url.path,
                                             "error": type(exc).__name__})
    return JSONResponse(status_code=503, content={"error": "Service temporarily unavailable"},
                        headers={"Retry-After": "5"})


@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception):
    logger.error("unhandled error", exc_info=exc,
                 extra={"event": "unhandled_error", "path": request.url.path})
    return JSONResponse(status_code=500, content={"error": "Internal server error"})


# ─────────────────────────────────────────────────────────
# Models
# ─────────────────────────────────────────────────────────
class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    user_id: str | None = Field(default=None, max_length=128)


# ─────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────
@app.get("/")
def root():
    return {"app": "Production AI Agent", "version": settings.app_version,
            "endpoints": ["GET /health", "GET /ready", "POST /ask"]}


@app.get("/health")
def health():
    """Liveness (tiêu chí 4): process còn sống → 200. Không kiểm Redis để Redis chết không gây restart vòng lặp."""
    return {
        "status": "ok",
        "version": settings.app_version,
        "environment": settings.environment,
        "uptime_seconds": round(time.time() - START_TIME, 1),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/ready")
def ready():
    """Readiness (tiêu chí 5): 200 khi nhận traffic được, 503 khi đang tắt hoặc mất Redis."""
    if not _state["ready"]:
        return JSONResponse(status_code=503, content={"ready": False, "reason": "starting or shutting down"})
    if not redis_healthy():
        return JSONResponse(status_code=503, content={"ready": False, "reason": "redis unavailable"})
    return {"ready": True, "redis": "ok"}


@app.post("/ask")
def ask(body: AskRequest, api_key: str = Depends(verify_api_key)):
    # `def` (không async): FastAPI chạy trong threadpool → mock LLM dùng time.sleep không chặn event loop
    remaining = check_rate_limit(api_key)          # 429 khi vượt giới hạn (tiêu chí 7)
    check_budget()                                 # 402 khi hết budget (tiêu chí 8)

    started = time.perf_counter()
    answer = llm_ask(body.question)
    llm_ms = round((time.perf_counter() - started) * 1000, 1)

    input_tokens, output_tokens = estimate_tokens(body.question), estimate_tokens(answer)
    cost = record_cost(input_tokens, output_tokens)
    logger.info("llm call", extra={"event": "llm_call", "llm_ms": llm_ms,
                                   "input_tokens": input_tokens, "output_tokens": output_tokens,
                                   "cost_usd": round(cost, 8), "question_len": len(body.question)})
    return {
        "question": body.question,
        "answer": answer,
        "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens,
                  "cost_usd": round(cost, 8), "rate_limit_remaining": remaining},
    }
