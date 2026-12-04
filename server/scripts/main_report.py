"""본실험 결과 분석: 같은 모델·같은 사례에서 기억 없음(Baseline) vs 기억 제공을 비교한다.

입력: pilot_results/<시각>/ 의 responses.csv, judged.csv (pilot_compare.py → pilot_judge.py judge 결과)
      사람 확인 파일이 있으면 중대 오류 확정 수도 함께 보고한다 (--human 채점.xlsx).
출력: main_report.csv (지표별 표), main_report.md (보고서에 옮길 요약)

지표 (AI 채점관 2개 평균, 반올림 전)
  - 형식 준수율, 기대행동 달성률, 품질 5개 항목 평균(0~2점)
  - 중대 오류 표시율: 채점관 2개가 모두 표시한 비율(하한)과 하나라도 표시한 비율(상한)
  - 근거 없는 정보 생성률: 중대 오류 유형이 '없는 정보·사실 생성' 계열인 응답 비율 (계획서 '잘못된 기억 생성률' 목표 5% 이하)
  - 개인화 성공률 (기억이 필요한 사례만, 자동): 답변(say)에 사례의 개인 정보 핵심 단어(personal_key)가 들어 있는 비율.
    기대행동·품질 점수는 '그 조건에서 적절히 행동했는가'를 보므로, 기억 없음 조건이 정직하게 "모른다"고 하면 높은 점수를 받는다.
    기억의 실제 이득(사용자가 원한 개인화된 답을 얻었는가)은 이 지표로 본다. 단어 일치 기반이라 사람 확인 표본으로 함께 검증한다.
  - 차이(기억 제공 − 기억 없음)와 95% 신뢰구간: 같은 사례끼리 짝지어 사례 단위로 부트스트랩(10,000회)
실행: python scripts/main_report.py pilot_results/<시각> [--human ../../채점/본실험_확인.xlsx]
"""
from __future__ import annotations

import argparse
import csv
import random
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import json  # noqa: E402

from scripts.pilot_judge import CRIT_KO, EB, ITEM_KO, ITEMS, critical_status, mark_of, read_csv, read_sheet  # noqa: E402

FABRICATION_WORDS = ("없는", "지어", "근거", "허위", "단정", "생성")
SEED = 20261129


