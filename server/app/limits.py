"""요청 횟수 제한 — 요금 폭주와 비밀번호 맞히기를 막는다.

왜 필요한가
  - AI를 한 번 부를 때마다 LLM API 요금이 나간다. 토큰이 새거나, 누가 계정을 마구 만들어 AI를 계속 부르면
    그 요금은 전부 우리 키로 청구된다. 그래서 "한 사람당", "서버 전체" 양쪽에 상한을 둔다.
  - 보호자 로그인은 비밀번호를 계속 넣어 보는 공격(무차별 대입)을 막아야 한다.

어떻게 세나
  - 최근 N초 안에 몇 번 했는지를 시각 목록으로 기억하고(sliding window), 한도를 넘으면 429로 거절한다.
  - 서버 메모리에 기억하므로 서버 한 대 기준이다. 재시작하면 0부터 다시 센다. (지금 배포 구조는 한 대라 충분)
  - 확인 한 번은 마이크로초 단위라 응답 속도에는 영향이 없다.

숫자는 .env로 바꿀 수 있다. 실제 어르신 대화는 한 마디에 몇 초씩 걸리므로 기본 한도는 정상 사용에서 닿지 않는다.
"""
from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


# AI를 부르는 요청 (대화 시작, 말 한 마디, 놀이 시작)
AI_PER_MINUTE = _env_int("LIMIT_AI_PER_MINUTE", 30)          # 어르신 한 명당 1분에
AI_PER_DAY = _env_int("LIMIT_AI_PER_DAY", 600)               # 어르신 한 명당 하루에
AI_TOTAL_PER_DAY = _env_int("LIMIT_AI_TOTAL_PER_DAY", 20000)  # 서버 전체 하루 (요금 상한 역할)
# 계정
ELDER_SIGNUP_PER_HOUR = _env_int("LIMIT_ELDER_SIGNUP_PER_HOUR", 10)    # 같은 IP에서 어르신 계정 만들기
GUARDIAN_SIGNUP_PER_HOUR = _env_int("LIMIT_GUARDIAN_SIGNUP_PER_HOUR", 10)
LOGIN_FAILS = _env_int("LIMIT_LOGIN_FAILS", 10)              # 10분 동안 틀릴 수 있는 횟수 (IP별, 이메일별 각각)

MINUTE, HOUR, DAY = 60, 3600, 86400

_lock = threading.Lock()
_hits: dict[str, deque] = defaultdict(deque)


def _count(key: str, window: int, now: float) -> deque:
    q = _hits[key]
    while q and now - q[0] > window:
        q.popleft()
    return q


def hit(key: str, limit: int, window: int, message: str) -> None:
    """한도 안이면 1회 기록하고 통과, 넘었으면 429."""
    now = time.monotonic()
    with _lock:
        q = _count(key, window, now)
        if len(q) >= limit:
            raise HTTPException(429, message, headers={"Retry-After": str(int(window - (now - q[0])) + 1)})
        q.append(now)


def check(key: str, limit: int, window: int, message: str) -> None:
    """기록하지 않고 한도만 확인 (실패했을 때만 세는 로그인용)."""
    now = time.monotonic()
    with _lock:
        q = _count(key, window, now)
        if len(q) >= limit:
            raise HTTPException(429, message, headers={"Retry-After": str(int(window - (now - q[0])) + 1)})


def record(key: str) -> None:
    with _lock:
        _hits[key].append(time.monotonic())


# Cloudflare 터널 뒤에서는 모든 요청이 터널 프로그램(같은 컴퓨터)에서 온 것처럼 보인다.
# 그러면 "같은 IP에서 시간당 10개" 같은 제한이 팀 전체 합계가 되어 버리므로, Cloudflare가 붙여 주는
# 진짜 접속자 IP(CF-Connecting-IP)를 쓴다. 단 터널을 쓸 때만 켠다(TRUST_CF_HEADER=1):
# 터널 없이 바깥에 열린 서버에서 이 값을 믿으면 누구나 머리글을 지어내 IP를 바꿔 제한을 피할 수 있다.
TRUST_CF_HEADER = os.environ.get("TRUST_CF_HEADER", "0") == "1"


def client_ip(request: Request) -> str:
    """요청한 기기의 IP.
    - 터널(TRUST_CF_HEADER=1): Cloudflare가 알려 준 CF-Connecting-IP
    - 클라우드(Caddy 뒤): uvicorn --proxy-headers가 채워 준 값"""
    if TRUST_CF_HEADER:
        cf = request.headers.get("cf-connecting-ip", "").strip()
        if cf:
            return cf[:64]
    return request.client.host if request.client else "unknown"


def ai_quota(elder_id: int) -> None:
    """AI를 부르기 직전에 호출. 한 사람 분당·하루, 서버 전체 하루 한도."""
    msg = "잠시 쉬었다가 다시 이야기해요. 조금 뒤에 다시 시도해 주세요"
    hit(f"ai:min:{elder_id}", AI_PER_MINUTE, MINUTE, msg)
    hit(f"ai:day:{elder_id}", AI_PER_DAY, DAY, "오늘은 이야기를 많이 나눴어요. 내일 또 이야기해요")
    hit("ai:day:total", AI_TOTAL_PER_DAY, DAY, "지금은 서비스가 붐벼요. 잠시 뒤에 다시 시도해 주세요")


def reset() -> None:
    """시험용: 기록 비우기."""
    with _lock:
        _hits.clear()
