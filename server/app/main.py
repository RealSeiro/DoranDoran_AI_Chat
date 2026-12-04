"""서버 시작점.  실행: uvicorn app.main:app --reload   →   http://localhost:8000/docs"""
import logging
import os
import time
from contextlib import asynccontextmanager

import jwt
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from . import migrate, scheduler
from .config import JWT_SECRET, SCHEDULER_ENABLED
from .limits import client_ip
from .routers import accounts, guardian, memory_play, talk

# 배포(클라우드)에서는 APP_ENV=production. 이때 API 설명서(/docs)를 바깥에 보여 주지 않는다.
PRODUCTION = os.environ.get("APP_ENV", "development").strip().lower() == "production"
MAX_BODY_BYTES = int(os.environ.get("MAX_BODY_BYTES", 64 * 1024))   # 요청 하나의 최대 크기 (말 1000자도 넉넉히 들어감)

# 접속 기록: 누가(사용자 번호) 언제 어느 주소를 불렀고 결과가 어땠는지. 대화 내용·비밀번호·토큰은 남기지 않는다.
access_log = logging.getLogger("access")
if not access_log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    access_log.addHandler(_h)
    access_log.setLevel(logging.INFO)
    access_log.propagate = False


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.environ.get("MIGRATE_ON_START", "1") == "1":
        migrate.apply_all()            # 이미 있는 DB에 새 문제·분야 등을 반영 (app/migrate.py)
    sched = scheduler.start() if SCHEDULER_ENABLED else None
    yield
    if sched:
        sched.shutdown()


app = FastAPI(title="AI 친구 서버 v2", version="2.0", lifespan=lifespan,
              docs_url=None if PRODUCTION else "/docs",
              redoc_url=None if PRODUCTION else "/redoc",
              openapi_url=None if PRODUCTION else "/openapi.json")
for r in (accounts, talk, memory_play, guardian):
    app.include_router(r.router)


def _user_of(request: Request) -> str:
    """기록용 사용자 표시. 토큰 서명만 확인해 번호를 꺼낸다 (권한 검사는 각 API가 따로 함)."""
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return "-"
    try:
        p = jwt.decode(auth[7:], JWT_SECRET, algorithms=["HS256"])
        return f"{p.get('role', '?')}:{p.get('sub', '?')}"
    except jwt.PyJWTError:
        return "invalid-token"


@app.middleware("http")
async def guard(request: Request, call_next):
    # 1) 너무 큰 요청은 읽기 전에 거절 (메모리 낭비·느린 공격 방지)
    size = request.headers.get("content-length")
    if size and size.isdigit() and int(size) > MAX_BODY_BYTES:
        return JSONResponse(status_code=413, content={"detail": "요청이 너무 커요"})

    started = time.perf_counter()
    response = await call_next(request)

    # 2) 보안 헤더: 응답을 다른 곳이 멋대로 해석·캐시하지 못하게
    h = response.headers
    h["X-Content-Type-Options"] = "nosniff"
    h["X-Frame-Options"] = "DENY"
    h["Referrer-Policy"] = "no-referrer"
    h["Cache-Control"] = "no-store"        # 대화·기억이 중간 캐시에 남지 않게
    if PRODUCTION:
        h["Strict-Transport-Security"] = "max-age=31536000"   # 앞으로 이 주소는 HTTPS로만

    # 3) 접속 기록 (경로의 숫자는 대화 번호 등이라 그대로 둬도 내용은 없음)
    access_log.info("%s %s %s %s %d %dms", client_ip(request), _user_of(request), request.method, request.url.path,
                    response.status_code, round((time.perf_counter() - started) * 1000))
    return response


@app.exception_handler(IntegrityError)
def conflict(request: Request, exc: IntegrityError):
    """DB 규칙(중복 금지 등)에 걸린 요청은 서버 오류(500)가 아니라 '충돌(409)'로 답한다. 앱은 잠시 뒤 다시 시도하면 됨"""
    # 어느 규칙에 걸렸는지는 서버 로그에만 (앱에는 짧은 안내만)
    logging.getLogger("app").warning("DB 규칙 충돌: %s %s — %s", request.method, request.url.path,
                                     str(exc.orig).splitlines()[0] if exc.orig else exc)
    return JSONResponse(status_code=409, content={"detail": "같은 요청이 동시에 처리되는 중이에요. 잠시 뒤 다시 시도해 주세요"})


@app.exception_handler(Exception)
def unexpected(request: Request, exc: Exception):
    """예상 못 한 오류: 앱에는 내부 사정(코드 위치·SQL·키 이름 등)을 보여 주지 않는다. 자세한 내용은 서버 로그에만."""
    logging.getLogger("app").error("처리 중 오류: %s %s", request.method, request.url.path, exc_info=exc)
    return JSONResponse(status_code=500, content={"detail": "잠시 문제가 생겼어요. 다시 시도해 주세요"})


@app.get("/health", tags=["상태"])
def health():
    return {"ok": True}
