"""후보 LLM 파일럿 비교: 같은 사례·같은 프롬프트·같은 검증으로 여러 모델을 돌려 결과를 표로 남긴다.

사례: scripts/pilot_cases.json (8개) × 조건 2개 (baseline = 기억 없음 / memory = 기억 1개 제공)
DB·서버 없이 ai/llm.py의 respond()를 직접 부른다. 키는 server/.env에서 읽는다.

실행 (server 폴더에서):
  python scripts/pilot_compare.py --dry-run                 # API 호출 없이 흐름만 확인 (가짜 AI 사용)
  python scripts/pilot_compare.py                           # 후보 7개 전부 (약 112회 호출)
  python scripts/pilot_compare.py --models claude-haiku-5-5,gpt-6-luna --cases 1,5

결과: pilot_results/<시각>/
  responses.csv  응답 1건당 1줄 (자동 검사 + 사람 채점 빈칸). 엑셀에서 바로 열림
  summary.csv    모델별 요약 (형식 준수율, 규칙 위반, 평균 응답시간, 비용)
  raw.jsonl      모델 원본 출력 (재검토용)
"""
from __future__ import annotations

import argparse
import csv
import json
import os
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


def build_input(case: dict, condition: str) -> tuple[list[dict], dict]:
    history = [{"seq": 1, "speaker": "AI", "text": "안녕하세요, 영자 님! 오늘 하루는 어떠세요?"},
               {"seq": 2, "speaker": "ELDER", "text": case["utterance"]}]
    memories = [{"id": MEMORY_ID, **case["memory"]}] if condition == "memory" else []
    context = {
        "event": "TURN", "today": date.today().isoformat(), "now": "14:00", "weekday": date.today().isoweekday(),
        "elder": {"id": 1, "name": "이영자"}, "memories": memories,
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
    if out.play.action == "START" and out.play.kind == "RECALL" and \
            out.play.memory_id not in ([MEMORY_ID] if condition == "memory" else []):
        issues.append(f"없는 기억으로 회상 놀이 시작: memory_id={out.play.memory_id}")
    if condition == "baseline":
        for name in case.get("forbidden_names_baseline", []):
            if name in out.say:
                issues.append(f"주지 않은 정보 생성: {name}")
    if case.get("expect_daily_category"):
        if any(d.category == case["expect_daily_category"] and "칼국수" in d.content for d in out.daily_info):
            issues.append("장기 선호(칼국수)를 오늘 식사로 기록")
    return issues


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="API 없이 가짜 AI로 흐름만 확인")
    ap.add_argument("--models", help="쉼표로 구분한 모델 ID (기본: 후보 전부)")
    ap.add_argument("--cases", help="쉼표로 구분한 사례 번호 (기본: 전부)")
    ap.add_argument("--repeat", type=int, default=1, help="같은 입력 반복 횟수 (응답 흔들림 확인용)")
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
                               "purpose": case["purpose"], "condition": condition, "repeat": rep,
                               "memory_given": case["memory"]["content"] if condition == "memory" else "",
                               "utterance": case["utterance"], "expected": case["expected"]}
                        started = time.perf_counter()
                        try:
                            result = (fake.respond if args.dry_run else llm.respond)(history, context)
                            out = RespondOut.model_validate(result)
                            issues = auto_checks(case, condition, out, elder_texts)
                            row.update(format_ok=1, error="", say=out.say,
                                       memory_candidates="; ".join(f"{m.kind}:{m.content}" for m in out.memory_candidates),
                                       daily_info="; ".join(f"{d.category}:{d.content}" for d in out.daily_info),
                                       daily_asked=int(out.daily_check.asked), play=out.play.action,
                                       auto_issues=" | ".join(issues), auto_issue_count=len(issues))
                        except Exception as e:  # 형식 위반·API 오류 = 서버에서는 대체 문장이 나가는 경우
                            row.update(format_ok=0, error=f"{type(e).__name__}: {str(e)[:200]}", say="",
                                       memory_candidates="", daily_info="", daily_asked="", play="",
                                       auto_issues="", auto_issue_count="")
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
