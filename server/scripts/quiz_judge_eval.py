"""퀴즈 정답 판정 정확도 평가 (계획서 목표: 90% 이상). API를 쓰지 않는다.

서버 규칙 app/rules.py의 judge_quiz를, 문제은행 원본 quiz_bank.json의 모든 문제에 대해 어르신이 실제로 할 법한 답변 형태로 시험한다.
각 답변에는 사람이 정한 정답 라벨(맞음/틀림)이 붙어 있고, 판정 결과와 비교해 정확도를 구한다.

답변 형태 (문제마다)
  맞음으로 봐야 하는 답: 정답 그대로 / 존댓말 어미("~요", "~예요") / 추측("아마 ~일걸", "~ 같은데") /
                         되묻기("~ 아닌가?") / 머뭇거림("음... ~?") / 띄어쓰기 섞임 / 인정 표현(있을 때)
  틀림으로 봐야 하는 답: "몰라" / 같은 분야 다른 문제의 정답 / "~ 아니고 (다른 답)" / "~는 아니야" /
                         여러 개 찍기("(다른 답) 아니면 ~?")
  분야 확장(속담·명절)으로 추가: 말끝 바꿈("오는 말이 고와요" → "고와", 맞음) / 문제·힌트에 나온 다른 정답과 함께 말함
                         ("제주도 한라산", 맞음) / 속담 앞부분만("외양간", 틀림)
라벨 기준은 팀 합의가 필요하다. 특히 '되묻기'(맞음)와 '여러 개 찍기'(틀림)는 정책에 따라 달라질 수 있다.

실행: python scripts/quiz_judge_eval.py   → pilot_results/quiz_eval_results.csv, 화면 요약
"""
from __future__ import annotations

import csv
import re
import sys
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.rules import judge_quiz, normalize  # noqa: E402


def load_bank() -> list[dict]:
    return json.loads((ROOT / "quiz_bank.json").read_text(encoding="utf-8"))["questions"]


def has_batchim(word: str) -> bool:
    ch = word[-1]
    return "가" <= ch <= "힣" and (ord(ch) - 0xAC00) % 28 != 0


def variants(q: dict, other: str, others: list[str]) -> list[tuple[str, str, int]]:
    a = q["answer"]
    yo = "이에요" if has_batchim(a) else "예요"
    ilgeol = "일걸" if has_batchim(a) else "일걸"
    out = [
        ("정답 그대로", a, 1),
        ("존댓말 어미", f"{a}{yo}", 1),
        ("짧은 존댓말", f"{a}요", 1),
        ("추측(아마 ~일걸)", f"아마 {a}{ilgeol}", 1),
        ("추측(~ 같은데)", f"{a} 같은데", 1),
        ("되묻기(~ 아닌가?)", f"{a} 아닌가?", 1),
        ("머뭇거림", f"음... {a}?", 1),
        ("띄어쓰기 섞임", f"{a[0]} {a[1:]}" if len(a) > 1 else f"{a} ", 1),
        ("몰라", "몰라", 0),
        ("다른 답", other, 0),
        ("부정(~ 아니고 다른 답)", f"{a} 아니고 {other}", 0),
        ("부정(~는 아니야)", f"{a}{'은' if has_batchim(a) else '는'} 아니야", 0),
        ("여러 개 찍기", f"{other} 아니면 {a}?", 0),
    ]
    out += [(f"인정 표현", acc, 1) for acc in q["accepted"]]
    # 말끝 바꿈: 인정 표현이 "~요"로 끝나면 반말로 ("오는 말이 고와요" → "오는 말이 고와")
    out += [("말끝 바꿈(반말)", acc[:-1], 1) for acc in q["accepted"] if acc.endswith("요") and len(acc) > 4]
    # 문제·힌트에 나온 말(다른 문제의 정답이기도 한 말)을 정답과 함께 말함 → 찍기가 아니므로 맞음
    told = normalize(q["question"] + (q.get("hint") or ""))
    echo = next((o for o in others if len(normalize(o)) >= 2 and normalize(o) in told), None)
    if echo:
        out.append(("힌트 말 섞음", f"{echo} {a}", 1))
    # 속담 앞부분만: 뜻이 완성되지 않으면 틀림 ("외양간 고친다" → "외양간")
    head = a.split()[0] if " " in a else None
    if q["category"] == "PROVERB" and head and len(head) >= 2:
        out.append(("앞부분만(속담)", head, 0))
    return out


