"""터미널에서 어르신 역할로 AI와 직접 대화해 보는 프로그램 (DB·서버 없이).

서버(app/service.py)가 하는 일을 간단히 흉내 낸다:
  말 저장 → AI에 맥락 전달(최근 기억, 오늘 기록, 일상 질문 허용 여부) → AI 답변 →
  기억·일상 '후보'를 근거 검사(app/rules.py evidence_ok)해서 통과한 것만 저장
기억은 chat_memory.json에 남아서, 대화를 끝내고 다시 실행해도 이어진다(대화 시작 인사에 쓰임).

실행 (server 폴더, PowerShell):
  $env:PYTHONIOENCODING="utf-8"; .venv\\Scripts\\python.exe scripts\\chat_cli.py
옵션: --name 영자(어르신 이름) / --model gpt-6-luna / --prompt-version v2 / --fake(API 없이 시험) / --reset(기억 지우기)

대화 중 명령: /기억(저장된 기억 보기) /오늘(오늘 일상 기록) /요약(보호자용 하루 요약) /새대화 /끝
비용: GPT-6 Luna 기준 한 번 말할 때 약 0.4원(0.0003달러).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import ai  # noqa: E402,F401  (.env를 읽는다)
from ai import fake, llm  # noqa: E402
from ai.contract import DailyCheck, RespondOut, SummaryOut  # noqa: E402
from app.rules import evidence_ok  # noqa: E402

KST = ZoneInfo("Asia/Seoul")
STORE = ROOT / "chat_memory.json"
CATS = [{"code": "MEAL", "label": "식사"}, {"code": "MOOD", "label": "기분"},
        {"code": "ACTIVITY", "label": "활동"}, {"code": "HEALTH", "label": "건강 관련 언급"}]
QUIZ = [{"code": "MUSIC", "label": "음악·트로트"}, {"code": "FOOD", "label": "음식·요리"}, {"code": "TRAVEL", "label": "여행·지역"}]
FALLBACK = "죄송해요, 제가 잘 못 들었어요. 한 번만 다시 말씀해 주시겠어요?"
GRAY, GREEN, RED, BOLD, END = "\033[90m", "\033[32m", "\033[31m", "\033[1m", "\033[0m"


def load_store(reset: bool) -> dict:
    if STORE.exists() and not reset:
        return json.loads(STORE.read_text(encoding="utf-8"))
    return {"memories": [], "daily": {}, "asked_days": []}


def save_store(store: dict):
    STORE.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")


def context(store, event, name):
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
        "quiz_categories": QUIZ, "play_today": {"RECALL": 0, "QUIZ": 0}, "play": None,
    }


def call(history, ctx, use_fake) -> RespondOut:
    try:
        return RespondOut.model_validate((fake.respond if use_fake else llm.respond)(history, ctx))
    except Exception as e:  # 서버처럼 대화를 끊지 않고 대체 문장
        print(f"{GRAY}  (AI 오류 → 대체 문장: {type(e).__name__}){END}")
        return RespondOut(say=FALLBACK)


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
        return
    for cat, texts in recs.items():  # 서버처럼 항목마다 따로 요약 (동의 안 한 항목이 섞이지 않게)
        try:
            out = SummaryOut.model_validate((fake.summarize_day if use_fake else llm.summarize_day)(today, {cat: texts}, {}))
            s = out.summaries.get(cat) or " / ".join(texts)
        except Exception:
            s = " / ".join(texts)
        print(f"  {BOLD}[{cat}]{END} {s}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="이영자")
    ap.add_argument("--model", default="gpt-6-luna")
    ap.add_argument("--provider", default="openai")
    ap.add_argument("--prompt-version", default="v2")
    ap.add_argument("--fake", action="store_true", help="API 없이 규칙 기반 가짜 AI로 시험")
    ap.add_argument("--reset", action="store_true", help="저장된 기억·기록을 지우고 시작")
    args = ap.parse_args()
    os.environ.update(AI_PROVIDER=args.provider, AI_MODEL=args.model, AI_PROMPT_VERSION=args.prompt_version)
    if os.name == "nt":
        os.system("")  # Windows 터미널 색상 켜기

    store = load_store(args.reset)
    print(f"{BOLD}도란도란 대화 시험{END} ({'가짜 AI' if args.fake else args.model}, 프롬프트 {args.prompt_version})")
    print(f"{GRAY}어르신 역할로 말해 보세요. 명령: /기억 /오늘 /요약 /새대화 /끝  (저장된 기억 {len(store['memories'])}개){END}\n")

    while True:
        history = []
        out = call(history, context(store, "START", args.name), args.fake)
        history.append({"seq": 1, "speaker": "AI", "text": out.say})
        print(f"{BOLD}AI{END}  {out.say}\n")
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
                for m in store["memories"] or []:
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
            history.append({"seq": len(history) + 1, "speaker": "ELDER", "text": text})
            ctx = context(store, "TURN", args.name)
            out = call(history, ctx, args.fake)
            if out.daily_check.asked and not ctx["daily"]["allowed_to_ask"]:   # 서버의 하루 1번 규칙
                out.daily_check = DailyCheck()
            history.append({"seq": len(history) + 1, "speaker": "AI", "text": out.say})
            print(f"{BOLD}AI{END}  {out.say}")
            apply(store, out, [t["text"] for t in history if t["speaker"] == "ELDER"], ctx)
            if out.end_conversation:
                print(f"{GRAY}── AI가 대화를 마무리했어요. /새대화 로 다시 시작하거나 /끝 ──{END}")
            print()


if __name__ == "__main__":
    main()
