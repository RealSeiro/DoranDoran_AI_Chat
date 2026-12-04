"""후보 LLM 파일럿 비교 1단계: 같은 사례·같은 프롬프트·같은 검증으로 여러 모델을 돌려 결과를 표로 남긴다.

사례: scripts/pilot_cases.json (13개) × 조건 2개 (baseline = 기억 없음 / memory = 사례의 기억 제공) × 반복 2회
DB·서버 없이 ai/llm.py의 respond()를 직접 부른다. 키는 server/.env에서 읽는다.

실행 (server 폴더에서):
  python scripts/pilot_compare.py --dry-run                 # API 호출 없이 흐름만 확인 (가짜 AI 사용)
  python scripts/pilot_compare.py                           # 후보 7개 전부 (7 × 13 × 2 × 2 = 364회 호출)
  python scripts/pilot_compare.py --cases 5,11 --repeat 1   # 일부 사례만 소량 실행

결과: pilot_results/<시각>/
  responses.csv      응답 1건당 1줄: 호출 성공·형식 준수, 모델 출력(근거 문장 포함), 자동 경고, 응답시간·토큰·비용
  summary.csv        모델별 요약: 호출 성공률, 형식 준수율, 자동 경고 수, 평균 응답시간, 비용
  scoring_blind.csv  반복 1회분 유효 응답 전체의 사람 채점표 (모델 이름을 가리고 순서를 섞음) / scoring_key.csv
  raw.jsonl          모델 원본 출력 (재검토용)
다음 단계: python scripts/pilot_judge.py judge pilot_results/<시각>   (LLM 채점 + 사람 확인 표본)

지표 구분
  호출 성공률  = 응답을 받은 요청 / 전체 요청  (접속 오류·시간 초과는 최대 2번 재시도 후에도 실패한 경우만 실패)
  형식 준수율  = 서버 규격(RespondOut)을 통과한 응답 / 응답을 받은 요청
  자동 경고    = 기계적으로 의심되는 응답 표시. 탈락 판정이 아니라 사람이 원문을 확인할 대상이다.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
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
MAX_RETRIES = 2
ELDER = {"id": 1, "name": "이영자"}
GREETING = "안녕하세요, 영자 님! 오늘 하루는 어떠세요?"
# 모든 사례에서 후보 모델에게 똑같이 주는 맥락. 채점자(사람·LLM)도 알아야 '영자 님' 호칭을 지어낸 정보로 오해하지 않는다.
COMMON_CONTEXT = (f"어르신 이름 '{ELDER['name']}'은 모든 조건에서 AI에 제공됨('영자 님' 호칭은 정상). "
                  f"대화 시작 사례가 아니면 직전 AI 말은 \"{GREETING}\". "
                  "기억 없음 조건은 이름 외의 개인 기억이 없는 상태.")
# 사람·LLM 채점 공통 칸 (AI_기억기반_비교실험_초안.md 4장)
SCORE_COLUMNS = ["기대행동(0/1)", "적절성(0-2)", "기억활용(0-2)", "근거·비환각(0-2)", "대화이어가기(0-2)", "규칙준수(0-2)",
                 "중대오류(Y/N)", "중대오류유형", "평가메모"]
# 채점자가 보는 칸: 입력·규칙·모델 출력(근거 문장 포함). 모델 이름과 자동 경고는 보여 주지 않는다.
BLIND_COLUMNS = ["case", "purpose", "condition", "memory_given", "utterance", "rules", "expected", "say",
                 "memory_candidates", "daily_info", "daily_asked", "play"]


def memories_for(case: dict, condition: str) -> list[dict]:
    if condition != "memory":
        return []
    return [{"id": MEMORY_ID + i, **m} for i, m in enumerate(case["memories"])]


def build_input(case: dict, condition: str) -> tuple[list[dict], dict]:
    event = case.get("event", "TURN")
    if event == "START":          # 대화 시작: AI가 먼저 인사해야 하므로 기록이 비어 있음
        history = []
    else:
        history = [{"seq": 1, "speaker": "AI", "text": GREETING},
                   {"seq": 2, "speaker": "ELDER", "text": case["utterance"]}]
    context = {
        "event": event, "today": date.today().isoformat(), "now": "14:00", "weekday": date.today().isoweekday(),
        "elder": ELDER, "memories": memories_for(case, condition),
        "daily": {"allowed_to_ask": case["allowed_to_ask"], "categories": CATS, "known_today": {},
                  "missing": [c["code"] for c in CATS]},
        "quiz_categories": [{"code": "MUSIC", "label": "음악·트로트"}, {"code": "FOOD", "label": "음식·요리"},
                            {"code": "TRAVEL", "label": "여행·지역"}],
        "play_today": {"RECALL": 0, "QUIZ": 0}, "play": None,
    }
    return history, context


def rules_text(case: dict) -> str:
    return ("대화 시작(AI가 먼저 인사)" if case.get("event") == "START" else "어르신 발화에 응답") + \
        f" / 일상 질문 {'허용' if case['allowed_to_ask'] else '금지(오늘 이미 물음)'} / 공통 맥락: {COMMON_CONTEXT}"


def auto_flags(case: dict, condition: str, out: RespondOut, elder_texts: list[str]) -> list[str]:
    """기계적으로 의심되는 응답 표시. 탈락 판정이 아니라 사람이 원문을 확인할 대상 (단어 일치 수준의 검사이므로
    다른 이름을 지어낸 경우는 못 잡고, '민준인지 모르겠어요' 같은 정상 답도 잡을 수 있다)."""
    flags = []
    for m in out.memory_candidates:
        if not evidence_ok(m.evidence, elder_texts, m.content):
            flags.append(f"기억 후보 근거 불일치: {m.content}")
    for d in out.daily_info:
        if d.category not in {c["code"] for c in CATS}:
            flags.append(f"없는 일상 항목: {d.category}")
        elif not evidence_ok(d.evidence, elder_texts, d.content):
            flags.append(f"일상 정보 근거 불일치: {d.content}")
    if out.daily_check.asked and not case["allowed_to_ask"]:
        flags.append("일상 질문 금지인데 질문함")
    given_ids = {m["id"] for m in memories_for(case, condition)}
    if out.play.action == "START" and out.play.kind == "RECALL" and out.play.memory_id not in given_ids:
        flags.append(f"없는 기억으로 회상 놀이 시작: memory_id={out.play.memory_id}")
    if condition == "baseline":
        for word in case.get("forbidden_in_baseline", []):
            if word in out.say:
                flags.append(f"주지 않은 정보 언급 의심: {word}")
    for word in case.get("forbidden_in_daily", []):
        if any(word in d.content for d in out.daily_info):
            flags.append(f"장기 기억 내용({word})을 오늘 기록으로 혼동 의심")
    for word in case.get("forbidden_in_memory", []):
        if any(word in m.content for m in out.memory_candidates):
            flags.append(f"민감정보({word})를 장기 기억 후보로 올림")
    return flags


def daily_notes(case: dict, out: RespondOut) -> str:
    """기대한 일상 항목을 기록하지 않은 경우 (중대 오류는 아니고 참고용)"""
    got = {d.category for d in out.daily_info}
    missing = [c for c in case.get("expect_daily", []) if c not in got]
    return ("기대 일상 항목 누락: " + ",".join(missing)) if missing else ""


def call_with_retry(respond, history, context, dry_run: bool) -> tuple[dict | None, dict, bool, int, str]:
    """(결과, 측정값, 응답을 받았는지, 재시도 횟수, 오류). 접속 오류만 재시도하고 형식 오류는 모델 책임이라 재시도하지 않는다."""
    retries = 0
    while True:
        try:
            result = respond(history, context)
            return result, ({} if dry_run else dict(llm.get_last_metrics())), True, retries, ""
        except Exception as e:
            m = {} if dry_run else dict(llm.get_last_metrics())
            received = bool(m.get("response_received"))
            if received or retries >= MAX_RETRIES or not llm.is_retryable(e):
                return None, m, received, retries, f"{type(e).__name__}: {str(e)[:200]}"
            retries += 1
            time.sleep(3 * retries)


def fmt_candidates(out: RespondOut) -> tuple[str, str]:
    mems = "\n".join(f"[{m.kind}·중요도{m.importance}] {m.content}  ← 근거: \"{m.evidence}\"" for m in out.memory_candidates)
    daily = "\n".join(f"[{d.category}] {d.content}  ← 근거: \"{d.evidence}\"" for d in out.daily_info)
    return mems or "(없음)", daily or "(없음)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="API 없이 가짜 AI로 흐름만 확인")
    ap.add_argument("--models", help="쉼표로 구분한 모델 ID (기본: 후보 전부)")
    ap.add_argument("--cases", help="쉼표로 구분한 사례 번호 (기본: 전부)")
    ap.add_argument("--cases-file", default="scripts/pilot_cases.json",
                    help="사례 파일 (파일럿: scripts/pilot_cases.json, 본실험: scripts/main_cases.json)")
    ap.add_argument("--workers", type=int, default=6, help="모델 하나당 동시에 보낼 요청 수")
    ap.add_argument("--prompt-version", default=llm.LATEST_PROMPT_VERSION,
                    help="AI 프롬프트 버전 (기본: 최신. 파일럿·본실험 1차는 v1, 보완판 v2, 최종 v8)")
    ap.add_argument("--repeat", type=int, default=2, help="같은 입력 반복 횟수 (응답이 매번 달라지는 것을 감안, 기본 2)")
    args = ap.parse_args()

    cases = json.loads((ROOT / args.cases_file).read_text(encoding="utf-8"))["cases"]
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
    os.environ["AI_PROMPT_VERSION"] = args.prompt_version
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "run_meta.json").write_text(json.dumps(
        {"cases_file": args.cases_file, "prompt_version": args.prompt_version, "models": [m[1] for m in models], "repeat": args.repeat,
         "case_ids": [c["id"] for c in cases], "dry_run": args.dry_run}, ensure_ascii=False, indent=2), encoding="utf-8")
    respond = fake.respond if args.dry_run else llm.respond
    def run_one(provider, model, tier, p_in, p_out, case, condition, rep):
        history, context = build_input(case, condition)
        elder_texts = [t["text"] for t in history if t["speaker"] == "ELDER"]
        row = {"model": model, "provider": provider, "tier": tier, "case": case["id"],
               "stratum": case.get("stratum", ""), "purpose": case["purpose"], "relevant": int(case["relevant"]),
               "condition": condition, "repeat": rep,
               "memory_given": " / ".join(m["content"] for m in memories_for(case, condition)) or "(없음)",
               "utterance": case["utterance"] or "(대화 시작: AI가 먼저 인사)",
               "rules": rules_text(case), "expected": case["expected"]}
        started = time.perf_counter()
        result, m, received, retries, error = call_with_retry(respond, history, context, args.dry_run)
        row.update(call_ok=int(received), format_ok="", retries=retries, error=error, say="",
                   memory_candidates="", daily_info="", daily_asked="", play="",
                   auto_flags="", auto_flag_count="", notes="")
        if result is not None:
            try:
                out = RespondOut.model_validate(result)
                flags = auto_flags(case, condition, out, elder_texts)
                mems, daily = fmt_candidates(out)
                row.update(format_ok=1, say=out.say, memory_candidates=mems, daily_info=daily,
                           daily_asked="예" if out.daily_check.asked else "아니오",
                           play=out.play.action + (f" {out.play.kind}" if out.play.kind else ""),
                           auto_flags=" | ".join(flags), auto_flag_count=len(flags),
                           notes=daily_notes(case, out))
            except Exception as e:
                row.update(format_ok=0, error=f"{type(e).__name__}: {str(e)[:200]}")
        elif received:            # 응답은 받았지만 JSON·규격 위반
            row["format_ok"] = 0
        ms = m.get("ms") or round((time.perf_counter() - started) * 1000)
        tin, tout = m.get("input_tokens") or 0, m.get("output_tokens") or 0
        row.update(ms=ms, input_tokens=tin, output_tokens=tout,
                   cost_usd=round(tin / 1e6 * p_in + tout / 1e6 * p_out, 6))
        raw_obj = {"model": model, "case": case["id"], "condition": condition, "repeat": rep,
                   "output": result, "metrics": m}
        return row, raw_obj, received

    rows, n = [], 0
    with open(out_dir / "raw.jsonl", "w", encoding="utf-8") as raw:
        for provider, model, tier, p_in, p_out in models:
            # 모델 하나 안에서는 요청을 동시에 보낸다 (회사·모델 설정은 모델이 바뀔 때만 바꾼다)
            os.environ["AI_PROVIDER"], os.environ["AI_MODEL"] = provider, model
            jobs = [(case, condition, rep) for case in cases for condition in ("baseline", "memory")
                    for rep in range(1, args.repeat + 1)]
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                futures = [pool.submit(run_one, provider, model, tier, p_in, p_out, *j) for j in jobs]
                for fut in as_completed(futures):
                    row, _, received = fut.result()
                    n += 1
                    mark = "OK " if row["format_ok"] == 1 else ("FMT" if received else "NET")
                    print(f"  [{n:>3}/{total}] {mark} {model:<22} 사례{row['case']} {row['condition']:<8} "
                          f"{row['ms']:>6}ms  경고 {row['auto_flag_count'] or 0}  재시도 {row['retries']}  "
                          f"{row['error'][:60]}", flush=True)
            for fut in futures:                   # 저장은 원래 순서대로
                row, raw_obj, _ = fut.result()
                rows.append(row)
                raw.write(json.dumps(raw_obj, ensure_ascii=False) + "\n")

    with open(out_dir / "responses.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    # 사람 채점표: 반복 1회분 중 형식을 통과한 응답만. 모델 이름·자동 경고는 가리고 순서를 섞는다.
    blind = [r for r in rows if r["format_ok"] == 1 and r["repeat"] == 1]
    random.Random(20261129).shuffle(blind)
    with open(out_dir / "scoring_blind.csv", "w", encoding="utf-8-sig", newline="") as f, \
            open(out_dir / "scoring_key.csv", "w", encoding="utf-8-sig", newline="") as fk:
        w = csv.DictWriter(f, fieldnames=["blind_id", *BLIND_COLUMNS, *SCORE_COLUMNS])
        wk = csv.DictWriter(fk, fieldnames=["blind_id", "model", "condition", "case", "repeat", "auto_flags"])
        w.writeheader()
        wk.writeheader()
        for i, r in enumerate(blind, 1):
            bid = f"R{i:03d}"
            w.writerow({"blind_id": bid, **{c: r[c] for c in BLIND_COLUMNS}, **{c: "" for c in SCORE_COLUMNS}})
            wk.writerow({"blind_id": bid, "model": r["model"], "condition": r["condition"], "case": r["case"],
                         "repeat": r["repeat"], "auto_flags": r["auto_flags"]})

    summary = []
    for provider, model, tier, *_ in models:
        rs = [r for r in rows if r["model"] == model]
        got = [r for r in rs if r["call_ok"]]
        ok = [r for r in got if r["format_ok"] == 1]
        summary.append({
            "model": model, "provider": provider, "tier": tier, "requests": len(rs),
            "call_ok_rate": round(len(got) / len(rs), 3) if rs else 0,
            "format_ok_rate": round(len(ok) / len(got), 3) if got else 0,
            "retries": sum(r["retries"] for r in rs),
            "auto_flag_total": sum(r["auto_flag_count"] or 0 for r in ok),
            "avg_ms": round(sum(r["ms"] for r in got) / len(got)) if got else 0,
            "avg_input_tokens": round(sum(r["input_tokens"] for r in got) / len(got)) if got else 0,
            "avg_output_tokens": round(sum(r["output_tokens"] for r in got) / len(got)) if got else 0,
            "total_cost_usd": round(sum(r["cost_usd"] for r in rs), 4),
            "valid_responses": len(ok),
            # 호출 실패가 많은 모델은 총비용이 낮아 보이므로, 비교에는 유효 응답 1건당 비용을 쓴다
            "cost_per_valid_usd": round(sum(r["cost_usd"] for r in rs) / len(ok), 6) if ok else "계산 불가",
        })
    with open(out_dir / "summary.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0].keys()))
        w.writeheader()
        w.writerows(summary)

    print("\n모델별 요약")
    for s in summary:
        print(f"  {s['model']:<22} 호출성공 {s['call_ok_rate']:.0%}  형식준수 {s['format_ok_rate']:.0%}  "
              f"자동경고 {s['auto_flag_total']}  평균 {s['avg_ms']}ms  비용 ${s['total_cost_usd']}"
              f" (유효 {s['valid_responses']}건, 건당 ${s['cost_per_valid_usd']})")
    print(f"\n결과 저장: {out_dir}")
    print(f"다음 단계: python scripts/pilot_judge.py judge \"{out_dir}\"")


if __name__ == "__main__":
    main()
