"""문제은행 원본(quiz_bank.json)으로 DB에 넣을 SQL을 만든다. 문제를 고치면 JSON만 고치고 이걸 다시 실행한다.

  python scripts/build_quiz_bank.py

만드는 것
  1) schema.sql 의 "⑦ 퀴즈 문제은행" 부분  → 새로 만드는 DB (docker compose 처음 실행)
  2) migrations/002_quiz_bank.sql           → 이미 쓰고 있는 DB (서버가 켜질 때 자동 적용, app/migrate.py)

기존 문제는 지우고 다시 넣지 않는다. 같은 문제 번호(id)를 유지한 채 내용만 고친다.
  - 어르신의 퀴즈 기록(quiz_answers)이 문제 번호로 이어져 있어서, 지우면 기록이 끊긴다.
  - 문장이 바뀐 기존 문제는 MIGRATED_FROM(옛 문장 → 새 문장)으로 찾아 고친다.
  - 나머지는 문장(question)이 같으면 고치고, 없으면 새로 넣는다.
검수(verified): 팀이 DB에서 true로 바꾼 문제는 정답·인정 표현·분야가 그대로면 유지하고, 바뀌었거나 문장이 바뀌었으면
false로 되돌린다(다시 검수). JSON에서 true로 바꾼 문제는 true가 된다.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "quiz_bank.json"
SCHEMA = ROOT / "schema.sql"
MIGRATION = ROOT / "migrations" / "002_quiz_bank.sql"

BASE_CATEGORIES = {"MUSIC": "음악·트로트", "FOOD": "음식·요리", "TRAVEL": "여행·지역"}

# 2026-12 편집 검수본 v2에서 문장이 바뀐 기존 30문항 (옛 문장 → 새 문장). 이 문제들은 같은 id로 고친다.
MIGRATED_FROM = {
    '"돌아와요 부산항에"를 부른 가수는 누구일까요?':
        '가왕이라고 불리는 가수의 대표곡인 "돌아와요 부산항에"를 부른 사람은 누구일까요?',
    "정월 대보름에 딱딱한 견과류를 깨물어 먹는 풍습을 무엇이라고 할까요?":
        "정월 대보름에 호두나 땅콩을 깨물어 먹는 풍습은 무엇일까요?",
    "식혜를 만들 때 쓰는, 보리에 싹을 틔워 말린 가루는 무엇일까요?":
        "식혜를 만들 때 쓰는, 보리에 싹을 틔워 말린 재료는 무엇일까요?",
    "우리나라(남한)에서 가장 높은 산은 무엇일까요?": "남한에서 가장 높은 산은 무엇일까요?",
    "울릉도 동쪽에 있는, 우리나라 동쪽 끝의 섬은 어디일까요?": "울릉도 동쪽에 있는 우리나라의 섬은 어디일까요?",
    "전라남도 보성은 어떤 차 밭으로 유명할까요?": "전라남도 보성은 어떤 차를 재배하는 밭으로 유명할까요?",
}

BEGIN = "-- ⑦ 퀴즈 문제은행"
END = "-- ⑦ 끝"


def load() -> tuple[dict[str, str], list[dict]]:
    data = json.loads(BANK.read_text(encoding="utf-8"))
    categories = {**BASE_CATEGORIES, **data.get("new_categories", {})}
    qs = data["questions"]
    seen = set()
    for i, q in enumerate(qs, 1):
        where = f"{i}번 문제"
        if q["category"] not in categories:
            raise SystemExit(f"{where}: 모르는 분야 {q['category']} (new_categories에 추가해 주세요)")
        if not q["question"].strip() or not q["answer"].strip():
            raise SystemExit(f"{where}: 문제나 정답이 비어 있어요")
        if q["question"] in seen:
            raise SystemExit(f"{where}: 같은 문제가 두 번 있어요: {q['question']}")
        seen.add(q["question"])
        if q["answer"] in q.get("accepted", []):
            raise SystemExit(f"{where}: 인정 표현에 정답이 그대로 들어 있어요")
    old_texts = set(MIGRATED_FROM)
    if old_texts & seen:
        raise SystemExit(f"MIGRATED_FROM의 옛 문장이 아직 JSON에 있어요: {old_texts & seen}")
    new_texts = set(MIGRATED_FROM.values())
    missing = new_texts - seen
    if missing:
        raise SystemExit(f"MIGRATED_FROM의 새 문장이 JSON에 없어요: {missing}")
    return categories, qs


def lit(s: str | None) -> str:
    return "NULL" if s is None else "'" + s.replace("'", "''") + "'"


def arr(items: list[str]) -> str:
    return "ARRAY[" + ", ".join(lit(x) for x in items) + "]::text[]" if items else "'{}'::text[]"


def row(q: dict) -> str:
    return (f"({lit(q['category'])}, {lit(q['question'])}, {lit(q['answer'])}, {arr(q.get('accepted', []))}, "
            f"{lit(q.get('hint'))}, {'true' if q.get('verified') else 'false'})")


def check_list(categories: dict[str, str]) -> str:
    return ", ".join(lit(c) for c in categories)


def schema_block(categories: dict[str, str], qs: list[dict]) -> str:
    counts = ", ".join(f"{label} {sum(q['category'] == c for q in qs)}" for c, label in categories.items())
    values = ",\n".join(row(q) for q in qs)
    return (f"{BEGIN} {len(qs)}문제 ({counts}) — scripts/build_quiz_bank.py가 quiz_bank.json으로 만든 부분, 직접 고치지 마세요\n"
            "-- 팀 검수가 끝난 문제만 verified = true. .env의 QUIZ_ONLY_VERIFIED=1이면 검수된 문제만 출제된다.\n"
            "INSERT INTO quiz_questions (category, question, answer, accepted, hint, verified) VALUES\n"
            f"{values};\n{END}\n")


def migration(categories: dict[str, str], qs: list[dict]) -> str:
    cats = check_list(categories)
    values = ",\n".join(row(q) for q in qs)
    keep = ",\n  ".join(lit(q["question"]) for q in qs)
    renames = "\n".join(
        f"UPDATE quiz_questions SET question = {lit(new)}, verified = false WHERE question = {lit(old)}\n"
        f"  AND NOT EXISTS (SELECT 1 FROM quiz_questions WHERE question = {lit(new)});"
        for old, new in MIGRATED_FROM.items())
    return f"""-- 문제은행 {len(qs)}문제로 바꾸기 (이미 쓰고 있는 DB용). scripts/build_quiz_bank.py가 만든 파일, 직접 고치지 마세요.
