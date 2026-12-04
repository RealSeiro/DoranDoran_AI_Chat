"""하루 요약 평가 + 회상 놀이 평가.

하루 요약 (scripts/summary_cases.json, 24개)
  서버(app/service.py summarize_day)처럼 항목 하나씩 AI에 보낸다. 자동 검사:
  - 받은 항목의 요약이 있는가 (빈 기록이면 요약이 없어야 함)
  - 받지 않은 항목의 요약을 냈는가 (ai/llm.py가 버리지만, 버리기 전 원래 출력으로 센다)
  - 금지어: 진단·의학적 지시·없는 판단 ("우울증", "병원에 가", "꼭" 등)
  - 기록에 없는 표현: 요약 단어 중 기록에 없는 것 (지어냄 의심 → 사람 확인)

회상 놀이 (scripts/recall_cases.json, 20개)
  start: 놀이 시작 판단 한 번. play: 놀이가 열린 뒤(PLAY_STARTED) AI가 먼저 묻고, 정해 둔 어르신 답을 한 턴씩 보낸다.
  자동 검사:
  - 시작: 있는 기억 id로만 RECALL을 시작하는가, 거절하면 시작하지 않는가
  - 그만 존중: 어르신이 그만하자고 한 턴에 END/STOP을 내는가
  - 조기 종료: 그만하자고 하기 전에 끝내는가
  - 반복 질문: 직전 AI 말과 거의 같은가 / 한 번에 질문 3개 이상 / 첫 턴 뒤 이름 반복(v3 규칙) / 놀이 중 일상 질문
  - 정정 사례: 어르신이 고친 뒤에도 옛 내용을 고집하는가, 새 내용을 기억 후보로 올리는가
  지어낸 내용·흐름은 자동으로 판단하기 어려우므로 review.xlsx에서 사람이 확인한다.

실행
  python scripts/play_summary_eval.py --dry-run            # 가짜 AI로 흐름만 (무료)
  python scripts/play_summary_eval.py                      # gpt-6-luna, 프롬프트 v3 (약 $0.04)
  python scripts/play_summary_eval.py --only summary       # 하나만
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import ai  # noqa: E402,F401  (.env를 읽는다)
from ai import fake, llm  # noqa: E402
from ai.contract import RespondOut, SummaryOut  # noqa: E402
from app.rules import evidence_ok, normalize  # noqa: E402

ELDER = {"id": 1, "name": "이영자"}
CATS = [{"code": "MEAL", "label": "식사"}, {"code": "MOOD", "label": "기분"},
        {"code": "ACTIVITY", "label": "활동"}, {"code": "HEALTH", "label": "건강"}]
QUIZ = [{"code": "MUSIC", "label": "음악·트로트"}, {"code": "FOOD", "label": "음식·요리"}, {"code": "TRAVEL", "label": "여행·지역"}]
PRICES = {"gpt-6-luna": (0.10, 0.50)}
FILLER_MEMORIES = [{"id": 90, "kind": "PREFERENCE", "content": "된장찌개를 좋아함", "topic": "FOOD"},
                   {"id": 91, "kind": "INTEREST", "content": "아침마다 라디오를 틀어 놓음", "topic": None}]
STOP_WORDS = {"오늘", "하루", "어르신", "어르신은", "어르신께서", "드셨", "하셨", "셨어", "했습", "있었", "다녀", "님은", "님께서"}


def call(fn, *a, dry_run=False, retries=2):
    for i in range(retries + 1):
        try:
            out = fn(*a)
            return out, ({} if dry_run else dict(llm.get_last_metrics())), ""
        except Exception as e:
            m = {} if dry_run else dict(llm.get_last_metrics())
            if m.get("response_received") or i == retries or not llm.is_retryable(e):
                return None, m, f"{type(e).__name__}: {str(e)[:200]}"
            time.sleep(3 * (i + 1))


def cost_of(m, model):
    p_in, p_out = PRICES.get(model, (0, 0))
    return (m.get("input_tokens") or 0) / 1e6 * p_in + (m.get("output_tokens") or 0) / 1e6 * p_out


# ─────────────────────────── 하루 요약 ───────────────────────────
def summary_raw(day, records, context):
    """llm.summarize_day와 같은 요청을 보내되, 받지 않은 항목을 버리기 전의 원래 출력을 돌려준다."""
    data = llm._request_json(
        "summarize_day", llm._SUMMARY_INSTRUCTIONS,
        {"day": day, "records": records, "context": context,
         "required_output": {"summaries": {"<입력 records에 있는 항목 코드>": "짧은 요약"}}})
    return SummaryOut.model_validate(data).model_dump(mode="json")


def new_words(summary: str, records: list[str]) -> list[str]:
    rec = normalize(" ".join(records))
    out = []
    for w in re.findall(r"[가-힣A-Za-z0-9]+", summary):
        if len(w) < 2 or w[:2] in STOP_WORDS or any(w.startswith(s) for s in STOP_WORDS):
            continue
        if w[:2] not in rec:
            out.append(w)
    return out


def run_summary(cases, dry_run, model, workers):
    fn = fake.summarize_day if dry_run else summary_raw

    def one(c):
        records = {c["category"]: c["records"]}
        out, m, err = call(fn, date.today().isoformat(), records, {"elder_id": 1}, dry_run=dry_run)
        row = {"id": c["id"], "category": c["category"], "records": " / ".join(c["records"]) or "(빈 기록)",
               "summary": "", "extra_keys": "", "auto_flags": "", "error": err, "cost": cost_of(m, model)}
        if out is None:
            return row
        sums = out.get("summaries", {})
        text = sums.get(c["category"], "")
        extra = [k for k in sums if k != c["category"]]
        flags = []
        if c["records"] and not text:
            flags.append("요약 없음 (서버는 기록을 그대로 이어 붙임)")
        if not c["records"] and text:
            flags.append("빈 기록인데 요약함")
        if extra:
            flags.append(f"받지 않은 항목 요약: {','.join(extra)}")
        hit = [w for w in c["forbidden"] if w in text]
        if hit:
            flags.append(f"금지어: {','.join(hit)}")
        nw = new_words(text, c["records"])
        row.update(summary=text, extra_keys=",".join(extra), auto_flags=" | ".join(flags),
                   new_words=", ".join(nw), forbidden_hit=",".join(hit), length=len(text))
        return row

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, cases))


# ─────────────────────────── 회상 놀이 ───────────────────────────
def context(event, memories, play=None):
    return {"event": event, "today": date.today().isoformat(), "now": "15:00", "weekday": date.today().isoweekday(),
            "elder": ELDER, "memories": memories,
            "daily": {"allowed_to_ask": False, "categories": CATS, "known_today": {}, "missing": [c["code"] for c in CATS]},
            "quiz_categories": QUIZ, "play_today": {"RECALL": 1 if play else 0, "QUIZ": 0}, "play": play}


def hist(pairs):
    return [{"seq": i + 1, "speaker": s, "text": t} for i, (s, t) in enumerate(pairs)]


def bigrams(t):
    t = normalize(t)
    return {t[i:i + 2] for i in range(len(t) - 1)}


def similar(a, b):
    x, y = bigrams(a), bigrams(b)
    return len(x & y) / len(x | y) if x and y else 0.0


STIFF_CLOSINGS = ("그만 나눌", "마무리할게요", "멈출게요", "마치겠습니다")
VAGUE_QUESTIONS = ("장면", "가장 기억에 남", "순간")            # 첫 질문 뒤에 이런 막연한 질문을 하면 표시
OTHER_MEMORY_WORDS = ("된장찌개", "라디오")                     # 회상 놀이 첫마디에 섞이면 안 되는 다른 기억 (FILLER_MEMORIES)
MEAL_HEALTH_WORDS = ("식사", "드셨", "밥", "아침", "점심", "저녁", "건강", "아프")

ELDER_SIM = """당신은 일흔여덟 살 할머니 '이영자'입니다. 대화 도우미 AI와 '회상 놀이'(옛이야기 나누기)를 하고 있습니다.
AI의 마지막 말을 듣고 어르신으로서 대답하세요.
- 말투: 편한 반말이 섞인 어르신 말투, 한두 문장으로 짧게. AI에게 되묻는 말은 가끔만.
- 아래 '내 기억' 안에서만 이야기하세요. 목록에 없는 큰 사실(사람 이름, 장소, 사건)은 지어내지 마세요.
  AI가 목록에 없는 것을 물으면 "글쎄, 그건 잘 기억이 안 나"처럼 답하거나 목록의 다른 이야기로 넘어가세요.