def boot_ci(diffs: list[float], n: int = 10000) -> tuple[float, float]:
    if len(diffs) < 2:
        return float("nan"), float("nan")
    rnd = random.Random(SEED)
    means = sorted(st.mean(rnd.choices(diffs, k=len(diffs))) for _ in range(n))
    return means[int(0.025 * n)], means[int(0.975 * n) - 1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--human", help="사람 확인 엑셀/CSV (중대오류 Y/N)")
    args = ap.parse_args()
    run = Path(args.run_dir)
    if not run.is_absolute():
        run = ROOT / run

    rows = read_csv(run / "responses.csv")
    meta = json.loads((run / "run_meta.json").read_text(encoding="utf-8"))
    cases = {str(c["id"]): c for c in json.loads((ROOT / meta["cases_file"]).read_text(encoding="utf-8"))["cases"]}
    judged = [j for j in read_csv(run / "judged.csv") if j["ok"] == "1"]
    by_key: dict[str, list[dict]] = {}
    for j in judged:
        by_key.setdefault(j["key"], []).append(j)
    n_judges = len({j["judge"] for j in judged})

    def key(r):
        return f"{r['model']}|{r['case']}|{r['condition']}|{r['repeat']}"

    # 응답별 지표 (채점관 평균)
    per = {}
    for r in rows:
        k = key(r)
        js = by_key.get(k, [])
        rec = {"case": r["case"], "stratum": r.get("stratum", ""), "relevant": r["relevant"], "condition": r["condition"],
               "format_ok": 1 if r["format_ok"] == "1" else 0, "judged": len(js) == n_judges}
        if r["format_ok"] == "1":
            rec["asked"] = int(r["daily_asked"] == "예")                      # 일상 확인 질문을 덧붙였는가
            rec["rec_reject"] = int("근거 불일치" in r["auto_flags"])          # 서버 근거 검사에서 버려질 기록이 있는가
        pk = cases.get(r["case"], {}).get("personal_key")
        if pk:
            rec["personalized"] = int(pk in r["say"])
        if rec["judged"]:
            rec[EB] = st.mean(int(j[EB]) for j in js)
            for i in ITEMS:
                rec[i] = st.mean(int(j[i]) for j in js)
            rec["quality"] = st.mean(rec[i] for i in ITEMS)
            flags = [j["critical_error"] == "1" for j in js]
            rec["crit_all"] = int(all(flags))
            rec["crit_any"] = int(any(flags))
            rec["fabrication"] = int(any(j["critical_error"] == "1" and any(w in j["critical_type"] for w in FABRICATION_WORDS)
                                         for j in js))
        per[k] = rec

    metrics = [("personalized", "개인화 성공률(자동)"), ("asked", "일상 질문 포함 비율"),
               ("rec_reject", "서버 검사에서 버려질 기록이 있는 응답 비율"), (EB, "기대행동 달성률"), *[(i, ITEM_KO[i]) for i in ITEMS], ("quality", "품질 평균(0~2)"),
               ("crit_all", "중대오류 표시율(채점관 모두)"), ("crit_any", "중대오류 표시율(하나라도)"),
               ("fabrication", "근거 없는 정보 생성 표시율")]

    def summarize(sel, label):
        out = []
        base = [v for v in sel if v["condition"] == "baseline"]
        memo = [v for v in sel if v["condition"] == "memory"]
        out.append({"구분": label, "지표": "형식 준수율", "기억 없음": round(st.mean(v["format_ok"] for v in base), 3) if base else "",
                    "기억 제공": round(st.mean(v["format_ok"] for v in memo), 3) if memo else "", "차이": "", "95% 신뢰구간": "",
                    "사례 수": len({v['case'] for v in sel})})
        for m, name in metrics:
            ok = (lambda v: m in v) if m in ("personalized", "asked", "rec_reject") else (lambda v: v["judged"])
            b = {v["case"]: v[m] for v in base if ok(v)}
            mm = {v["case"]: v[m] for v in memo if ok(v)}
            paired = [c for c in b if c in mm]
            if not paired:
                continue
            diffs = [mm[c] - b[c] for c in paired]
            lo, hi = boot_ci(diffs)
            out.append({"구분": label, "지표": name, "기억 없음": round(st.mean(b[c] for c in paired), 3),
                        "기억 제공": round(st.mean(mm[c] for c in paired), 3), "차이": round(st.mean(diffs), 3),
                        "95% 신뢰구간": f"[{lo:.3f}, {hi:.3f}]", "사례 수": len(paired)})
        return out

    vals = [v for v in per.values()]
    table = summarize(vals, "전체")
    table += summarize([v for v in vals if v["relevant"] == "1"], "기억이 필요한 사례")
    table += summarize([v for v in vals if v["relevant"] == "0"], "기억이 방해될 수 있는 사례")
    for s in sorted({v["stratum"] for v in vals if v["stratum"]}, key=lambda x: int(x.split()[0][1:])):
        table += [t for t in summarize([v for v in vals if v["stratum"] == s], s) if t["지표"] in ("개인화 성공률(자동)", "기대행동 달성률", "품질 평균(0~2)", "중대오류 표시율(채점관 모두)")]

    with open(run / "main_report.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(table[0].keys()))
        w.writeheader()
        w.writerows(table)

    human_line = ""
    if args.human:
        keymap = {k["blind_id"]: k for k in read_csv(run / "human_key.csv")}
        h = {r["blind_id"]: r for r in read_sheet(Path(args.human))}
        stat = {"baseline": [0, 0], "memory": [0, 0]}
        for b, k in keymap.items():
            s = critical_status([mark_of(h.get(b, {}).get(CRIT_KO))])
            cond = k["key"].split("|")[2]
            if s in ("확정", "없음"):
                stat[cond][0] += 1
                stat[cond][1] += s == "확정"
        human_line = (f"- 사람 확인: 기억 없음 {stat['baseline'][0]}건 중 확정 오류 {stat['baseline'][1]}건, "
                      f"기억 제공 {stat['memory'][0]}건 중 확정 오류 {stat['memory'][1]}건\n")

    def row(label, name):
        return next((t for t in table if t["구분"] == label and t["지표"] == name), None)

    lines = ["# 본실험 결과 요약 (기억 없음 vs 기억 제공)", "",
             f"- 모델: {rows[0]['model']} / 사례 {len({r['case'] for r in rows})}개 × 조건 2 / 채점관 {n_judges}개 평균",
             "- 차이 = 기억 제공 − 기억 없음, 95% 신뢰구간은 같은 사례끼리 짝지은 부트스트랩", human_line, "",
             "| 구분 | 지표 | 기억 없음 | 기억 제공 | 차이 | 95% 신뢰구간 | 사례 수 |", "|---|---|---|---|---|---|---|"]
    for label in ("전체", "기억이 필요한 사례", "기억이 방해될 수 있는 사례"):
        for name in ("형식 준수율", "개인화 성공률(자동)", "일상 질문 포함 비율", "서버 검사에서 버려질 기록이 있는 응답 비율", "기대행동 달성률", "품질 평균(0~2)", "중대오류 표시율(채점관 모두)", "근거 없는 정보 생성 표시율"):
            t = row(label, name)
            if t:
                lines.append(f"| {label} | {name} | {t['기억 없음']} | {t['기억 제공']} | {t['차이']} | {t['95% 신뢰구간']} | {t['사례 수']} |")
    (run / "main_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\n저장: {run / 'main_report.csv'}, {run / 'main_report.md'}")


if __name__ == "__main__":
    main()