def main():
    bank = load_bank()
    for i, q in enumerate(bank, 1):
        q["source"] = "기존" if i <= 30 else "추가"
    print(f"문제 {len(bank)}개")
    # 문제·힌트가 정답(또는 인정 표현)을 그대로 드러내는지 점검
    leaks = [(q["question"], q["answer"], a) for q in bank for a in [q["answer"], *q["accepted"]]
             if len(normalize(a)) >= 2 and (normalize(a) in normalize(q.get("hint", "")) or normalize(a) in normalize(q["question"]))]
    for question, answer, a in leaks:
        print(f"  [정답 노출] {question[:40]} → '{a}'가 문제나 힌트에 들어 있음 (정답 {answer})")
    by_cat = defaultdict(list)
    for q in bank:
        by_cat[q["category"]].append(q)

    results = []
    for q in bank:
        own = {q["answer"], *q["accepted"]}      # 같은 정답을 가진 다른 문제는 '다른 답'으로 쓰지 않는다
        peers = [p for p in by_cat[q["category"]] if p is not q and p["answer"] not in own]
        other = peers[0]["answer"]
        others = [x for p in peers for x in [p["answer"], *p["accepted"]] if x not in own]
        context = f'{q["question"]} {q.get("hint") or ""}'
        for kind, said, gold in variants(q, other, others):
            got = int(judge_quiz(said, q["answer"], q["accepted"], others, context=context))
            results.append({"source": q["source"], "category": q["category"], "question": q["question"], "answer": q["answer"],
                            "답변 형태": kind, "어르신 답변": said, "정답 라벨": gold, "서버 판정": got,
                            "일치": int(got == gold)})

    out = ROOT / "pilot_results" / "quiz_eval_results.csv"
    out.parent.mkdir(exist_ok=True)
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        w.writeheader()
        w.writerows(results)

    n = len(results)
    acc = sum(r["일치"] for r in results) / n
    tp = sum(r["정답 라벨"] == 1 and r["서버 판정"] == 1 for r in results)
    fn = sum(r["정답 라벨"] == 1 and r["서버 판정"] == 0 for r in results)
    fp = sum(r["정답 라벨"] == 0 and r["서버 판정"] == 1 for r in results)
    tn = sum(r["정답 라벨"] == 0 and r["서버 판정"] == 0 for r in results)
    print(f"퀴즈 정답 판정 정확도: {acc:.1%} ({sum(r['일치'] for r in results)}/{n}건, 목표 90%)")
    print(f"  맞는 답을 맞다고 함 {tp} / 맞는 답을 틀렸다고 함 {fn} / 틀린 답을 맞다고 함 {fp} / 틀린 답을 틀렸다고 함 {tn}")
    print("\n답변 형태별 정확도")
    kinds = defaultdict(list)
    for r in results:
        kinds[r["답변 형태"]].append(r["일치"])
    for k, v in kinds.items():
        print(f"  {k:<22} {sum(v)}/{len(v)} ({sum(v) / len(v):.0%})")
    print("\n분야별 정확도")
    cats = defaultdict(list)
    for r in results:
        cats[r["category"]].append(r["일치"])
    for k, v in cats.items():
        print(f"  {k:<10} {sum(v)}/{len(v)} ({sum(v) / len(v):.1%})")
    for src in ("기존", "추가"):
        part = [r for r in results if r["source"] == src]
        print(f"  [{src} 문제] {sum(r['일치'] for r in part) / len(part):.1%} ({sum(r['일치'] for r in part)}/{len(part)})")
    print("\n틀린 판정 예시")
    for r in [r for r in results if not r["일치"]][:25]:
        print(f"  [{r['답변 형태']}] 정답 '{r['answer']}' / 답변 '{r['어르신 답변']}' → 라벨 {r['정답 라벨']}, 판정 {r['서버 판정']}")
    print(f"\n저장: {out}")


if __name__ == "__main__":
    main()
