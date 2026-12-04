# AI 친구 서버 v2 (서버·DB 담당: 김도현)

기획안 v2(자유 대화 + 개인화 기억 + 인지 놀이 + 동의 기반 보호자 공유) 기준 서버입니다.
FastAPI + PostgreSQL. 앱(어르신 모드·보호자 모드)은 이 서버하고만 통신하고, AI 함수는 `ai/` 안에서 불립니다.

## 처음 실행 (Windows)

저장소 맨 위에서 `cd server`로 이 폴더에 들어온 뒤 실행합니다.

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"   # 나온 값을 .env의 JWT_SECRET에 붙여 넣기 (안 하면 서버가 안 켜짐)
docker compose up -d                 # DB 켜기 (테이블 16개 + 퀴즈 30문제 자동 생성)
uvicorn app.main:app --reload        # http://localhost:8000/docs
```

- 한 바퀴 시연 겸 검증: `python scripts/demo.py` → 마지막에 "모든 확인 통과 (43개)"
- AI 모듈 약속 검사 (DB 불필요): `python scripts/check_ai.py`
- 보안 조치 검사 (DB 필요, API 비용 없음): `python scripts/security_check.py` → "보안 검사 모두 통과"
- **클라우드 배포(HTTPS)와 보안 조치 목록: [`DEPLOY.md`](DEPLOY.md)** — API 키는 서버에만 두고 앱에는 넣지 않음
- 테이블 구조를 바꿨으면 `docker compose down -v` 후 다시 `up -d` (데이터도 지워짐)

## 기능명세서 ↔ 코드

| ID | 기능 | 어디 |
|---|---|---|
| CON-05 | 자유 대화 API | `POST /conversations`, `/conversations/{id}/turns`, `/end` · `app/service.py` |
| CON-06 | 대화 기록 관리 | `turns` 테이블, `GET /me/conversations` · 보관기간 지나면 원문 삭제 (`TURN_RETENTION_DAYS`). 일상 기록 근거·퀴즈 답에 복사된 원문도 같이 비움. 기억의 근거 문장은 기억과 함께 남음(어르신이 지우면 같이 지워짐) |
| CON-09 | 하루 1번 대화 알림 | `app/scheduler.py` `send_daily_invites` · `notification_log` (같은 날 두 번 안 감, 재호출·보호자 경고 없음) |
| MEM-04 | 기억 데이터 관리 | `memories` · AI가 낸 후보 중 **근거(어르신이 실제 한 말)가 확인되고, 내용이 그 근거와 겹치는 것만** 저장 (`app/rules.py` `evidence_ok`) |
| MEM-06 | 기억 조회·삭제 API | `GET /me/memories`, `DELETE /me/memories/{id}` (본인만) |
| GAME-05 | 퀴즈 문제은행 | `quiz_questions` 105문제, 5분야 (음악·트로트 25, 음식·요리 25, 여행·지역 25, 속담 15, 명절·절기 15). 원본은 `quiz_bank.json`(검수 내역 `quiz_bank_review_notes.md`). 지금은 전부 `verified = false`(검수 전)라 다 출제됨. 팀 검수 후 `verified = true`로 바꾸고 `.env`에 `QUIZ_ONLY_VERIFIED=1`이면 검수된 문제만 나옴. **문제 고치는 법은 아래 "문제은행 고치기"** |
| GAME-06 | 놀이 세션 관리 | `play_sessions` · `POST /conversations/{id}/play`, `/play/stop` · AI 제안 수락 시 자동 시작 |
| GAME-08 | 놀이 참여 기록 | `play_sessions`, `quiz_answers` · `GET /me/plays/stats` |
| GAME-09 | 퀴즈 정답 판정 | `app/rules.py` `judge_quiz` (서버가 문제은행 기준으로 판정 → 결과를 AI에게 알려 줌) |
| FAM-02 | 계정 연결 | 어르신 `POST /me/invite-codes` → 보호자 `POST /links {code}` |
| FAM-04 | 일상 요약 관리 | `daily_records` → 대화 끝날 때 `daily_summaries` (항목별) |
| FAM-06 | 공유 동의·권한 | `consents` · 모든 보호자 조회가 관문 1(연결)·관문 2(동의)를 지남 |
| FAM-08 | 일상 질문 하루 1번 (서버 쪽) | `daily_checks` · AI에게 `allowed_to_ask`로 알려 주고, 어기면 다시 요청·그래도 어기면 서버가 문장을 바꿈. 거절도 기록 |
| FAM-09 | 놀이 참여 현황 제공 | `GET /elders/{id}/days/{day}`의 `play` (PLAY 동의 시) |
| SYS-02 탈퇴 | 계정 삭제 | `DELETE /me` — 그 사람 데이터 전부 즉시 삭제 |
| SYS-02/04/06 | 인증·서버-AI 연동·DB | `app/auth.py`, `app/service.py`의 `call_ai`, `schema.sql` |

## 문제은행 고치기

1. `quiz_bank.json`만 고친다 (문제 추가·수정, 검수가 끝나면 `"verified": true`). 새 분야는 `new_categories`에 추가.
2. `python scripts/build_quiz_bank.py` → `schema.sql`(새 DB용)과 `migrations/002_quiz_bank.sql`(이미 쓰는 DB용)이 다시 만들어진다.
   - 이미 반영된 DB에 또 고친 내용을 넣으려면 `migrations/`에 새 번호 파일이 필요하다: 생성된 파일을 `003_quiz_bank_….sql` 같은 새 이름으로 복사해 둔다 (같은 이름은 한 번만 적용됨).
   - 기존 문제의 **문장**을 바꿨다면 `scripts/build_quiz_bank.py`의 `MIGRATED_FROM`에 옛 문장 → 새 문장을 적는다 (같은 문제 번호를 유지해 퀴즈 기록이 끊기지 않게).
3. `python scripts/quiz_judge_eval.py` → 정답 판정 정확도 확인 (API 비용 없음).
4. 서버를 켜면 이미 쓰고 있는 DB에도 자동 반영된다 (`app/migrate.py`, 적용 기록은 `schema_migrations` 표).

정답 판정(`app/rules.py`): 말끝("~요", "~이야")은 떼고 비교하고, 속담처럼 긴 답은 정답 쪽 말끝도 뗀다("오는 말이 고와요" = "오는 말이 고와").
같은 분야 다른 정답을 함께 말하면 찍기로 보지만, 문제·힌트에 나온 말은 예외다("제주도 한라산" = 정답). "아니면"처럼 둘 중 고르는 말이 있으면 다시 찍기로 본다.

## 앱에서 접속
- 에뮬레이터 `http://10.0.2.2:8000`, 실제 폰은 `uvicorn ... --host 0.0.0.0` 후 `http://<PC IP>:8000`
- 모든 요청에 `Authorization: Bearer <토큰>` (어르신은 `POST /auth/elder`, 보호자는 `/auth/login`으로 받음)
- 푸시 `data.type`: `DAILY_INVITE` (어르신 폰, 누르면 대화 화면으로). `data.notification_id`(`invite-2026-10-23` 꼴)로 앱에서 중복 알림을 걸러낼 수 있음 (계획서 4.2 "중복 알림 수신")