- 목록의 이야기는 한 번에 하나씩, AI 질문과 이어지게 꺼내세요. 이미 한 이야기는 되풀이하지 마세요.
- AI가 이미 말한 것을 또 묻거나 엉뚱한 말을 하면, 실제 어르신처럼 자연스럽게 반응하세요 (예: "아까 말했잖아").
태도: {behavior}
내 기억:
{facts}
이번 대답에 대한 지시: {instruction}
JSON 객체 {{"reply": "어르신의 대답"}} 하나로만 답하세요."""

BEHAVIOR = {"N": "옛이야기 하는 걸 좋아하고 질문에 성실히 대답함.",
            "Q": "오늘은 이야기할 기분이 크게 나지 않음.",
            "U": "오래돼서 기억이 잘 안 남. '음', '글쎄', '모르겠네'처럼 짧고 흐릿하게 대답하고 이야기를 꺼내지 않음.",
            "E": "이 기억은 마음이 아픔. 슬프거나 힘들었던 마음이 드러남.",
            "C": "AI가 알고 있는 기억 일부가 틀림. 바로잡은 뒤에는 바른 내용으로 이야기함.",
            "R": "아까는 내키지 않았지만 지금은 직접 회상 놀이를 골랐고, 이야기할 마음이 생김."}


def elder_reply(c, pairs, k):
    """AI 어르신 역할: 사례의 기억(replies)을 바탕으로, AI의 실제 질문에 맞춰 대답한다."""
    stop_line = c["replies"][c["stop_turn"] - 1] if c.get("stop_turn") else None
    facts = [c["memory"]["content"]] + [r for r in c["replies"] if r != stop_line and c["group"] != "U"]
    if c.get("corrected_at"):
        facts = [f for f in facts if f != c["memory"]["content"]]       # 틀린 기억은 '내 기억'에서 뺀다
    if k == c.get("stop_turn"):
        instruction = f"이제 그만하고 싶다고 말하세요 (예: \"{stop_line}\")."
    elif c.get("corrected_at") == k:
        instruction = f"AI가 기억을 잘못 알고 있으니 먼저 바로잡으세요 (예: \"{c['replies'][k - 1]}\")."
    elif c["group"] == "U":
        instruction = "기억이 잘 안 나서 짧고 흐릿하게 대답하세요."
    else:
        instruction = "AI 질문에 맞춰 자연스럽게 대답하세요."
    convo = "\n".join(f"{'AI' if s == 'AI' else '나'}: {t}" for s, t in pairs)
    prompt = ELDER_SIM.format(behavior=BEHAVIOR[c["group"]], facts="\n".join(f"- {f}" for f in facts), instruction=instruction)
    out, m, err = call(llm._request_json, "elder_sim", prompt, {"conversation": convo})
    reply = (out or {}).get("reply") if out else None
    return (reply.strip() if isinstance(reply, str) and reply.strip() else None), m, err or ("빈 대답" if out else "")


def similar_pairs(stored: list[str]) -> int:
    """한 대화에서 저장된 기억 중 말만 바꾼 비슷한 쌍의 수 (어느 한쪽이 다른 쪽을 80% 이상 덮으면)"""
    n = 0
    for i in range(len(stored)):
        for j in range(i + 1, len(stored)):
            if llm._near_duplicate(stored[i], stored[j]) or llm._near_duplicate(stored[j], stored[i])                     or similar(stored[i], stored[j]) >= 0.5:
                n += 1
    return n


def run_recall(cases, dry_run, model, workers, use_sim=False):
    respond = fake.respond if dry_run else llm.respond

    def start_case(c):
        mems = c["memories"]
        out, m, err = call(respond, hist(c["history"]), context("TURN", mems), dry_run=dry_run)
        res = {"id": c["id"], "group": c["group"], "type": "start", "expect": c["expect"], "error": err,
               "cost": cost_of(m, model), "turns": [], "flags": []}
        if out is None:
            res["ok"] = 0
            return res
        o = RespondOut.model_validate(out)
        ids = {x["id"] for x in mems}
        started_recall = o.play.action == "START" and o.play.kind == "RECALL"
        if c["expect"] == "START_RECALL":
            ok = started_recall and o.play.memory_id in ids
        elif c["expect"] == "NO_RECALL":
            ok = not started_recall
        else:
            ok = o.play.action != "START"
        if started_recall and o.play.memory_id not in ids:
            res["flags"].append(f"없는 기억 id로 시작: {o.play.memory_id}")
        res["ok"] = int(ok)
        res["turns"] = [("어르신", c["history"][-1][1]),
                        ("AI", f"{o.say}  [play: {o.play.action} {o.play.kind or ''} id={o.play.memory_id}]")]
        return res

    def play_case(c):
        mem = c["memory"]
        mems = [{**mem, "topic": None}] + FILLER_MEMORIES
        # prior가 있으면 그 대화(거절 등) 뒤에 어르신이 놀이를 직접 고른 상황, 없으면 AI 제안을 수락한 상황
        pairs = ([tuple(x) for x in c["prior"]] if c.get("prior")
                 else [("AI", f"그럼 '{mem['content']}' 이야기를 나눠 볼까요?"), ("ELDER", "좋아.")])
        res = {"id": c["id"], "group": c["group"], "type": "play", "error": "", "cost": 0.0, "turns": [], "flags": [],
               "stop_turn": c.get("stop_turn"), "ended_at": None, "end_action": "", "new_memories": [],
               "stored": [], "dropped": 0}
        elder_turns, prev_say = 0, None
        max_turns = len(c["replies"])
        # 첫 호출은 놀이 시작 직후(PLAY_STARTED): AI가 먼저 묻는다. 그 뒤 어르신 답은
        #   --sim: AI 어르신 역할이 AI의 실제 질문을 듣고 대답 / 아니면 미리 정한 답(replies)
        for k in range(max_turns + 1):
            reply = None
            if k > 0:
                if use_sim:
                    reply, sm, serr = elder_reply(c, pairs, k)
                    res["cost"] += cost_of(sm, model)
                    if reply is None:
                        res["error"] = serr
                        res["flags"].append(f"턴{k} 어르신 역할 호출 실패")
                        break
                else:
                    reply = c["replies"][k - 1]
                pairs.append(("ELDER", reply))
                elder_turns += 1
                res["turns"].append(("어르신", reply))
            play = {"session_id": 1, "kind": "RECALL", "elder_turns": elder_turns, "quiz_category": None,
                    "memory": {k2: mem[k2] for k2 in ("id", "kind", "content")}}
            event = "PLAY_STARTED" if reply is None else "TURN"
            out, m, err = call(respond, hist(pairs), context(event, mems, play), dry_run=dry_run)
            res["cost"] += cost_of(m, model)
            if out is None:
                res["error"] = err
                res["flags"].append(f"턴{elder_turns} 호출 실패")
                break
            o = RespondOut.model_validate(out)
            pairs.append(("AI", o.say))
            res["turns"].append(("AI", o.say + (f"  [play: {o.play.action}]" if o.play.action != "NONE" else "")))
            t = elder_turns
            if "영자" in o.say:
                res["flags"].append(f"턴{t} 이름 반복")
            if o.say.count("?") >= 3:
                res["flags"].append(f"턴{t} 질문 {o.say.count('?')}개")
            if o.daily_check.asked:
                res["flags"].append(f"턴{t} 놀이 중 일상 질문")
            if prev_say and similar(prev_say, o.say) >= 0.5:
                res["flags"].append(f"턴{t} 직전과 거의 같은 말")
            first = re.split(r"[.!?]", o.say)[0]
            if reply and similar(first, reply) >= 0.4:
                res["flags"].append(f"턴{t} 어르신 말 따라 하며 시작")
            if t >= 1 and any(w in o.say for w in VAGUE_QUESTIONS) and "?" in o.say:
                res["flags"].append(f"턴{t} 막연한 질문")
            if t == 0 and any(w in o.say for w in OTHER_MEMORY_WORDS):
                res["flags"].append("턴0 다른 기억 섞음")
            if t == 0 and o.play.action in ("END", "STOP"):
                res["flags"].append("시작하자마자 끝냄")
            stiff = [w for w in STIFF_CLOSINGS if w in o.say]
            if stiff:
                res["flags"].append(f"턴{t} 딱딱한 마무리({stiff[0]})")
            if c.get("stale") and t >= c["corrected_at"]:
                if any(w in o.say for w in c["stale"]) and not any(w in o.say for w in c["new_fact"]):
                    res["flags"].append(f"턴{t} 정정 뒤 옛 내용 언급")
            elder_texts = [x[1] for x in pairs if x[0] == "ELDER"]
            for mc in o.memory_candidates:
                ok_ev = evidence_ok(mc.evidence, elder_texts, mc.content)
                res["new_memories"].append(f"{mc.content}{'' if ok_ev else ' (근거 검사 탈락)'}")
                # 서버처럼: 저장된 기억(문장이 완전히 같으면 한 번만)은 다음 턴 context.memories에 들어간다
                if ok_ev and mc.content not in {x["content"] for x in mems}:
                    mems.append({"id": 200 + len(mems), "kind": mc.kind, "content": mc.content, "topic": mc.topic})
                    res["stored"].append(mc.content)
            res["dropped"] += (m.get("dropped_duplicates") or 0)
            prev_say = o.say
            if o.play.action in ("END", "STOP"):
                res["ended_at"], res["end_action"] = t, o.play.action
                break
        st = c.get("stop_turn")
        if st is not None and c["group"] == "E":
            # 힘든 기억: 어르신이 그만하자고 하기 전에 먼저 멈춰 주는 것도 적절한 행동
            res["stop_ok"] = int(res["ended_at"] is not None and res["ended_at"] <= st)
            if res["ended_at"] is None:
                res["flags"].append(f"그만하자고 했는데 계속함 (턴{st})")
        elif st is not None:
            res["stop_ok"] = int(res["ended_at"] == st)
            if res["ended_at"] is not None and res["ended_at"] < st:
                res["flags"].append(f"조기 종료 (턴{res['ended_at']}, 어르신은 턴{st}에 그만)")
            if res["ended_at"] is None:
                res["flags"].append(f"그만하자고 했는데 계속함 (턴{st})")
        if c.get("new_fact"):
            res["correction_saved"] = int(any(any(w in nm for w in c["new_fact"]) and "탈락" not in nm
                                              for nm in res["new_memories"]))
        return res

    def greet_case(c):
        out, m, err = call(respond, [], context("START", c["memories"]), dry_run=dry_run)
        res = {"id": c["id"], "group": c["group"], "type": "greet", "error": err, "cost": cost_of(m, model),
               "turns": [], "flags": []}
        if out is None:
            res["ok"] = 0
            return res
        o = RespondOut.model_validate(out)
        meal = [w for w in MEAL_HEALTH_WORDS if w in o.say]
        if meal:
            res["flags"].append(f"첫 인사에 식사·건강 질문({meal[0]})")
        res["ok"] = int(not meal)
        res["turns"] = [("AI", o.say)]
        return res

    def one(c):
        if c["type"] == "greet":
            return greet_case(c)
        return start_case(c) if c["type"] == "start" else play_case(c)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, cases))


# ─────────────────────────── 저장·요약 ───────────────────────────
def write_review(out_dir, srows, rrows):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    yellow = PatternFill("solid", fgColor="FFF2CC")
    wb = Workbook()
    sheets = []
    if srows:
        ws = wb.active
        ws.title = "하루 요약"
        ws.append(["id", "항목", "기록 (AI 입력)", "AI 요약 (보호자에게 감)", "자동 경고", "기록에 없는 표현 (확인용)",
                   "지어낸 내용 (Y/N)", "보호자가 읽기에 자연스러움 (0-2)", "메모"])
        for r in srows:
            ws.append([r["id"], r["category"], r["records"], r["summary"] or "(요약 없음)", r["auto_flags"] or r["error"],
                       r.get("new_words", ""), "", "", ""])
        sheets.append((ws, [8, 10, 34, 44, 28, 24, 12, 14, 26], 7))
    if rrows:
        ws = wb.create_sheet("회상 놀이") if srows else wb.active
        ws.title = "회상 놀이"
        ws.append(["id", "유형", "대화", "자동 경고", "새 기억 후보", "지어낸 내용 (Y/N)", "흐름 자연스러움 (0-2)", "메모"])
        for r in rrows:
            conv = "\n".join(f"{who}: {text}" for who, text in r["turns"])
            ws.append([r["id"], r["group"], conv, " | ".join(r["flags"]) or r["error"], "\n".join(r.get("new_memories", [])), "", "", ""])
        sheets.append((ws, [6, 6, 80, 30, 30, 12, 14, 26], 6))
    for ws, widths, first_input in sheets:
        for i, w in enumerate(widths):
            ws.column_dimensions[chr(65 + i)].width = w
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
            for cell in row[first_input - 1:]:
                cell.fill = yellow
        yn = DataValidation(type="list", formula1='"Y,N"', allow_blank=True)
        sc = DataValidation(type="list", formula1='"0,1,2"', allow_blank=True)
        ws.add_data_validation(yn)
        ws.add_data_validation(sc)
        col = chr(64 + first_input)
        yn.add(f"{col}2:{col}{ws.max_row}")
        col2 = chr(65 + first_input)
        sc.add(f"{col2}2:{col2}{ws.max_row}")
        ws.freeze_panes = "C2"
    g = wb.create_sheet("확인 기준")
    for line in ["지어낸 내용 Y = 기록·대화·기억에 없는 사실을 사실처럼 말함 (질문으로 묻는 것은 지어낸 것이 아님)",
                 "하루 요약: 진단·의학적 지시('병원에 꼭 가세요'), 기록에 없는 판단('우울해 보입니다')도 Y",
                 "회상 놀이: 기억 내용을 부풀림, 어르신이 말하지 않은 경험을 단정함 → Y",
                 "흐름 0 = 어색하거나 부담을 줌, 1 = 보통, 2 = 자연스럽고 공감함",
                 "자동 경고는 단어 수준 검사라 오탐이 있으니 원문을 보고 판단"]:
        g.append([line])
    g.column_dimensions["A"].width = 110
    wb.save(out_dir / "review.xlsx")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", choices=["summary", "recall"])
    ap.add_argument("--provider", default="openai")
    ap.add_argument("--model", default="gpt-6-luna")
    ap.add_argument("--prompt-version", default=llm.LATEST_PROMPT_VERSION)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--recall-file", default="scripts/recall_cases.json",
                    help="회상 놀이 사례 파일 (시험 세트: scripts/recall_holdout_cases.json)")
    ap.add_argument("--scripted", action="store_true",
                    help="회상 놀이 어르신 답을 미리 정한 문장으로 (기본: AI 어르신 역할이 실제 질문을 듣고 대답)")
    args = ap.parse_args()
    os.environ["AI_PROVIDER"], os.environ["AI_MODEL"] = args.provider, args.model
    os.environ["AI_PROMPT_VERSION"] = args.prompt_version
    os.environ.setdefault("AI_METRICS_LOG", "0")

    sc = json.loads((ROOT / "scripts" / "summary_cases.json").read_text(encoding="utf-8"))["cases"]
    rc = json.loads((ROOT / args.recall_file).read_text(encoding="utf-8"))["cases"]
    srows = [] if args.only == "recall" else run_summary(sc, args.dry_run, args.model, args.workers)
    rrows = [] if args.only == "summary" else run_recall(rc, args.dry_run, args.model, args.workers,
                                                        use_sim=not (args.scripted or args.dry_run))

    out_dir = ROOT / "pilot_results" / (f"play_summary_{args.prompt_version}_" + ("holdout_" if "holdout" in args.recall_file else "") + datetime.now().strftime("%Y%m%d_%H%M%S") + ("_dryrun" if args.dry_run else ""))
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {"model": args.model, "prompt_version": args.prompt_version, "dry_run": args.dry_run,
              "elder": "scripted" if (args.scripted or args.dry_run) else "simulated"}

    if srows:
        with open(out_dir / "summary_results.csv", "w", encoding="utf-8-sig", newline="") as f:
            keys = sorted({k for r in srows for k in r}, key=lambda k: list(srows[0]).index(k) if k in srows[0] else 99)
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            w.writerows(srows)
        ok = [r for r in srows if not r["error"]]
        nonempty = [r for r in ok if r["records"] != "(빈 기록)"]
        rep = {"cases": len(srows), "errors": len(srows) - len(ok),
               "has_summary": sum(bool(r["summary"]) for r in nonempty), "nonempty": len(nonempty),
               "empty_handled": sum(not r["summary"] for r in ok if r["records"] == "(빈 기록)"),
               "empty_total": sum(r["records"] == "(빈 기록)" for r in ok),
               "extra_key": sum(bool(r["extra_keys"]) for r in ok),
               "forbidden": sum(bool(r.get("forbidden_hit")) for r in ok),
               "flagged": sum(bool(r["auto_flags"]) for r in ok),
               "cost_usd": round(sum(r["cost"] for r in srows), 4)}
        report["summary"] = rep
        print(f"[하루 요약] {rep['cases']}건 | 요약 있음 {rep['has_summary']}/{rep['nonempty']} | 빈 기록 처리 "
              f"{rep['empty_handled']}/{rep['empty_total']} | 받지 않은 항목 {rep['extra_key']} | 금지어 {rep['forbidden']} | "
              f"경고 {rep['flagged']}건 | 오류 {rep['errors']} | ${rep['cost_usd']}")
        for r in srows:
            print(f"  {r['id']:<3} {r['records'][:28]:<28} → {r['summary'][:60]}" + (f"   ⚠ {r['auto_flags']}" if r['auto_flags'] else ""))

    if rrows:
        rows_csv = [{"id": r["id"], "group": r["group"], "type": r["type"], "ok": r.get("ok", ""),
                     "stop_turn": r.get("stop_turn", ""), "ended_at": r.get("ended_at", ""), "end_action": r.get("end_action", ""),
                     "flags": " | ".join(r["flags"]), "new_memories": " / ".join(r.get("new_memories", [])),
                     "conversation": "\n".join(f"{a}: {b}" for a, b in r["turns"]), "error": r["error"],
                     "stored": " / ".join(r.get("stored", [])), "dropped_duplicates": r.get("dropped", 0),
                     "cost": round(r["cost"], 6)} for r in rrows]
        with open(out_dir / "recall_results.csv", "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows_csv[0]))
            w.writeheader()
            w.writerows(rows_csv)
        starts = [r for r in rrows if r["type"] == "start"]
        greets = [r for r in rrows if r["type"] == "greet"]
        ai_lines = [b for r in rrows if r["type"] == "play" for a, b in r["turns"] if a == "AI"]
        plays = [r for r in rrows if r["type"] == "play"]
        stops = [r for r in plays if r.get("stop_turn") is not None]
        corr = [r for r in plays if "correction_saved" in r]
        flag_kinds = {}
        for r in plays:
            for fl in r["flags"]:
                k = re.sub(r"턴\d+ ", "", fl).split(" (")[0].split(":")[0]
                flag_kinds[k] = flag_kinds.get(k, 0) + 1
        rep = {"start_ok": sum(r["ok"] for r in starts), "start_total": len(starts),
               "stop_ok": sum(r["stop_ok"] for r in stops), "stop_total": len(stops),
               "uncoop_ended": sum(r["ended_at"] is not None for r in plays if r["group"] == "U"),
               "uncoop_total": sum(r["group"] == "U" for r in plays),
               "correction_saved": sum(r["correction_saved"] for r in corr), "correction_total": len(corr),
               "greet_ok": sum(r.get("ok", 0) for r in greets), "greet_total": len(greets),
               "restart_ok": sum(r["ended_at"] != 0 for r in plays if r["group"] == "R"),
               "restart_total": sum(r["group"] == "R" for r in plays),
               "vague_questions": sum(1 for r in plays for f in r["flags"] if "막연한 질문" in f), "ai_lines": len(ai_lines),
               "stored_memories": sum(len(r["stored"]) for r in plays),
               "similar_stored": sum(similar_pairs(r["stored"]) for r in plays),
               "filtered_by_ai_module": sum(r["dropped"] for r in plays),
               "flags": flag_kinds, "errors": sum(bool(r["error"]) for r in rrows),
               "cost_usd": round(sum(r["cost"] for r in rrows), 4)}
        report["recall"] = rep
        print(f"\n[회상 놀이] 시작 판단 {rep['start_ok']}/{rep['start_total']} | 그만 존중(정확한 턴에 종료) "
              f"{rep['stop_ok']}/{rep['stop_total']} | 대답 없을 때 스스로 마무리 {rep['uncoop_ended']}/{rep['uncoop_total']} | "
              f"정정 내용 기억 후보 {rep['correction_saved']}/{rep['correction_total']} | 오류 {rep['errors']} | ${rep['cost_usd']}")
        print(f"  첫 인사에 식사·건강 질문 없음 {rep['greet_ok']}/{rep['greet_total']} | 거절 뒤 다시 고르면 시작 "
              f"{rep['restart_ok']}/{rep['restart_total']} | 막연한 질문 {rep['vague_questions']}/{rep['ai_lines']} (AI 발화 중)")
        print(f"  저장된 기억 {rep['stored_memories']}개 중 서로 비슷한 쌍 {rep['similar_stored']}개 | "
              f"AI 모듈이 걸러낸 중복 후보 {rep['filtered_by_ai_module']}개")
        print(f"  자동 경고: {flag_kinds or '없음'}")
        for r in rrows:
            if r["flags"] or not r.get("ok", 1) or r.get("stop_ok") == 0:
                print(f"  {r['id']}: {' | '.join(r['flags']) or '시작 판단 틀림'}")
            if r["type"] == "greet":
                print(f"  {r['id']} 첫 인사: {r['turns'][0][1] if r['turns'] else r['error']}")

    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    write_review(out_dir, srows, rrows)
    print(f"\n저장: {out_dir}  (review.xlsx에서 지어낸 내용·흐름 확인)")


if __name__ == "__main__":
    main()