-- 서버가 켜질 때 app/migrate.py가 한 번만 적용한다. 여러 번 실행해도 결과가 같다.

-- 1) 새 분야를 받을 수 있게 분야 검사 바꾸기
ALTER TABLE quiz_questions DROP CONSTRAINT IF EXISTS quiz_questions_category_check;
ALTER TABLE quiz_questions ADD CONSTRAINT quiz_questions_category_check CHECK (category IN ({cats}));
ALTER TABLE play_sessions DROP CONSTRAINT IF EXISTS play_sessions_quiz_category_check;
ALTER TABLE play_sessions ADD CONSTRAINT play_sessions_quiz_category_check CHECK (quiz_category IN ({cats}));

-- 2) 문장이 바뀐 기존 문제: 같은 번호(id)를 유지한 채 문장만 바꾼다 (퀴즈 기록이 끊기지 않게)
{renames}

-- 3) 전체 문제: 문장이 같으면 내용을 고치고, 없으면 새로 넣는다
INSERT INTO quiz_questions (category, question, answer, accepted, hint, verified) VALUES
{values}
ON CONFLICT (question) DO UPDATE SET
  category = EXCLUDED.category, answer = EXCLUDED.answer, accepted = EXCLUDED.accepted,
  hint = EXCLUDED.hint, active = true,
  -- 팀이 검수한 문제는 정답·인정 표현·분야가 그대로면 검수 상태를 유지하고, 바뀌었으면 다시 검수하도록 JSON 값을 따른다
  verified = CASE WHEN quiz_questions.answer = EXCLUDED.answer AND quiz_questions.accepted = EXCLUDED.accepted
                       AND quiz_questions.category = EXCLUDED.category
                  THEN quiz_questions.verified OR EXCLUDED.verified ELSE EXCLUDED.verified END;

-- 4) 문제은행에서 빠진 문제는 지우지 않고 출제만 멈춘다 (예전 퀴즈 기록은 남도록)
UPDATE quiz_questions SET active = false WHERE question NOT IN (
  {keep});
"""


def main() -> None:
    categories, qs = load()
    sql = SCHEMA.read_text(encoding="utf-8")
    start = sql.index(BEGIN)
    end = sql.index(END, start) + len(END) + 1 if END in sql[start:] else len(sql)
    sql = sql[:start] + schema_block(categories, qs) + sql[end:]
    cats = check_list(categories)
    for col in ("category   TEXT NOT NULL CHECK (category IN (", "quiz_category   TEXT CHECK (quiz_category IN ("):
        i = sql.index(col) + len(col)
        sql = sql[:i] + cats + sql[sql.index("))", i):]
    SCHEMA.write_text(sql, encoding="utf-8")
    MIGRATION.parent.mkdir(exist_ok=True)
    MIGRATION.write_text(migration(categories, qs), encoding="utf-8")
    print(f"문제 {len(qs)}개, 분야 {len(categories)}개 → {SCHEMA.name}, {MIGRATION.relative_to(ROOT)}")


if __name__ == "__main__":
    sys.exit(main())
