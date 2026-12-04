"""개인정보 마스킹: 외부 LLM API로 보내기 직전에, 사람을 특정할 수 있는 번호·주소를 가린다.

왜 여기서 하나
  - 대화가 바깥(해외 API 서버)으로 나가는 곳은 ai/llm.py 한 곳뿐이다. 그 출구에서 가리면 빠짐이 없다.
  - DB에는 원문이 남는다. 서버의 근거 검사(app/rules.py)는 원문과 비교하므로, AI가 가린 표시("[전화번호]")가 들어간
    기억·일상 후보는 근거가 맞지 않아 자동으로 버려진다 → 전화번호 같은 것이 장기 기억에 저장되는 일도 막힌다.

가리는 것: 전화번호, 주민등록번호, 계좌·카드번호(숫자 10자리 이상 묶음), 이메일, 상세 주소(도로명+번호, 번지, 동·호수)
가리지 않는 것: 이름(기억 기능의 핵심), 시·구·동 같은 넓은 지역, 나이·연도·날짜·금액 같은 일반 숫자
"""
from __future__ import annotations

import re
from typing import Any

_DIGIT_WORDS = "공영일이삼사오육륙칠팔구"

# 순서가 중요하다: 더 구체적인 것(주민번호·전화번호)을 먼저 가린다.
_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("이메일", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    # 주민등록번호: 생년월일(YYMMDD) + 성별 자리(1~8) + 6자리, 가운데 - 는 있어도 없어도 됨
    ("주민번호", re.compile(r"(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\s?-?\s?[1-8]\d{6}(?!\d)")),
    # 휴대전화·지역번호 (010-1234-5678, 010 1234 5678, 01012345678, 02-123-4567, 031.123.4567)
    ("전화번호", re.compile(r"(?<!\d)(?:01[016789]|0[2-6][0-9]?)[-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)")),
    # 소리 나는 대로 말한 전화번호 ("공일공 일이삼사 오육칠팔"): '공/영'으로 시작하는 숫자 말 9자 이상
    ("전화번호", re.compile(rf"[공영](?:\s?[{_DIGIT_WORDS}]){{8,}}")),
    # 계좌·카드번호: 숫자 묶음을 -나 띄어쓰기로 이은 것 중 숫자가 10자리 이상
    ("계좌번호", re.compile(r"(?<!\d)\d{2,6}(?:[-\s]\d{2,6}){1,4}(?!\d)")),
    ("계좌번호", re.compile(r"(?<!\d)\d{10,16}(?!\d)")),
    # 상세 주소: 도로명+건물번호, 번지, 동·호수
    #   "서울로 2번 갔어", "버스로 3시간"처럼 '~로 + 숫자 + 단위'는 주소가 아니므로 뒤에 단위가 오면 제외
    ("주소", re.compile(r"[가-힣0-9]+(?:로|길)\s?\d+(?:번길)?(?:\s?\d+)?(?:-\d+)?(?:번지)?"
                        r"(?![0-9]|\s?(?:년|월|일|시|분|초|살|세|개|명|번째|번(?!길|지)|원|층|주|마리|대|권|잔|그릇|시간|킬로|키로|미터|km|m|%))")),
    ("주소", re.compile(r"\d+(?:-\d+)?\s?번지")),
    ("주소", re.compile(r"\d+\s?동\s?\d+\s?호")),
]


def _count_digits(s: str) -> int:
    return sum(ch.isdigit() for ch in s)


def mask_text(text: str, counts: dict[str, int] | None = None) -> str:
    """문장 하나를 가린다. counts가 있으면 종류별로 가린 횟수를 더한다 (내용은 남기지 않음)."""
    if not text:
        return text
    for kind, pat in _PATTERNS:
        def repl(m: re.Match, kind=kind) -> str:
            s = m.group(0)
            if kind == "계좌번호" and _count_digits(s) < 10:        # 날짜(2026-11-30)·짧은 숫자는 그대로
                return s
            if counts is not None:
                counts[kind] = counts.get(kind, 0) + 1
            return f"[{kind}]"
        text = pat.sub(repl, text)
    return text


def mask_payload(obj: Any, counts: dict[str, int] | None = None, skip_keys: tuple[str, ...] = ("required_output",)) -> Any:
    """LLM에 보낼 입력(dict·list·str)을 통째로 훑어 글자 값만 가린다. 응답 형식 설명(required_output)은 건드리지 않는다."""
    if isinstance(obj, str):
        return mask_text(obj, counts)
    if isinstance(obj, list):
        return [mask_payload(x, counts, skip_keys) for x in obj]
    if isinstance(obj, dict):
        return {k: (v if k in skip_keys else mask_payload(v, counts, skip_keys)) for k, v in obj.items()}
    return obj