## AI 연결 (곽민석 님)
`ai/contract.py`에 약속이 다 있습니다. 실제 LLM 연결은 `ai/llm.py`입니다.
- `.env`의 `AI_MODULE=fake`(기본값)이면 규칙 기반 시험용 AI, `AI_MODULE=llm`이면 실제 LLM을 씁니다. 키가 없어도 서버·앱 개발은 fake로 됩니다.
- 후보 모델 비교: `AI_PROVIDER`(회사)와 `AI_MODEL`(모델 이름)만 바꾸면 같은 프롬프트·같은 검증으로 다른 모델을 시험합니다. 새 회사는 `ai/llm.py`의 `_PROVIDERS`에 호출 함수 하나를 추가합니다.
- 호출마다 콘솔에 `[ai-metrics] task=… provider=… model=… ms=… in=… out=…`(응답시간·토큰)이 찍힙니다. 대화 내용과 키는 남기지 않습니다.
- 지원 회사(`AI_PROVIDER`): `openai`, `anthropic`, `gemini`, `exaone`. 키는 `.env`의 `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `EXAONE_API_KEY`.
- 약속 검사: `python scripts/check_ai.py ai.llm` (실제 API를 몇 번 호출하므로 비용이 듭니다)
- 후보 모델 파일럿 비교: `python scripts/pilot_compare.py --dry-run`(API 없이 흐름 확인) → `python scripts/pilot_compare.py`(후보 7개 × 사례 13개 × 기억 없음/있음 × 반복 2회 = 364회). 결과는 `pilot_results/<시각>/`에 `responses.csv`(자동 검사 + 사람 채점 칸), `summary.csv`(모델별 요약), `scoring_blind.csv`(모델명을 가린 채점용)로 저장. 이어서 `python scripts/pilot_judge.py judge pilot_results/<시각>`(LLM 채점 2개 + 사람 확인 표본 `human_sample.csv` 생성) → 사람이 표본을 채점한 뒤 `python scripts/pilot_judge.py agree pilot_results/<시각> 채점A.csv [채점B.csv]`(일치율·선정표 `selection.csv`). 한글 Windows에서 `pip install -r requirements.txt`가 cp949 오류로 실패하면 `set PYTHONUTF8=1` 후 다시 실행. 사례는 `scripts/pilot_cases.json`.
- **본실험 (기억 없음 vs 기억 제공, 선정 모델 GPT-6 Luna):** 사례 120개(12개 유형 × 10, `scripts/build_main_cases.py` → `scripts/main_cases.json`). `python scripts/pilot_compare.py --cases-file scripts/main_cases.json --models gpt-6-luna --repeat 1` → `python scripts/pilot_judge.py judge pilot_results/<시각> --judges anthropic:claude-sonnet-5-5,gemini:gemini-3.8-flash --human-random 30` (후보와 다른 회사 채점관 2개 + 사람 확인 30건) → `python scripts/main_report.py pilot_results/<시각> --human 채점.xlsx`
- **선정 모델과 설정:** `AI_MODULE=llm`, `AI_PROVIDER=openai`, `AI_MODEL=gpt-6-luna`. 프롬프트는 `AI_PROMPT_VERSION`(비우면 최신 v8, 실험 재현용으로 v1~v7 선택 가능).
- **개인정보 마스킹:** 외부 API로 보내기 직전에 전화번호·주민번호·계좌/카드·이메일·상세 주소를 가립니다(`ai/privacy.py`, `AI_MASK_PII=1` 기본). DB의 원문은 그대로이고, 가린 표시가 든 기억 후보는 근거 검사에서 버려집니다. 평가: `python scripts/mask_eval.py`(무료)
- **직접 대화해 보기 (DB·서버 없이):** `$env:PYTHONIOENCODING="utf-8"; .venv\Scripts\python.exe scripts\chat_cli.py --store test_memory.json` (명령 `/기억 /오늘 /요약 /퀴즈 음악 /회상 /그만 /새대화 /끝`, `--fake`면 API 없이)
- **기억 추출 F1:** `python scripts/f1_eval.py` (가상 대화 36개 `scripts/f1_cases.json`, 약 $0.05)
- **하루 요약·회상 놀이:** `python scripts/play_summary_eval.py` (요약 24건 + 회상 25건, 회상의 어르신 역할은 AI가 맡음, 약 $0.05)
- **시험 세트(held-out, 프롬프트를 고치는 데 쓰지 않은 사례):** `--cases-file scripts/main_holdout_cases.json`(pilot_compare), `--cases-file scripts/f1_holdout_cases.json`(f1_eval), `--recall-file scripts/recall_holdout_cases.json`(play_summary_eval)
- 실행별 결과·발견한 문제·개선 내용은 `pilot_results/README.md`에 정리되어 있습니다.

Baseline(기억 없이) 비교 실험은 `.env`에서 `MEMORIES_IN_CONTEXT=0`으로 두고 서버를 켜면 됩니다. 이때 AI에 넘어가는 `memories`가 빈 목록이 됩니다.

## 폴더
| 경로 | 내용 |
|---|---|
| `schema.sql` | 테이블 16개 + 퀴즈 30문제 |
| `app/service.py` | 대화 엔진 (말 저장 → 퀴즈 판정 → 맥락 → AI → 후보 검사 후 저장) |
| `app/rules.py` | 서버 규칙: 퀴즈 정답 판정, 근거 확인 |
| `app/scheduler.py` | 하루 1번 알림, 멈춘 대화 정리, 원문 보관기간 정리 |
| `app/auth.py` | 토큰, 관문 1·2 |
| `app/limits.py` | 요청 횟수 제한 (AI 요금 폭주·계정 대량 생성·비밀번호 맞히기 방지) |
| `app/schemas.py` | API 응답 모양 (앱 담당이 보는 곳) |
| `app/routers/` | 계정·연결·동의 / 대화·놀이 / 기억·놀이 기록 / 보호자 화면 |
| `ai/` | 약속(`contract.py`)과 가짜 AI(`fake.py`, 규칙 기반) |
