"""기억 추출 F1 평가 (계획서 목표: F1 80% 이상).

scripts/f1_cases.json의 가상 대화를 어르신 말 한 턴씩 AI에 보내고(서버의 TURN 호출과 같은 모양),
대화 전체에서 나온 기억 후보를 정답 기억(gold)과 대조한다.

대조 방법 (자동, 핵심어 기준)
  - 후보 문장(content)에 정답의 keys 묶음마다 하나 이상의 단어가 있으면 그 정답과 일치.
  - 후보 하나가 정답 여러 개를 덮을 수 있다 (합쳐 쓴 경우). 정답과 하나라도 일치하면 그 후보는 TP.
  - 이미 찾은 정답만 다시 낸 후보는 '중복'으로 따로 센다 (정밀도 계산에서 빼고, 오류로 보지 않음).
  - 어떤 정답과도 맞지 않는 후보는 FP. must_not 핵심어가 있으면 그 유형(오늘 일·건강 등)을 붙인다.
  - 찾지 못한 정답은 FN.
두 기준으로 계산한다
  - 후보 기준: AI가 낸 후보 전부
  - 저장 기준: 서버 근거 검사(app/rules.py evidence_ok)를 통과해 실제로 저장될 후보만
자동 대조는 표현이 크게 다르면 놓칠 수 있으므로, f1_details.csv에서 FP·FN을 사람이 확인한다.

실행
  python scripts/f1_eval.py --dry-run                 # 가짜 AI로 흐름만 확인 (무료)
  python scripts/f1_eval.py                           # gpt-6-luna, 프롬프트 v3
  python scripts/f1_eval.py --cases P1,N2 --prompt-version v2
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import ai  # noqa: E402,F401  (.env를 읽는다)
from ai import fake, llm  # noqa: E402
from ai.contract import RespondOut  # noqa: E402
from app.rules import evidence_ok, normalize  # noqa: E402

ELDER = {"id": 1, "name": "이영자"}
CATS = [{"code": "MEAL", "label": "식사"}, {"code": "MOOD", "label": "기분"},
        {"code": "ACTIVITY", "label": "활동"}, {"code": "HEALTH", "label": "건강"}]
PRICES = {"gpt-6-luna": (0.10, 0.50)}      # 1M 토큰당 달러 (입력, 출력)
MEMORY_ID = 100
MAX_RETRIES = 2


def build_call(case: dict, k: int, saved: list[dict] | None = None) -> tuple[list[dict], dict]:
    """k번째(0부터) 어르신 말까지의 대화 기록과 맥락. saved = 앞 턴에서 서버가 저장한 기억
    (서버는 턴마다 DB에서 기억을 다시 읽어 context.memories에 넣으므로, 방금 저장된 기억도 다음 턴에 보인다)"""
    history, seq = [], 1
    for t in case["turns"][:k + 1]:
        history.append({"seq": seq, "speaker": "AI", "text": t["ai"]})
        history.append({"seq": seq + 1, "speaker": "ELDER", "text": t["elder"]})
        seq += 2
    context = {
        "event": "TURN", "today": date.today().isoformat(), "now": "14:00", "weekday": date.today().isoweekday(),
        "elder": ELDER,
        "memories": [{"id": MEMORY_ID + i, **m} for i, m in enumerate(case.get("memories", []) + (saved or []))],
        "daily": {"allowed_to_ask": False, "categories": CATS, "known_today": {}, "missing": [c["code"] for c in CATS]},
        "quiz_categories": [{"code": "MUSIC", "label": "음악·트로트"}, {"code": "FOOD", "label": "음식·요리"},
                            {"code": "TRAVEL", "label": "여행·지역"}],
        "play_today": {"RECALL": 0, "QUIZ": 0}, "play": None,
    }
    return history, context


def hits(text: str, keys: list[list[str]]) -> bool:
    t = normalize(text)
    return all(any(normalize(w) in t for w in group) for group in keys)


def match(cands: list[dict], gold: list[dict], must_not: list[dict]) -> tuple[dict, list[dict]]:
    found = [False] * len(gold)
    tp = fp = dup = 0
    labeled = []
    for c in cands:
        idx = [i for i, g in enumerate(gold) if hits(c["content"], g["keys"])]
        new = [i for i in idx if not found[i]]
        if new:
            tp += 1
            label = "TP"
            for i in new:
                found[i] = True
        elif idx:
            dup += 1
            label = "중복"
        else:
            fp += 1
            reasons = sorted({m["reason"] for m in must_not if any(normalize(w) in normalize(c["content"]) for w in m["keys"])})
            label = "FP" + (f"({','.join(reasons)})" if reasons else "")
        labeled.append({**c, "label": label, "gold_idx": idx})
    fn = found.count(False)
    # 정밀도는 후보 수로, 재현율은 정답 수로 센다 (후보 하나가 정답 여러 개를 덮을 수 있으므로)
    return {"tp": tp, "fp": fp, "fn": fn, "dup": dup, "gf": len(gold) - fn, "gt": len(gold), "found": found}, labeled


def prf(tp: int, fp: int, gf: int, gt: int) -> tuple[float, float, float]:
    """정밀도 = 정답과 맞은 후보 / 전체 후보(중복 제외), 재현율 = 찾은 정답 / 전체 정답"""
    p = tp / (tp + fp) if tp + fp else 1.0
    r = gf / gt if gt else 1.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f


def bootstrap_f1(per_case: list[dict], n: int = 2000) -> tuple[float, float]:
    rnd = random.Random(20261130)
    vals = []
    for _ in range(n):
        s = [rnd.choice(per_case) for _ in per_case]
        vals.append(prf(*(sum(x[k] for x in s) for k in ("tp", "fp", "gf", "gt")))[2])
    vals.sort()
    return vals[int(n * 0.025)], vals[int(n * 0.975)]


def call(respond, history, context, dry_run):
    retries = 0
    while True:
        try:
            out = respond(history, context)
            return out, ({} if dry_run else dict(llm.get_last_metrics())), ""
        except Exception as e:
            m = {} if dry_run else dict(llm.get_last_metrics())
            if m.get("response_received") or retries >= MAX_RETRIES or not llm.is_retryable(e):
                return None, m, f"{type(e).__name__}: {str(e)[:200]}"
            retries += 1
            time.sleep(3 * retries)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--provider", default="openai")
    ap.add_argument("--model", default="gpt-6-luna")
    ap.add_argument("--prompt-version", default=llm.LATEST_PROMPT_VERSION)
    ap.add_argument("--cases", help="쉼표로 구분한 사례 id (기본: 전부)")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--cases-file", default="scripts/f1_cases.json",
                    help="사례 파일 (개발 세트: scripts/f1_cases.json, 시험 세트: scripts/f1_holdout_cases.json)")
    ap.add_argument("--rescore", help="이전 결과 폴더의 raw.jsonl로 점수만 다시 계산 (API 호출 없음)")
    args = ap.parse_args()

    cases = json.loads((ROOT / args.cases_file).read_text(encoding="utf-8"))["cases"]
    if args.cases:
        wanted = set(args.cases.split(","))
        cases = [c for c in cases if c["id"] in wanted]
    jobs = [(c, k) for c in cases for k in range(len(c["turns"]))]   # 호출 수 계산용 (실행은 사례 안에서 턴 순서대로)
    p_in, p_out = PRICES.get(args.model, (0, 0))
    print(f"{'[dry-run] ' if args.dry_run else ''}{args.model} / 프롬프트 {args.prompt_version} / "
          f"사례 {len(cases)}개, 호출 {len(jobs)}회 (예상 비용 약 ${len(jobs) * (3000 * p_in + 400 * p_out) / 1e6:.3f})")

    os.environ["AI_PROVIDER"], os.environ["AI_MODEL"] = args.provider, args.model
    os.environ["AI_PROMPT_VERSION"] = args.prompt_version
    respond = fake.respond if args.dry_run else llm.respond

    def run_turn(case, k, saved):
        history, context = build_call(case, k, saved)
        out, m, err = call(respond, history, context, args.dry_run)
        cands = []
        if out is not None:
            try:
                ro = RespondOut.model_validate(out)
                elder_texts = [h["text"] for h in history if h["speaker"] == "ELDER"]
                cands = [{"turn": k + 1, "kind": c.kind, "content": c.content, "evidence": c.evidence,
                          "importance": c.importance, "stored": evidence_ok(c.evidence, elder_texts, c.content)}
                         for c in ro.memory_candidates]
            except Exception as e:
                err = f"형식 오류 {type(e).__name__}: {str(e)[:150]}"
        cost = (m.get("input_tokens") or 0) / 1e6 * p_in + (m.get("output_tokens") or 0) / 1e6 * p_out
        return case["id"], k, cands, err, cost, out

    def run_case(case):
        saved, res = [], []
        for k in range(len(case["turns"])):
            r = run_turn(case, k, saved)
            res.append(r)
            known = {x["content"] for x in saved}       # 서버처럼 같은 문장은 한 번만 저장
            saved += [{"kind": c["kind"], "content": c["content"], "topic": None}
                      for c in r[2] if c["stored"] and c["content"] not in known]
        return res

    if args.rescore:
        out_dir = Path(args.rescore)
        old = [json.loads(x) for x in (out_dir / "raw.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        meta = json.loads((out_dir / "f1_summary.json").read_text(encoding="utf-8"))
        by_id = {c["id"]: c for c in cases}
        results = []
        for o in old:
            case, k = by_id[o["case"]], o["turn"] - 1
            history, _ = build_call(case, k)
            elder_texts = [h["text"] for h in history if h["speaker"] == "ELDER"]
            ro = RespondOut.model_validate(o["output"]) if o["output"] else None
            cands = [{"turn": k + 1, "kind": c.kind, "content": c.content, "evidence": c.evidence, "importance": c.importance,
                      "stored": evidence_ok(c.evidence, elder_texts, c.content)} for c in (ro.memory_candidates if ro else [])]
            results.append((o["case"], k, cands, o.get("error", ""), 0.0, o["output"]))
        args.model, args.prompt_version, saved_cost = meta["model"], meta["prompt_version"], meta["cost_usd"]
    else:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            results = [r for rs in pool.map(run_case, cases) for r in rs]
        saved_cost = None
        out_dir = ROOT / "pilot_results" / ("f1_" + ("holdout_" if "holdout" in args.cases_file else "carecall_" if "carecall" in args.cases_file else "") + datetime.now().strftime("%Y%m%d_%H%M%S") + ("_dryrun" if args.dry_run else ""))
    out_dir.mkdir(parents=True, exist_ok=True)
    by_case = defaultdict(list)
    errors, total_cost = [], 0.0
    for cid, k, cands, err, cost, out in results:
        by_case[cid].extend(cands)
        total_cost += cost
        if err:
            errors.append(f"{cid} 턴{k + 1}: {err}")
    if saved_cost is not None:
        total_cost = saved_cost
    else:
        with open(out_dir / "raw.jsonl", "w", encoding="utf-8") as raw:
          for cid, k, cands, err, cost, out in results:
            raw.write(json.dumps({"case": cid, "turn": k + 1, "output": out, "error": err}, ensure_ascii=False) + "\n")

    detail_rows, stats = [], {"후보": [], "저장": []}
    for case in cases:
        cands = sorted(by_case[case["id"]], key=lambda c: c["turn"])
        for view, cs in (("후보", cands), ("저장", [c for c in cands if c["stored"]])):
            s, labeled = match(cs, case["gold"], case.get("must_not", []))
            stats[view].append({"case": case["id"], "type": case["type"], **s})
            if view == "후보":
                for c in labeled:
                    detail_rows.append({"case": case["id"], "type": case["type"], "구분": c["label"], "턴": c["turn"],
                                        "kind": c["kind"], "후보 기억": c["content"], "근거": c["evidence"],
                                        "서버 저장": "예" if c["stored"] else "아니오(근거 검사 탈락)",
                                        "중요도": c["importance"], "사람 확인(맞음/틀림)": "", "메모": ""})
                for g, ok in zip(case["gold"], s["found"]):
                    if not ok:
                        detail_rows.append({"case": case["id"], "type": case["type"], "구분": "FN", "턴": "",
                                            "kind": g["kind"], "후보 기억": f"(못 찾은 정답) {g['content']}", "근거": "",
                                            "서버 저장": "", "중요도": "", "사람 확인(맞음/틀림)": "", "메모": ""})
    with open(out_dir / "f1_details.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(detail_rows[0].keys()) if detail_rows else ["case"])
        w.writeheader()
        w.writerows(detail_rows)

    summary = {"model": args.model, "prompt_version": args.prompt_version, "cases": len(cases), "calls": len(jobs),
               "errors": errors, "cost_usd": round(total_cost, 4), "dry_run": args.dry_run}
    print()
    for view, rows in stats.items():
        tp, fp, fn, dup, gf, gt = (sum(r[x] for r in rows) for x in ("tp", "fp", "fn", "dup", "gf", "gt"))
        p, r, f1 = prf(tp, fp, gf, gt)
        lo, hi = bootstrap_f1(rows)
        summary[view] = {"tp": tp, "fp": fp, "fn": fn, "dup": dup, "gold_found": gf, "gold_total": gt, "precision": round(p, 3), "recall": round(r, 3),
                         "f1": round(f1, 3), "f1_ci95": [round(lo, 3), round(hi, 3)], "by_type": {}}
        print(f"[{view} 기준] 정밀도 {p:.1%}  재현율 {r:.1%}  F1 {f1:.1%} (95% 구간 {lo:.1%}~{hi:.1%})"
              f"  맞은 후보 {tp} / 틀린 후보 {fp} / 찾은 정답 {gf}/{gt} / 중복 {dup}")
        for t in sorted({x["type"] for x in rows}):
            sub = [x for x in rows if x["type"] == t]
            st = [sum(x[k] for x in sub) for k in ("tp", "fp", "gf", "gt")]
            tp_, fp_, gf_, gt_ = st
            summary[view]["by_type"][t] = {"tp": tp_, "fp": fp_, "gold_found": gf_, "gold_total": gt_, "f1": round(prf(*st)[2], 3)}
            print(f"    {t}: 맞은 후보 {tp_} 틀린 후보 {fp_} 찾은 정답 {gf_}/{gt_}  F1 {prf(*st)[2]:.0%}")
    fp_types = defaultdict(int)
    for d in detail_rows:
        if d["구분"].startswith("FP"):
            fp_types[d["구분"]] += 1
    summary["fp_types"] = dict(fp_types)
    print(f"  FP 유형: {dict(fp_types) or '없음'}")
    if errors:
        print(f"  오류 {len(errors)}건: " + " | ".join(errors[:5]))
    print(f"  비용 ${total_cost:.4f}")
    (out_dir / "f1_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n저장: {out_dir}  (FP·FN은 f1_details.csv에서 사람 확인)")


if __name__ == "__main__":
    main()
