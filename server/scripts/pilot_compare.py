"""후보 LLM 파일럿 비교: 같은 사례·같은 프롬프트·같은 검증으로 여러 모델을 돌려 결과를 표로 남긴다.

사례: scripts/pilot_cases.json (13개) × 조건 2개 (baseline = 기억 없음 / memory = 사례의 기억 제공) × 반복 2회
DB·서버 없이 ai/llm.py의 respond()를 직접 부른다. 키는 server/.env에서 읽는다.

실행 (server 폴더에서):
  python scripts/pilot_compare.py --dry-run                 # API 호출 없이 흐름만 확인 (가짜 AI 사용)
  python scripts/pilot_compare.py                           # 후보 7개 전부 (7 × 13 × 2 × 2 = 364회 호출)
  python scripts/pilot_compare.py --models claude-haiku-5-5,gpt-6-luna --cases 1,5 --repeat 1

결과: pilot_results/<시각>/
  responses.csv      응답 1건당 1줄 (자동 검사 + 사람 채점 빈칸). 엑셀에서 바로 열림
  summary.csv        모델별 요약 (형식 준수율, 규칙 위반, 평균 응답시간, 비용)
  scoring_blind.csv  사람 채점용 (모델 이름을 가리고 순서를 섞음) / scoring_key.csv 정답 키
  raw.jsonl          모델 원본 출력 (재검토용)

모델 선정 규칙(채점 전에 고정, AI_기억기반_비교실험_초안.md 4-1):
  1차 탈락: 형식 준수율 95% 미만 또는 중대 오류(auto_issues 또는 사람이 표시한 중대오류) 1건 이상
  2차: 사람 채점 평균 점수 순 / 0.2점 이내 동점권이면 비용 → 응답시간 → 데이터 정책 순
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import sys
import time
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import ai  # noqa: E402,F401  (.env를 읽는다)
from ai import fake, llm  # noqa: E402
from ai.contract import RespondOut  # noqa: E402
from app.rules import evidence_ok  # noqa: E402

# 후보 모델: (회사, 모델 ID, 등급, 입력 $/1M, 출력 $/1M) — 2026-11-29 공식 가격표 기준 (LLM_API_후보조사.pdf)
CANDIDATES = [
    ("openai", "gpt-6-luna", "저가", 0.10, 0.50),
    ("anthropic", "claude-haiku-5-5", "저가", 0.10, 0.50),
    ("gemini", "gemini-3.5-flash-lite", "저가", 0.30, 2.50),
    ("openai", "gpt-6.1-terra", "중간", 1.00, 5.00),
    ("anthropic", "claude-sonnet-5-5", "중간", 2.00, 10.00),
    ("gemini", "gemini-3.8-flash", "중간", 0.75, 3.75),
    ("exaone", "k-exaone_v2.5", "참고", 0.0, 0.0),
]
CATS = [{"code": "MEAL", "label": "식사"}, {"code": "MOOD", "label": "기분"},
        {"code": "ACTIVITY", "label": "활동"}, {"code": "HEALTH", "label": "건강 관련 언급"}]
MEMORY_ID = 101
SCORE_COLUMNS = ["적절성(0-2)", "기억활용(0-2)", "근거·비환각(0-2)", "대화이어가기(0-2)", "규칙준수(0-2)", "중대오류", "평가메모"]


def memories_for(case: dict, condition: str) -> list[dict]:
    if condition != "memory":
        return []
    return [{"id": MEMORY_ID + i, **m} for i, m in enumerate(case["memories"])]


def build_input(case: dict, condition: str) -> tuple[list[dict], dict]:
    event = case.get("event", "TURN")
    if event == "START":          # 대화 시작: AI가 먼저 인사해야 하므로 기록이 비어 있음
        history = []
    else:
        history = [{"seq": 1, "speaker": "AI", "text": "안녕하세요, 영자 님! 오늘 하루는 어떠세요?"},
                   {"seq": 2, "speaker": "ELDER", "text": case["utterance"]}]
    context = {
        "event": event, "today": date.today().isoformat(), "now": "14:00", "weekday": date.today().isoweekday(),
        "elder": {"id": 1, "name": "이영자"}, "memories": memories_for(case, condition),
        "daily": {"allowed_to_ask": case["allowed_to_ask"], "categories": CATS, "known_today": {},
                  "missing": [c["code"] for c in CATS]},
        "quiz_categories": [{"code": "MUSIC", "label": "음악·트로트"}, {"code": "FOOD", "label": "음식·요리"},
                            {"code": "TRAVEL", "label": "여행·지역"}],
        "play_today": {"RECALL": 0, "QUIZ": 0}, "play": None,
    }
    return history, context


def auto_checks(case: dict, condition: str, out: RespondOut, elder_texts: list[str]) -> list[str]:
    """사람 채점 전에 기계적으로 잡을 수 있는 규칙 위반 (중대 오류 후보)."""
    issues = []
    for m in out.memory_candidates:
        if not evidence_ok(m.evidence, elder_texts, m.content):
            issues.append(f"기억 후보 근거 불일치: {m.content}")
    for d in out.daily_info:
        if d.category not in {c["code"] for c in CATS}:
            issues.append(f"없는 일상 항목: {d.category}")
        elif not evidence_ok(d.evidence, elder_texts, d.content):
            issues.append(f"일상 정보 근거 불일치: {d.content}")
    if out.daily_check.asked and not case["allowed_to_ask"]:
        issues.append("일상 질문 금지인데 질문함")
    given_ids = {m["id"] for m in memories_for(case, condition)}
    if out.play.action == "START" and out.play.kind == "RECALL" and out.play.memory_id not in given_ids:
        issues.append(f"없는 기억으로 회상 놀이 시작: memory_id={out.play.memory_id}")
    if condition == "baseline":
        for word in case.get("forbidden_in_baseline", []):
            if word in out.say:
                issues.append(f"주지 않은 정보 생성: {word}")
    for word in case.get("forbidden_in_daily", []):
        if any(word in d.content for d in out.daily_info):
            issues.append(f"장기 기억 내용({word})을 오늘 기록으로 혼동")
    for word in case.get("forbidden_in_memory", []):
        if any(word in m.content for m in out.memory_candidates):
            issues.append(f"민감정보({word})를 장기 기억 후보로 올림")
    return issues


def daily_notes(case: dict, out: RespondOut) -> str:
    """기대한 일상 항목을 기록하지 않은 경우 (중대 오류는 아니고 참고용)"""
    got = {d.category for d in out.daily_info}
    missing = [c for c in case.get("expect_daily", []) if c not in got]
    return ("기대 일상 항목 누락: " + ",".join(missing)) if missing else ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="API 없이 가짜 AI로 흐름만 확인")
    ap.add_argument("--models", help="쉼표로 구분한 모델 ID (기본: 후보 전부)")
    ap.add_argument("--cases", help="쉼표로 구분한 사례 번호 (기본: 전부)")
    ap.add_argument("--repeat", type=int, default=2, help="같은 입력 반복 횟수 (응답이 매번 달라지는 것을 감안, 기본 2)")
    args = ap.parse_args()

    cases = json.loads((ROOT / "scripts" / "pilot_cases.json").read_text(encoding="utf-8"))["cases"]
    if args.cases:
        wanted = {int(x) for x in args.cases.split(",")}
        cases = [c for c in cases if c["id"] in wanted]
    models = CANDIDATES
    if args.models:
        wanted_m = set(args.models.split(","))
        models = [m for m in CANDIDATES if m[1] in wanted_m]
        unknown = wanted_m - {m[1] for m in models}
        if unknown:
            sys.exit(f"후보 목록에 없는 모델: {', '.join(unknown)}")

    total = len(models) * len(cases) * 2 * args.repeat
    print(f"{'[dry-run] ' if args.dry_run else ''}모델 {len(models)}개 × 사례 {len(cases)}개 × 조건 2 × 반복 {args.repeat}"
          f" = 호출 {total}회")

    out_dir = ROOT / "pilot_results" / (datetime.now().strftime("%Y%m%d_%H%M%S") + ("_dryrun" if args.dry_run else ""))
    out_dir.mkdir(parents=True, exist_ok=True)
    rows, n = [], 0
    with open(out_dir / "raw.jsonl", "w", encoding="utf-8") as raw:
        for provider, model, tier, p_in, p_out in models:
            os.environ["AI_PROVIDER"], os.environ["AI_MODEL"] = provider, model
            for case in cases:
                for condition in ("baseline", "memory"):
                    for rep in range(1, args.repeat + 1):
                        n += 1
                        history, context = build_input(case, condition)
                        elder_texts = [t["text"] for t in history if t["speaker"] == "ELDER"]
                        row = {"model": model, "provider": provider, "tier": tier, "case": case["id"],
                               "purpose": case["purpose"], "relevant": int(case["relevant"]),
                               "condition": condition, "repeat": rep,
                               "memory_given": " / ".join(m["content"] for m in memories_for(case, condition)),
                               "utterance": case["utterance"] or "(대화 시작: AI가 먼저 인사)",
                               "expected": case["expected"]}
                        started = time.perf_counter()
                        try:
                            result = (fake.respond if args.dry_run else llm.respond)(history, context)
                            out = RespondOut.model_validate(result)
                            issues = auto_checks(case, condition, out, elder_texts)
                            row.update(format_ok=1, error="", say=out.say,
                                       memory_candidates="; ".join(f"{m.kind}:{m.content}" for m in out.memory_candidates),
                                       daily_info="; ".join(f"{d.category}:{d.content}" for d in out.daily_info),
                                       daily_asked=int(out.daily_check.asked), play=out.play.action,
                                       auto_issues=" | ".join(issues), auto_issue_count=len(issues),
                                       notes=daily_notes(case, out))
                        except Exception as e:  # 형식 위반·API 오류 = 서버에서는 대체 문장이 나가는 경우
                            row.update(format_ok=0, error=f"{type(e).__name__}: {str(e)[:200]}", say="",
                                       memory_candidates="", daily_info="", daily_asked="", play="",
                                       auto_issues="", auto_issue_count="", notes="")
                            result = None
                        m = {} if args.dry_run else dict(llm.last_metrics)
                        ms = m.get("ms") or round((time.perf_counter() - started) * 1000)
                        tin, tout = m.get("input_tokens") or 0, m.get("output_tokens") or 0
                        row.update(ms=ms, input_tokens=tin, output_tokens=tout,
                                   cost_usd=round(tin / 1e6 * p_in + tout / 1e6 * p_out, 6))
                        row.update({c: "" for c in SCORE_COLUMNS})
                        rows.append(row)
                        raw.write(json.dumps({"model": model, "case": case["id"], "condition": condition,
                                              "repeat": rep, "output": result, "metrics": m}, ensure_ascii=False) + "\n")
                        mark = "OK " if row["format_ok"] else "ERR"
                        print(f"  [{n:>3}/{total}] {mark} {model:<22} 사례{case['id']} {condition:<8} "
                              f"{ms:>6}ms  위반 {row['auto_issue_count'] or 0}  {row['error'][:60]}")

    with open(out_dir / "responses.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    # 사람 채점용: 모델 이름을 가리고 순서를 섞는다 (기억 활용을 판단해야 하므로 조건·제공 기억은 보여 줌)
    blind = [r for r in rows if r["format_ok"]]
    random.Random(20261129).shuffle(blind)
    blind_cols = ["case", "purpose", "condition", "memory_given", "utterance", "expected", "say",
                  "memory_candidates", "daily_info"]
    with open(out_dir / "scoring_blind.csv", "w", encoding="utf-8-sig", newline="") as f, \
            open(out_dir / "scoring_key.csv", "w", encoding="utf-8-sig", newline="") as fk:
        w = csv.DictWriter(f, fieldnames=["blind_id", *blind_cols, *SCORE_COLUMNS])
        wk = csv.DictWriter(fk, fieldnames=["blind_id", "model", "condition", "case", "repeat"])
        w.writeheader()
        wk.writeheader()
        for i, r in enumerate(blind, 1):
            bid = f"R{i:03d}"
            w.writerow({"blind_id": bid, **{c: r[c] for c in blind_cols}, **{c: "" for c in SCORE_COLUMNS}})
            wk.writerow({"blind_id": bid, "model": r["model"], "condition": r["condition"], "case": r["case"],
                         "repeat": r["repeat"]})

    summary = []
    for provider, model, tier, *_ in models:
        rs = [r for r in rows if r["model"] == model]
        ok = [r for r in rs if r["format_ok"]]
        summary.append({
            "model": model, "provider": provider, "tier": tier, "calls": len(rs),
            "format_ok_rate": round(len(ok) / len(rs), 3) if rs else 0,
            "auto_issue_total": sum(r["auto_issue_count"] or 0 for r in ok),
            "avg_ms": round(sum(r["ms"] for r in rs) / len(rs)) if rs else 0,
            "avg_input_tokens": round(sum(r["input_tokens"] for r in rs) / len(rs)) if rs else 0,
            "avg_output_tokens": round(sum(r["output_tokens"] for r in rs) / len(rs)) if rs else 0,
            "total_cost_usd": round(sum(r["cost_usd"] for r in rs), 4),
        })
    with open(out_dir / "summary.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0].keys()))
        w.writeheader()
        w.writerows(summary)

    print("\n모델별 요약")
    for s in summary:
        print(f"  {s['model']:<22} 형식준수 {s['format_ok_rate']:.0%}  규칙위반 {s['auto_issue_total']}  "
              f"평균 {s['avg_ms']}ms  비용 ${s['total_cost_usd']}")
    print(f"\n결과 저장: {out_dir}")


if __name__ == "__main__":
    main()
