"""이미 쓰고 있는 DB를 새 코드에 맞게 고치기 (마이그레이션).

왜 필요한가
  schema.sql은 DB가 처음 만들어질 때 한 번만 실행된다 (docker compose의 첫 실행).
  팀원 컴퓨터나 클라우드에 이미 있는 DB에는 새로 추가된 문제·분야가 들어가지 않는다.
  그래서 서버가 켜질 때 migrations/ 폴더의 SQL 중 아직 적용하지 않은 것을 이름 순서대로 한 번씩 적용한다.

규칙
  - 적용한 파일 이름은 schema_migrations 표에 남긴다 → 같은 파일은 다시 실행하지 않는다.
  - 파일 하나는 통째로 성공하거나 통째로 취소된다 (트랜잭션).
  - 서버 여러 개가 동시에 켜져도 한 곳만 적용하도록 DB 잠금(advisory lock)을 건다.
"""
from __future__ import annotations

import logging
from pathlib import Path

from sqlalchemy import text

from .db import engine

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
_LOCK_KEY = 7_202_612   # 아무 숫자. 이 서버의 마이그레이션 잠금 번호
log = logging.getLogger("migrate")


def apply_all() -> list[str]:
    """적용한 파일 이름 목록을 돌려준다."""
    applied: list[str] = []
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS schema_migrations ("
                          "name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"))
    for path in sorted(MIGRATIONS.glob("*.sql")):
        with engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _LOCK_KEY})
            if conn.execute(text("SELECT 1 FROM schema_migrations WHERE name = :n"), {"n": path.name}).first():
                continue
            # 문제 문장에 ':' 같은 글자가 있어도 그대로 보내도록 드라이버에 SQL을 직접 넘긴다
            conn.exec_driver_sql(path.read_text(encoding="utf-8"))
            conn.execute(text("INSERT INTO schema_migrations (name) VALUES (:n)"), {"n": path.name})
            applied.append(path.name)
            log.warning("DB 마이그레이션 적용: %s", path.name)
    return applied
