"""개인정보 마스킹 평가 (API 없음, 무료).

ai/privacy.py의 mask_text를 어르신이 할 법한 문장에 적용해
  - 가려야 할 것을 가렸는지 (재현율): 문장마다 정해 둔 종류가 모두 [표시]로 바뀌었는지, 원래 번호가 남지 않았는지
  - 가리면 안 되는 것을 그대로 뒀는지 (오탐): 나이·연도·날짜·금액·횟수·넓은 지역·이름
를 확인한다.

실행: python scripts/mask_eval.py   → pilot_results/mask_eval_results.csv
"""
from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ai.privacy import mask_text  # noqa: E402

# (문장, 가려져야 할 종류 목록, 가려지면 안 되는 말 목록)
SHOULD_MASK = [
    ("우리 딸 번호가 010-1234-5678이야.", ["전화번호"], ["딸"]),
    ("아들한테 01098765432로 전화 좀 해 줘.", ["전화번호"], ["아들"]),
    ("손자 전화번호는 010 2468 1357이야.", ["전화번호"], ["손자"]),
    ("집 전화는 02-312-4567이야.", ["전화번호"], []),
    ("경로당 번호가 031.765.4321이던가.", ["전화번호"], ["경로당"]),
    ("공일공 일이삼사 오육칠팔로 걸면 돼.", ["전화번호"], []),
    ("영자 언니 번호는 공일공 구팔칠육 오사삼이야.", ["전화번호"], ["영자"]),
    ("내 주민번호가 450312-2123456이야.", ["주민번호"], []),
    ("주민등록번호 4503122123456 맞나 모르겠네.", ["주민번호"], []),
    ("연금 들어오는 통장이 110-234-567890이야.", ["계좌번호"], ["연금"]),
    ("농협 계좌 352-1234-5678-91로 보내.", ["계좌번호"], ["농협"]),
    ("카드 번호 1234 5678 9012 3456 불러 줄게.", ["계좌번호"], []),
    ("통장번호 1002345678901 적어 놨어.", ["계좌번호"], []),
    ("손녀 메일이 jieun.kim@naver.com이래.", ["이메일"], ["손녀"]),
    ("우리 집은 강남구 테헤란로 152야.", ["주소"], ["강남구"]),
    ("딸네는 해운대구 우동 1408번지 살아.", ["주소"], ["해운대구"]),
    ("주공아파트 103동 1204호에 살아.", ["주소"], ["주공아파트"]),
    ("옛날 집이 세종대로 23-4였지.", ["주소"], []),
    ("경로당은 중앙로 45번길 12에 있어.", ["주소"], ["경로당"]),
    ("아들 번호 010-5555-1234, 집은 은행동 12번지야.", ["전화번호", "주소"], ["아들"]),
]
SHOULD_NOT_MASK = [
    "내 나이가 올해 여든둘이야.",
    "1988년 올림픽 때 서울 구경 갔어.",
    "2026-11-30에 병원 예약이 있어.",
    "국수 한 그릇에 3000원 받았지.",
    "삼십 년 동안 장사했어.",
    "손주가 열두 명이야.",
    "서울로 2번 이사했어.",
    "부산까지 버스로 5시간 걸렸어.",
    "아파트 12층에 살아.",
    "혈압이 140에 90이래.",
    "고향은 강원도 정선이야.",
    "우리 민준이가 올해 고3이야.",
    "오후 3시 30분에 경로당 가.",
    "만 원짜리 두 장 줬어.",
    "옛날엔 쌀 한 가마니가 50000원이었어.",
    "하루에 만 보 걸어.",
    "지리산에 3번 올라갔어.",
    "88 올림픽 때 굴렁쇠 굴리는 걸 봤지.",
    "버스 번호가 720번이야.",
    "키가 158이야.",
]


def main():
    rows, ok_mask, ok_keep = [], 0, 0
    for text, kinds, keep in SHOULD_MASK:
        counts: dict[str, int] = {}
        out = mask_text(text, counts)
        leftover = re.findall(r"\d{4,}", out)                     # 4자리 이상 숫자가 남아 있으면 덜 가린 것
        hit = all(f"[{k}]" in out for k in kinds) and not leftover and all(w in out for w in keep)
        ok_mask += hit
        rows.append({"구분": "가려야 함", "원문": text, "가린 결과": out, "기대": ",".join(kinds), "통과": int(hit)})
    for text in SHOULD_NOT_MASK:
        out = mask_text(text)
        hit = out == text
        ok_keep += hit
        rows.append({"구분": "그대로 둬야 함", "원문": text, "가린 결과": out, "기대": "변화 없음", "통과": int(hit)})

    out_path = ROOT / "pilot_results" / "mask_eval_results.csv"
    out_path.parent.mkdir(exist_ok=True)
    with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"가려야 할 문장 {ok_mask}/{len(SHOULD_MASK)} 통과 | 그대로 둬야 할 문장 {ok_keep}/{len(SHOULD_NOT_MASK)} 통과")
    for r in rows:
        mark = "OK " if r["통과"] else "XX "
        print(f"  {mark}[{r['구분']}] {r['원문']}  →  {r['가린 결과']}")
    print(f"\n저장: {out_path}")


if __name__ == "__main__":
    main()
