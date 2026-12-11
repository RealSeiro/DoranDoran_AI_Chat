"""서버 규칙: LLM에 맡기지 않고 코드로 정하는 것들 (기획 v2 '시스템 규칙과의 역할 분리')."""
import re

_ENDINGS = ("이에요", "예요", "이요", "입니다", "이지요", "지요", "이지", "지", "이죠", "죠", "요", "이잖아", "잖아",
            "이야", "야", "인가", "같아", "인듯", "일걸", "일거야")


def normalize(text: str) -> str:
    """비교용으로 다듬기: 소문자, 공백·문장부호 제거"""
    return re.sub(r"[\s\.,!?~'\"“”‘’()\-·…]", "", (text or "").lower())


def _strip_endings(s: str) -> str:
    for _ in range(2):                       # "임영웅이요" → "임영웅", "경주인가요" → "경주"
        for e in sorted(_ENDINGS, key=len, reverse=True):
            if s.endswith(e) and len(s) > len(e):
                s = s[: -len(e)]
                break
    return s


_NEGATION_AFTER = ("아니", "아냐", "말고")
_DONT_KNOW = ("몰라", "모르", "모름")
_EITHER_OR = ("아니면", "아님", "혹은", "또는", "거나")


LONG_ANSWER = 5     # 이 길이(공백 뺀 글자) 이상인 정답은 정답 쪽 말끝도 떼고 비교 (속담처럼 문장인 답)


def judge_quiz(user_answer: str, answer: str, accepted: list[str], others: list[str] = (),
               context: str = "") -> bool:
    """퀴즈 정답 판정 (GAME-09): 문제은행의 정답·인정 표현과 비교.
    ① 다듬은 답이 정답과 같으면 정답. 문장인 답은 말끝이 달라도 정답 ("오는 말이 고와요" ↔ "오는 말이 고와")
    ② 답 안에 정답이 들어 있으면 정답 ("아마 이미자일걸") — 단, 아래 경우는 오답:
       - 정답 바로 뒤에 부정 ("이미자 아니고 조용필")
       - "몰라"가 들어 있음 ("송대관 이미자 조용필 다 몰라")
       - 같은 분야 다른 문제의 정답도 함께 말함 (여러 개 찍기) — others.
         단, 문제·힌트에 이미 나온 말은 찍기로 보지 않음 — context
         (힌트 "제주도에 있어요"를 듣고 "제주도 한라산"이라 하면 정답)"""
    said = normalize(user_answer)
    if not said:
        return False
    candidates = [normalize(a) for a in [answer, *accepted] if a]
    core = _strip_endings(said)
    # 짧은 답("동지", "하지")은 정답 쪽을 자르지 않는다: 자르면 "동"·"하"만 말해도 맞게 될 수 있음
    cores = [_strip_endings(c) if len(c) >= LONG_ANSWER else c for c in candidates]
    if any(core == c or said == c for c in candidates) or any(core == c for c in cores):
        return True
    hit = None
    for c in candidates:
        if len(c) >= 2 and c in said:
            hit = c
            break
    if not hit:
        return False
    # "몰라"는 정답 밖에서만 찾는다: "아모르 파티"의 '모르'를 "모르겠어"로 오해하지 않게
    if any(w in said.replace(hit, " ") for w in _DONT_KNOW):
        return False
    after = said[said.find(hit) + len(hit):]
    if after.lstrip("이가은는도").startswith(_NEGATION_AFTER):
        return False
    # 문제·힌트에 나온 말은 찍기가 아니다. 단 "A 아니면 B"처럼 둘 중 고르는 말이 있으면 찍기로 본다
    told = normalize(context) if not any(w in said for w in _EITHER_OR) else ""
    for o in (normalize(x) for x in others):
        if len(o) >= 2 and o in said and o not in hit and hit not in o and o not in told:
            return False
    return True


# 퀴즈 중 '답'이 아니라 '요청'인 말 (공백 없이 비교). 채점하지 않고 같은 문제를 유지한다.
_HINT_WORDS = ("힌트", "도와줘", "도와주세요", "귀띔", "실마리")
_REPEAT_WORDS = ("다시말해", "다시읽어", "다시한번", "다시한번만", "문제가뭐", "무슨문제", "못들었", "뭐라고", "안들려")


def quiz_request(text: str) -> str | None:
    """퀴즈 중 어르신 말이 답이 아니라 요청인지: HINT(힌트 달라) / REPEAT(문제 다시 읽어 달라) / None(답으로 채점).
    정답 판정이 먼저다: "힌트 없이도 알아요, 이미자"처럼 정답이 들어 있으면 이 함수까지 오지 않는다 (service.handle_turn)."""
    t = normalize(text)
    if any(w in t for w in _HINT_WORDS):
        return "HINT"
    if any(w in t for w in _REPEAT_WORDS):
        return "REPEAT"
    return None


MIN_EVIDENCE = 6         # 근거는 최소 이만큼 (글자, 공백 제외). 단, 어르신 말 전체가 더 짧으면 그 말 전체
MIN_OVERLAP = 0.25        # 저장할 문장(content)의 두 글자 조각 중 근거에 들어 있어야 하는 비율


def _bigrams(text: str) -> set[str]:
    out = set()
    for w in re.findall(r"[0-9A-Za-z가-힣]+", (text or "").lower()):
        out.update(w[i:i + 2] for i in range(len(w) - 1))
    return out


def evidence_ok(evidence: str, elder_texts: list[str], content: str | None = None) -> bool:
    """기억·일상 '후보'가 이번 대화에서 어르신이 실제로 한 말에 근거하는지 (허위 기억 방지)
    ① 근거(evidence)가 어르신 말 안에 그대로 있다 (너무 짧은 조각은 안 됨: "어요", "점심" 같은 것)
    ② 저장할 문장(content)이 근거와 내용이 겹친다 — 근거만 진짜고 content는 지어낸 경우를 막음"""
    ev = normalize(evidence)
    said = [normalize(t) for t in elder_texts]
    if not ev or not any(ev in t for t in said):
        return False
    if len(ev) < MIN_EVIDENCE and ev not in said:
        return False
    if content is not None:
        cb = _bigrams(content)
        if cb:
            ev_text = normalize(evidence)
            overlap = sum(1 for b in cb if b in ev_text)
            if overlap == 0 or overlap / len(cb) < MIN_OVERLAP:
                return False
    return True
