"""프롬프트 버전 비교: 같은 사례·같은 조건으로 돌린 두 실행(예: v1, v2)의 지표를 짝지어 비교한다.

실행: python scripts/compare_versions.py pilot_results/<v1 시각> pilot_results/<v2 시각>
출력: 화면 표 + <v2 폴더>/version_compare.csv / .md
차이(v2 − v1)의 95% 신뢰구간은 같은 사례·조건끼리 짝지어 부트스트랩(10,000회)으로 구한다.
"""
from __future__ import annotations

import csv
import json
import random
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.pilot_judge import EB, ITEMS, read_csv  # noqa: E402


def load(run: Path) -> tuple[dict, str]:
    meta = json.loads((run / "run_meta.json").read_text(encoding="utf-8"))
    cases = {str(c["id"]): c for c in json.loads((ROOT / meta["cases_file"]).read_text(encoding="utf-8"))["cases"]}
    judged = [j for j in read_csv(run / "judged.csv") if j["ok"] == "1"]
    n_j = len({j["judge"] for j in judged})
    by: dict[str, list] = {}
    for j in judged:
        by.setdefault(j["key"], []).append(j)
    out = {}
    for r in read_csv(run / "responses.csv"):
        k = f"{r['model']}|{r['case']}|{r['condition']}|{r['repeat']}"
        rec = {"stratum": r.get("stratum", ""), "relevant": r["relevant"], "condition": r["condition"]}
        if r["format_ok"] == "1":
            rec["asked"] = int(r["daily_asked"] == "예")
            rec["rec_reject"] = int("근거 불일치" in r["auto_flags"])
            pk = cases[r["case"]].get("personal_key")
            if pk:
                rec["personalized"] = int(pk in r["say"])
        js = by.get(k, [])
        if len(js) == n_j and js:
            rec[EB] = st.mean(int(j[EB]) for j in js)
            rec["continuation"] = st.mean(int(j["continuation"]) for j in js)
            rec["quality"] = st.mean(st.mean(int(j[i]) for i in ITEMS) for j in js)
            rec["crit_all"] = int(all(j["critical_error"] == "1" for j in js))
        out[(r["case"], r["condition"])] = rec
    return out, meta.get("prompt_version", "v1")


def boot(diffs):
    if len(diffs) < 2:
        return float("nan"), float("nan")
    rnd = random.Random(20261129)
    ms = sorted(st.mean(rnd.choices(diffs, k=len(diffs))) for _ in range(10000))
    return ms[250], ms[9749]


def main():
    a_dir, b_dir = (Path(p) if Path(p).is_absolute() else ROOT / p for p in sys.argv[1:3])
    a, va = load(a_dir)
    b, vb = load(b_dir)
    metrics = [("personalized", "개인화 성공률(자동)"), ("asked", "일상 질문 포함 비율"),
               ("rec_reject", "서버 검사에서 버려질 기록이 있는 응답 비율"), (EB, "기대행동 달성률"),
               ("continuation", "대화 이어가기(0~2)"), ("quality", "품질 평균(0~2)"), ("crit_all", "중대오류 표시율(채점관 모두)")]
    groups = [("전체", lambda r: True), ("기억 제공 조건", lambda r: r["condition"] == "memory"),
              ("기억 없음 조건", lambda r: r["condition"] == "baseline"),
              ("S9 대화 시작 (기억 제공)", lambda r: r["stratum"].startswith("S9") and r["condition"] == "memory")]
    rows = []
    for gname, f in groups:
        for m, name in metrics:
            keys = [k for k in a if k in b and f(a[k]) and m in a[k] and m in b[k]]
            if not keys:
                continue
            d = [b[k][m] - a[k][m] for k in keys]
            lo, hi = boot(d)
            rows.append({"구분": gname, "지표": name, va: round(st.mean(a[k][m] for k in keys), 3),
                         vb: round(st.mean(b[k][m] for k in keys), 3), "차이": round(st.mean(d), 3),
                         "95% 신뢰구간": f"[{lo:.3f}, {hi:.3f}]", "건수": len(keys)})
    fields = ["구분", "지표", va, vb, "차이", "95% 신뢰구간", "건수"]
    with open(b_dir / "version_compare.csv", "w", encoding="utf-8-sig", newline="") as fp:
        w = csv.DictWriter(fp, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    lines = [f"# 프롬프트 {va} vs {vb} 비교 (같은 사례·조건 짝지음)", "",
             "| " + " | ".join(fields) + " |", "|" + "---|" * len(fields)]
    lines += ["| " + " | ".join(str(r[c]) for c in fields) + " |" for r in rows]
    (b_dir / "version_compare.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
