"""터미널에서 어르신 역할로 AI와 직접 대화해 보는 프로그램 (DB·서버 없이).

서버(app/service.py)가 하는 일을 간단히 흉내 낸다:
  말 저장 → (퀴즈 중이면 서버 규칙으로 정답 판정) → AI에 맥락 전달 → AI 답변 →
  기억·일상 '후보'를 근거 검사(app/rules.py evidence_ok)해서 통과한 것만 저장 → 놀이 시작·종료 반영
기억은 chat_memory.json에 남아서, 대화를 끝내고 다시 실행해도 이어진다(대화 시작 인사·회상 놀이에 쓰임).

실행 (server 폴더, PowerShell):
  $env:PYTHONIOENCODING="utf-8"; .venv\\Scripts\\python.exe scripts\\chat_cli.py
옵션: --name 이영자(어르신 이름) / --model gpt-6-luna / --prompt-version v8 / --fake(API 없이 시험) / --reset(기억 지우기)

대화 중 명령: /기억 /오늘 /요약 /퀴즈 음악|음식|여행 /회상 /그만 /새대화 /끝
  - AI가 대화 중에 놀이를 제안하기도 한다. "좋아"라고 하면 시작된다.
  - 퀴즈는 schema.sql의 문제은행(30문제)에서 3문제를 내고, 정답 판정은 서버 규칙(judge_quiz)이 한다.
비용: GPT-6 Luna 기준 한 번 말할 때 약 0.4원(0.0003달러).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import ai  # noqa: E402,F401  (.env를 읽는다)
from ai import fake, llm  # noqa: E402
from ai.contract import DailyCheck, RespondOut, SummaryOut  # noqa: E402
from app.rules import evidence_ok, judge_quiz  # noqa: E402

KST = ZoneInfo("Asia/Seoul")
STORE = ROOT / "chat_memory.json"
CATS = [{"code": "MEAL", "label": "식사"}, {"code": "MOOD", "label": "기분"},
        {"code": "ACTIVITY", "label": "활동"}, {"code": "HEALTH", "label": "건강 관련 언급"}]
QUIZ = [{"code": "MUSIC", "label": "음악·트로트"}, {"code": "FOOD", "label": "음식·요리"}, {"code": "TRAVEL", "label": "여행·지역"},
        {"code": "PROVERB", "label": "속담"}, {"code": "SEASON", "label": "명절·절기"}]
QUIZ_WORDS = {"음악": "MUSIC", "트로트": "MUSIC", "음식": "FOOD", "요리": "FOOD", "여행": "TRAVEL", "지역": "TRAVEL",
              "속담": "PROVERB", "명절": "SEASON", "절기": "SEASON"}
QUESTIONS_PER_PLAY = 3          # 서버와 같이 한 판에 3문제
FALLBACK = "죄송해요, 제가 잘 못 들었어요. 한 번만 다시 말씀해 주시겠어요?"
GRAY, GREEN, RED, BOLD, END = "\033[90m", "\033[32m", "\033[31m", "\033[1m", "\033[0m"


def load_bank() -> list[dict]:
    """schema.sql의 문제은행 (서버가 DB에 넣는 것과 같은 30문제)"""
    sql = (ROOT / "schema.sql").read_text(encoding="utf-8")
    block = sql[sql.index("INSERT INTO quiz_questions"):]
    rows = re.findall(r"\('(\w+)', '((?:[^']|'')*)', '([^']*)', '\{([^}]*)\}', '((?:[^']|'')*)'\)", block)
    return [{"id": i + 1, "category": c, "question": q.replace("''", "'"), "answer": a,
             "accepted": [x for x in acc.split(",") if x], "hint": h.replace("''", "'")}
            for i, (c, q, a, acc, h) in enumerate(rows)]


BANK = load_bank()


def load_store(reset: bool) -> dict:
    if STORE.exists() and not reset:
        return json.loads(STORE.read_text(encoding="utf-8"))
    return {"memories": [], "daily": {}, "asked_days": [], "plays": {}}


def save_store(store: dict):
    STORE.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")


# ─────────────────────────── 놀이 (서버 service.py의 놀이 부분을 단순화) ───────────────────────────
def start_play(store, kind, category=None, memory_id=None):
    today = datetime.now(KST).date().isoformat()
    if kind == "QUIZ":
        if category not in {q["code"] for q in QUIZ}:
            raise ValueError(f"지원하지 않는 퀴즈 분야: {category}")
        qs = [q for q in BANK if q["category"] == category]
        play = {"kind": "QUIZ", "quiz_category": category, "queue": random.sample(qs, QUESTIONS_PER_PLAY),
                "answered": 0, "correct": 0, "elder_turns": 0}
    else:
        mems = {m["id"]: m for m in store["memories"]}
        if memory_id not in mems:   # 지정이 없거나 없는 기억이면 최근 경험·사람 기억
            cands = [m for m in store["memories"] if m["kind"] in ("EXPERIENCE", "PERSON")] or store["memories"]
            if not cands:
                raise ValueError("회상 놀이에 쓸 기억이 아직 없어요 (먼저 지난 이야기를 들려주세요)")
            memory_id = cands[-1]["id"]
        play = {"kind": "RECALL", "memory": {k: mems[memory_id][k] for k in ("id", "kind", "content")},
                "elder_turns": 0}
    store.setdefault("plays", {}).setdefault(today, {"RECALL": 0, "QUIZ": 0})[kind] += 1
    return play


_HINT = ("힌트", "도와줘", "도와 줘", "귀띔", "실마리")
_REPEAT = ("다시 말해", "다시 읽어", "다시 한번", "다시 한 번", "문제가 뭐", "무슨 문제", "못 들었", "뭐라고")
_STOP = ("그만", "안 할래", "안할래", "그만할래", "재미없", "됐어")


def quiz_intent(text: str) -> str | None:
    """퀴즈 중 어르신 말이 답이 아니라 요청인지 (서버 반영 제안: 지금 서버는 모든 말을 답으로 판정함)"""
    t = text.replace(" ", "")
    if any(w.replace(" ", "") in t for w in _HINT):
        return "HINT"
    if any(w.replace(" ", "") in t for w in _REPEAT):
        return "REPEAT"
    if any(w.replace(" ", "") in t for w in _STOP):
        return "STOP"
    return None


def play_context(play, last_result=None, request=None):
    if play is None:
        return None
    ctx = {"session_id": 1, "kind": play["kind"], "elder_turns": play["elder_turns"],
           "quiz_category": play.get("quiz_category")}
    if play["kind"] == "RECALL":
        ctx["memory"] = play["memory"]
    else:
        cur = play["queue"][0] if play["queue"] else None
        ctx["quiz"] = {"last_result": last_result,
                       "current_question": cur and {k: cur[k] for k in ("id", "question", "hint")},
                       "answered": play["answered"], "total": QUESTIONS_PER_PLAY,
                       "finished": not play["queue"], "correct": play["correct"],
                       # HINT = 힌트를 달라고 함(답 아님), REPEAT = 문제를 다시 읽어 달라고 함(답 아님)
                       "request": request}
    return ctx


def context(store, event, name, play=None, last_result=None, request=None):
    now = datetime.now(KST)
    today = now.date().isoformat()
    known = {}
    for d in store["daily"].get(today, []):
        known.setdefault(d["category"], []).append(d["content"])
    return {
        "event": event, "today": today, "now": now.strftime("%H:%M"), "weekday": now.isoweekday(),
        "elder": {"id": 1, "name": name},
        # 서버와 같이 '최근 30개' (중요도는 아직 서버가 쓰지 않음)
        "memories": [{k: m[k] for k in ("id", "kind", "content", "topic")} for m in store["memories"][-30:]][::-1],
        "daily": {"allowed_to_ask": today not in store["asked_days"], "categories": CATS, "known_today": known,
                  "missing": [c["code"] for c in CATS if c["code"] not in known]},
        "quiz_categories": QUIZ, "play_today": store.get("plays", {}).get(today, {"RECALL": 0, "QUIZ": 0}),
        "play": play_context(play, last_result, request),
    }


def call(history, ctx, use_fake) -> RespondOut | None:
    try:
        return RespondOut.model_validate((fake.respond if use_fake else llm.respond)(history, ctx))
    except Exception as e:  # 서버처럼 대화를 끊지 않는다
        print(f"{GRAY}  (AI 오류: {type(e).__name__}){END}")
        return None


def quiz_fallback(qctx) -> str:
    """AI가 실패했을 때 서버가 직접 퀴즈를 진행하는 문장 (service.quiz_say와 같음)"""
    r = qctx["last_result"]
    head = "맞았어요!" if r["is_correct"] else f"아쉬워요, 정답은 {r['answer']}예요."
    if qctx["finished"]:
        return f"{head} 퀴즈는 여기까지예요. {qctx['total']}문제 중에 {qctx['correct']}개 맞히셨어요."
    return f"{head} 다음 문제예요. {qctx['current_question']['question']}"


def apply(store, out: RespondOut, elder_texts, ctx):
    """서버 apply_candidates와 같은 규칙: 근거 검사를 통과한 후보만 저장"""
    today = ctx["today"]
    for m in out.memory_candidates:
        ok = evidence_ok(m.evidence, elder_texts, m.content)
        if ok and m.content not in {x["content"] for x in store["memories"]}:
            store["memories"].append({"id": len(store["memories"]) + 1, "kind": m.kind, "content": m.content,
                                      "topic": m.topic, "importance": m.importance, "evidence": m.evidence})
        mark = f"{GREEN}저장{END}" if ok else f"{RED}버림(근거 검사 탈락){END}"
        print(f"{GRAY}  [기억 후보·{m.kind}·중요도{m.importance}] {m.content} ← \"{m.evidence}\" → {END}{mark}")
    for d in out.daily_info:
        ok = d.category in {c["code"] for c in CATS} and evidence_ok(d.evidence, elder_texts, d.content)
        if ok:
            store["daily"].setdefault(today, [])
            if d.content not in {x["content"] for x in store["daily"][today]}:
                store["daily"][today].append({"category": d.category, "content": d.content})
        mark = f"{GREEN}저장{END}" if ok else f"{RED}버림(근거 검사 탈락){END}"
        print(f"{GRAY}  [일상 기록·{d.category}] {d.content} ← \"{d.evidence}\" → {END}{mark}")
    if out.daily_check.asked and today not in store["asked_days"]:
        store["asked_days"].append(today)
    save_store(store)


def summarize(store, use_fake):
    today = datetime.now(KST).date().isoformat()
    recs = {}
    for d in store["daily"].get(today, []):
        recs.setdefault(d["category"], []).append(d["content"])
    if not recs:
        print(f"{GRAY}  오늘 저장된 일상 기록이 없어요.{END}")
    for cat, texts in recs.items():  # 서버처럼 항목마다 따로 요약 (동의 안 한 항목이 섞이지 않게)
        try:
            out = SummaryOut.model_validate((fake.summarize_day if use_fake else llm.summarize_day)(today, {cat: texts}, {}))
            s = out.summaries.get(cat) or " / ".join(texts)
        except Exception:
            s = " / ".join(texts)
        print(f"  {BOLD}[{cat}]{END} {s}")
    plays = store.get("plays", {}).get(today)
    if plays:
        print(f"  {BOLD}[놀이]{END} 회상 놀이 {plays['RECALL']}번, 퀴즈 {plays['QUIZ']}번")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="이영자")
    ap.add_argument("--model", default="gpt-6-luna")
    ap.add_argument("--provider", default="openai")
    ap.add_argument("--prompt-version", default=llm.LATEST_PROMPT_VERSION)
    ap.add_argument("--fake", action="store_true", help="API 없이 규칙 기반 가짜 AI로 시험")
    ap.add_argument("--reset", action="store_true", help="저장된 기억·기록을 지우고 시작")
    ap.add_argument("--store", help="기억 파일 경로 (기본 chat_memory.json, 시험용으로 다른 파일을 쓸 때)")
    args = ap.parse_args()
    global STORE
    if args.store:
        STORE = Path(args.store)
    os.environ.update(AI_PROVIDER=args.provider, AI_MODEL=args.model, AI_PROMPT_VERSION=args.prompt_version,
                      AI_METRICS_LOG="0")
    if os.name == "nt":
        os.system("")  # Windows 터미널 색상 켜기

    store = load_store(args.reset)
    print(f"{BOLD}도란도란 대화 시험{END} ({'가짜 AI' if args.fake else args.model}, 프롬프트 {args.prompt_version})")
    print(f"{GRAY}어르신 역할로 말해 보세요. 명령: /기억 /오늘 /요약 /퀴즈 음악|음식|여행 /회상 /그만 /새대화 /끝"
          f"  (저장된 기억 {len(store['memories'])}개){END}\n")

    def ai_says(history, ctx, fallback=FALLBACK):
        out = call(history, ctx, args.fake) or RespondOut(say=fallback)
        if out.daily_check.asked and not ctx["daily"]["allowed_to_ask"]:   # 서버의 하루 1번 규칙
            out.daily_check = DailyCheck()
        history.append({"seq": len(history) + 1, "speaker": "AI", "text": out.say})
        print(f"{BOLD}AI{END}  {out.say}")
        return out

    while True:
        history, play = [], None
        ai_says(history, context(store, "START", args.name))
        print()
        while True:
            try:
                text = input(f"{BOLD}나{END}  ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return
            if not text:
                continue
            if text == "/끝":
                return
            if text == "/새대화":
                print(f"{GRAY}── 대화를 끝내고 새로 시작합니다 (기억은 유지) ──{END}\n")
                break
            if text == "/기억":
                for m in store["memories"]:
                    print(f"  {m['id']}. [{m['kind']}·중요도{m.get('importance', 2)}] {m['content']}  {GRAY}← \"{m['evidence']}\"{END}")
                print("" if store["memories"] else f"{GRAY}  저장된 기억이 없어요.{END}")
                continue
            if text == "/오늘":
                today = datetime.now(KST).date().isoformat()
                for d in store["daily"].get(today, []):
                    print(f"  [{d['category']}] {d['content']}")
                print(f"{GRAY}  일상 질문 {'이미 했음' if today in store['asked_days'] else '아직 안 함'}{END}")
                continue
            if text == "/요약":
                summarize(store, args.fake)
                continue
            if text.startswith("/퀴즈") or text == "/회상":   # 놀이 선택 화면에서 고른 것처럼 바로 시작
                if play:
                    print(f"{GRAY}  이미 놀이 중이에요. /그만 으로 끝낸 뒤 시작하세요.{END}")
                    continue
                try:
                    if text == "/회상":
                        play = start_play(store, "RECALL")
                    else:
                        word = text.replace("/퀴즈", "").strip() or "음악"
                        play = start_play(store, "QUIZ", QUIZ_WORDS.get(word, word.upper()))
                except ValueError as e:
                    print(f"{GRAY}  {e}{END}")
                    continue
                print(f"{GRAY}── {'퀴즈' if play['kind'] == 'QUIZ' else '회상 놀이'} 시작 ──{END}")
                ai_says(history, context(store, "PLAY_STARTED", args.name, play))
                print()
                continue
            if text == "/그만":
                if play:
                    print(f"{GRAY}── 놀이를 그만둡니다 (오답으로 치지 않음) ──{END}\n")
                    play = None
                continue

            history.append({"seq": len(history) + 1, "speaker": "ELDER", "text": text})
            last_result, fallback, request = None, FALLBACK, None
            if play:
                play["elder_turns"] += 1
            intent = quiz_intent(text) if play and play["kind"] == "QUIZ" and play["queue"] else None
            if intent == "STOP":
                print(f"{GRAY}  [서버] 그만하자는 말 → 퀴즈 중단 (오답으로 치지 않음){END}")
                play = None
            elif intent in ("HINT", "REPEAT"):                          # 답이 아니라 요청 → 판정하지 않고 같은 문제 유지
                request = intent
                q = play["queue"][0]
                print(f"{GRAY}  [서버] {'힌트 요청' if intent == 'HINT' else '문제 다시 읽기 요청'} → 판정하지 않음{END}")
                fallback = f"힌트는 {q['hint']}" if intent == "HINT" else f"다시 읽어 드릴게요. {q['question']}"
            elif play and play["kind"] == "QUIZ" and play["queue"]:      # 퀴즈 중이면 서버 규칙으로 먼저 정답 판정
                q = play["queue"][0]
                others = [x for p in BANK if p["category"] == q["category"] and p is not q for x in [p["answer"], *p["accepted"]]]
                ok = judge_quiz(text, q["answer"], q["accepted"], others)
                play["answered"] += 1
                play["correct"] += int(ok)
                play["queue"].pop(0)
                last_result = {"question": q["question"], "user_answer": text, "is_correct": ok, "answer": q["answer"]}
                print(f"{GRAY}  [서버 정답 판정] 정답 '{q['answer']}' → {GREEN + '맞음' if ok else RED + '틀림'}{END}")
                fallback = quiz_fallback(play_context(play, last_result)["quiz"])
            ctx = context(store, "TURN", args.name, play, last_result, request)
            out = ai_says(history, ctx, fallback)
            apply(store, out, [t["text"] for t in history if t["speaker"] == "ELDER"], ctx)

            if play:   # 놀이 상태 반영
                if play["kind"] == "QUIZ" and not play["queue"]:
                    print(f"{GRAY}── 퀴즈 끝: {QUESTIONS_PER_PLAY}문제 중 {play['correct']}개 정답 ──{END}")
                    play = None
                elif out.play.action in ("END", "STOP"):
                    print(f"{GRAY}── 놀이 {'끝' if out.play.action == 'END' else '중단'} ──{END}")
                    play = None
            elif out.play.action == "START":                            # AI 제안을 어르신이 받아들임 → 놀이 시작
                try:
                    play = start_play(store, out.play.kind or "QUIZ", out.play.quiz_category, out.play.memory_id)
                    print(f"{GRAY}── {'퀴즈' if play['kind'] == 'QUIZ' else '회상 놀이'} 시작 ──{END}")
                    ai_says(history, context(store, "PLAY_STARTED", args.name, play))
                except ValueError as e:
                    print(f"{GRAY}  놀이 시작 실패: {e}{END}")
            if out.end_conversation:
                print(f"{GRAY}── AI가 대화를 마무리했어요. /새대화 로 다시 시작하거나 /끝 ──{END}")
            print()


if __name__ == "__main__":
    main()
