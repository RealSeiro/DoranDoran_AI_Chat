-- AI 친구 서비스 · PostgreSQL 스키마 v2 (서버·DB 담당 김도현)
-- 기획안 v2 기준: 자유 대화 + 개인화 기억 + 인지 놀이 + 동의 기반 보호자 공유
-- 실행: psql -d anbu -f schema.sql

-- ⓪ 공유 항목 종류 ------------------------------------------------
-- 일상 기록·요약의 항목이자, 보호자 공유 동의의 단위. 새 항목은 행 하나 추가로 끝.
CREATE TABLE share_categories (
  code     TEXT PRIMARY KEY,               -- 'MEAL'
  label    TEXT NOT NULL,                  -- '식사'
  is_daily BOOLEAN NOT NULL DEFAULT true,  -- true = 대화에서 나온 일상 정보 항목 / false = 놀이 참여처럼 다른 데이터
  sort     SMALLINT NOT NULL DEFAULT 0
);
INSERT INTO share_categories (code, label, is_daily, sort) VALUES
  ('MEAL',     '식사',          true,  1),
  ('MOOD',     '기분',          true,  2),
  ('ACTIVITY', '활동',          true,  3),
  ('HEALTH',   '건강 관련 언급', true,  4),
  ('PLAY',     '놀이 참여',     false, 5);

-- ① 사람과 연결 -----------------------------------------------------
CREATE TABLE users (
  id            BIGSERIAL PRIMARY KEY,
  role          TEXT NOT NULL CHECK (role IN ('ELDER','GUARDIAN')),
  name          TEXT NOT NULL,
  email         TEXT UNIQUE,                 -- 보호자만
  password_hash TEXT,                        -- 보호자만 (원문 저장 금지)
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE care_links (                    -- 보호자 ↔ 어르신 (N:M)
  id          BIGSERIAL PRIMARY KEY,
  guardian_id BIGINT NOT NULL REFERENCES users(id),
  elder_id    BIGINT NOT NULL REFERENCES users(id),
  status      TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','REVOKED')),
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (guardian_id, elder_id)
);

CREATE TABLE invite_codes (                  -- 어르신 앱이 만든 초대 코드 → 보호자가 입력
  code       CHAR(6) PRIMARY KEY,
  elder_id   BIGINT NOT NULL REFERENCES users(id),
  expires_at TIMESTAMPTZ NOT NULL,
  used_at    TIMESTAMPTZ,
  used_by    BIGINT REFERENCES users(id)
);

CREATE TABLE consents (                      -- 연결마다 × 항목마다. 행이 없으면 '공유 안 함'
  link_id    BIGINT NOT NULL REFERENCES care_links(id),
  category   TEXT NOT NULL REFERENCES share_categories(code),
  granted    BOOLEAN NOT NULL DEFAULT false,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (link_id, category)
);

CREATE TABLE devices (
  id           BIGSERIAL PRIMARY KEY,
  user_id      BIGINT NOT NULL REFERENCES users(id),
  fcm_token    TEXT NOT NULL UNIQUE,
  last_seen_at TIMESTAMPTZ
);

-- ② 대화 -------------------------------------------------------------
CREATE TABLE conversations (                 -- 어르신이 시작한 대화 한 번 (예약 없음)
  id         BIGSERIAL PRIMARY KEY,
  elder_id   BIGINT NOT NULL REFERENCES users(id),
  started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  ended_at   TIMESTAMPTZ,
  status     TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','ENDED'))
);
-- 한 어르신에게 진행 중인 대화는 하나만
CREATE UNIQUE INDEX one_active_conversation ON conversations (elder_id) WHERE status = 'ACTIVE';

CREATE TABLE turns (                         -- 말 한 마디. 보관 기간이 지나면 스케줄러가 지움
  id              BIGSERIAL PRIMARY KEY,
  conversation_id BIGINT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  seq             INT NOT NULL,
  speaker         TEXT NOT NULL CHECK (speaker IN ('AI','ELDER')),
  text            TEXT NOT NULL,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (conversation_id, seq)
);

-- ③ 기억 -------------------------------------------------------------
CREATE TABLE memories (                      -- 관심사·선호·경험. 대화에서 실제로 나온 것만
  id              BIGSERIAL PRIMARY KEY,
  elder_id        BIGINT NOT NULL REFERENCES users(id),
  kind            TEXT NOT NULL CHECK (kind IN ('INTEREST','PREFERENCE','EXPERIENCE','PERSON','OTHER')),
  content         TEXT NOT NULL,             -- '젊을 때 남편과 제주도 신혼여행을 다녀옴'
  topic           TEXT,                      -- 'TRAVEL' 처럼 퀴즈 카테고리와 이어질 수 있는 주제 (선택)
  evidence        TEXT NOT NULL,             -- 근거가 된 어르신 말 (그대로 인용)
  source_conversation_id BIGINT REFERENCES conversations(id) ON DELETE SET NULL,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_used_at    TIMESTAMPTZ,
  UNIQUE (elder_id, content)
);

-- ④ 놀이 -------------------------------------------------------------
CREATE TABLE quiz_questions (                -- 문제은행 (원본: quiz_bank.json → scripts/build_quiz_bank.py)
  id         BIGSERIAL PRIMARY KEY,
  category   TEXT NOT NULL CHECK (category IN ('MUSIC', 'FOOD', 'TRAVEL', 'PROVERB', 'SEASON')),
  question   TEXT NOT NULL,
  answer     TEXT NOT NULL,                  -- 대표 정답
  accepted   TEXT[] NOT NULL DEFAULT '{}',   -- 정답으로 인정할 다른 표현
  hint       TEXT,
  verified   BOOLEAN NOT NULL DEFAULT false, -- 팀 검수 완료 여부
  active     BOOLEAN NOT NULL DEFAULT true,
  UNIQUE (question)
);

CREATE TABLE play_sessions (                 -- 놀이 한 판
  id              BIGSERIAL PRIMARY KEY,
  elder_id        BIGINT NOT NULL REFERENCES users(id),
  conversation_id BIGINT REFERENCES conversations(id) ON DELETE SET NULL,
  kind            TEXT NOT NULL CHECK (kind IN ('RECALL','QUIZ')),
  quiz_category   TEXT CHECK (quiz_category IN ('MUSIC', 'FOOD', 'TRAVEL', 'PROVERB', 'SEASON')),
  memory_id       BIGINT REFERENCES memories(id) ON DELETE SET NULL,   -- 회상 놀이의 바탕이 된 기억
  current_question_id BIGINT REFERENCES quiz_questions(id),           -- 퀴즈: 지금 답을 기다리는 문제
  status          TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','COMPLETED','STOPPED')),
  started_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  ended_at        TIMESTAMPTZ,
  CHECK (kind <> 'QUIZ' OR quiz_category IS NOT NULL)
);
CREATE UNIQUE INDEX one_active_play ON play_sessions (elder_id) WHERE status = 'ACTIVE';

CREATE TABLE quiz_answers (                  -- 퀴즈 답과 판정
  id              BIGSERIAL PRIMARY KEY,
  play_session_id BIGINT NOT NULL REFERENCES play_sessions(id) ON DELETE CASCADE,
  question_id     BIGINT NOT NULL REFERENCES quiz_questions(id),
  user_answer     TEXT NOT NULL,
  is_correct      BOOLEAN NOT NULL,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (play_session_id, question_id)
);

-- ⑤ 일상 -------------------------------------------------------------
CREATE TABLE daily_records (                 -- 대화에서 어르신이 직접 말한 일상 정보
  id              BIGSERIAL PRIMARY KEY,
  elder_id        BIGINT NOT NULL REFERENCES users(id),
  day             DATE NOT NULL,             -- 한국 날짜
  category        TEXT NOT NULL REFERENCES share_categories(code),
  content         TEXT NOT NULL,             -- '점심에 국수를 드심'
  evidence        TEXT NOT NULL,             -- 근거 발화
  source_conversation_id BIGINT REFERENCES conversations(id) ON DELETE SET NULL,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE daily_checks (                  -- 일상 확인 질문은 하루 최대 1번
  elder_id        BIGINT NOT NULL REFERENCES users(id),
  day             DATE NOT NULL,
  asked_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  conversation_id BIGINT REFERENCES conversations(id) ON DELETE SET NULL,
  declined        BOOLEAN NOT NULL DEFAULT false,   -- 어르신이 답하기 싫다고 함
  PRIMARY KEY (elder_id, day)
);

CREATE TABLE daily_summaries (               -- 날짜별 요약. 항목별로 나눠 저장해야 동의별로 걸러 보여줄 수 있음
  elder_id   BIGINT NOT NULL REFERENCES users(id),
  day        DATE NOT NULL,
  category   TEXT NOT NULL REFERENCES share_categories(code),
  summary    TEXT NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (elder_id, day, category)
);

-- ⑥ 알림 -------------------------------------------------------------
CREATE TABLE notification_log (              -- 하루 1번 대화 알림. 같은 날 두 번 못 보내게 PK로 막음
  elder_id BIGINT NOT NULL REFERENCES users(id),
  day      DATE NOT NULL,
  sent_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  delivered BOOLEAN NOT NULL DEFAULT false,
  PRIMARY KEY (elder_id, day)
);

-- 색인
CREATE INDEX ON turns (conversation_id, seq);
CREATE INDEX ON memories (elder_id, created_at DESC);
CREATE INDEX ON daily_records (elder_id, day);
CREATE INDEX ON play_sessions (elder_id, started_at);

-- ⑦ 퀴즈 문제은행 105문제 (음악·트로트 25, 음식·요리 25, 여행·지역 25, 속담 15, 명절·절기 15) — scripts/build_quiz_bank.py가 quiz_bank.json으로 만든 부분, 직접 고치지 마세요
-- 팀 검수가 끝난 문제만 verified = true. .env의 QUIZ_ONLY_VERIFIED=1이면 검수된 문제만 출제된다.
INSERT INTO quiz_questions (category, question, answer, accepted, hint, verified) VALUES
('MUSIC', '"내 나이가 어때서"를 부른 가수는 누구일까요?', '오승근', '{}'::text[], '성이 오씨예요', false),
('MUSIC', '"동백 아가씨"를 부른 가수는 누구일까요?', '이미자', '{}'::text[], '엘레지의 여왕이라고 불려요', false),
('MUSIC', '"네 박자"를 부른 가수는 누구일까요?', '송대관', '{}'::text[], '"해뜰날"도 이분 노래예요', false),
('MUSIC', '1982년에 나온 노래 "아파트"를 부른 가수는 누구일까요?', '윤수일', '{}'::text[], '성이 윤씨예요', false),
('MUSIC', '"칠갑산"을 부른 가수는 누구일까요?', '주병선', '{}'::text[], '성이 주씨예요', false),
('MUSIC', '"사랑의 미로"를 부른 가수는 누구일까요?', '최진희', '{}'::text[], '성이 최씨인 여자 가수예요', false),
('MUSIC', '"만남"을 부른 가수는 누구일까요?', '노사연', '{}'::text[], '"우리 만남은 우연이 아니야"로 시작해요', false),
('MUSIC', '가왕이라고 불리는 가수의 대표곡인 "돌아와요 부산항에"를 부른 사람은 누구일까요?', '조용필', '{}'::text[], '성이 조씨예요', false),
('MUSIC', '"남행열차"를 부른 가수는 누구일까요?', '김수희', '{}'::text[], '성이 김씨인 여자 가수예요', false),
('MUSIC', '2020년 "내일은 미스터트롯" 첫 시즌의 우승자는 누구일까요?', '임영웅', ARRAY['영웅']::text[], '"이제 나만 믿어요"를 불렀어요', false),
('FOOD', '동짓날에 먹는 붉은 죽은 무엇일까요?', '팥죽', ARRAY['동지팥죽']::text[], '팥을 삶아서 만들어요', false),
('FOOD', '정월 대보름에 호두나 땅콩을 깨물어 먹는 풍습은 무엇일까요?', '부럼깨기', ARRAY['부럼']::text[], '"부"로 시작해요', false),
('FOOD', '추석에 빚어 먹는 반달 모양의 떡은 무엇일까요?', '송편', '{}'::text[], '솔잎을 깔고 쪄요', false),
('FOOD', '설날 아침에 먹으면 나이를 한 살 먹는다고 하는 음식은 무엇일까요?', '떡국', '{}'::text[], '가래떡을 썰어 넣어요', false),
('FOOD', '삼계탕의 주재료가 되는 고기는 무엇일까요?', '닭', ARRAY['닭고기', '영계']::text[], '"꼬끼오" 하고 울어요', false),
('FOOD', '식혜를 만들 때 쓰는, 보리에 싹을 틔워 말린 재료는 무엇일까요?', '엿기름', ARRAY['엿기름가루', '엿질금']::text[], '"엿"으로 시작해요', false),
('FOOD', '된장과 간장을 만들기 위해 콩을 삶아 뭉쳐서 띄운 덩어리는 무엇일까요?', '메주', '{}'::text[], '두 글자예요', false),
('FOOD', '전주를 대표하는, 여러 나물을 얹어 비벼 먹는 음식은 무엇일까요?', '비빔밥', ARRAY['전주비빔밥']::text[], '고추장을 넣고 비벼요', false),
('FOOD', '춘천을 대표하는, 양념한 닭고기를 철판에 볶은 요리는 무엇일까요?', '닭갈비', ARRAY['춘천닭갈비']::text[], '"닭"으로 시작해요', false),
('FOOD', '초복, 중복, 말복 가운데 가장 먼저 오는 날은 무엇일까요?', '초복', '{}'::text[], '"처음"이라는 뜻의 글자가 들어가요', false),
('TRAVEL', '남한에서 가장 높은 산은 무엇일까요?', '한라산', '{}'::text[], '제주도에 있어요', false),
('TRAVEL', '돌, 바람, 여자가 많다고 해서 제주도를 부르는 말은 무엇일까요?', '삼다도', ARRAY['삼다']::text[], '"셋이 많다"는 뜻이에요', false),
('TRAVEL', '불국사와 석굴암이 있는 도시는 어디일까요?', '경주', ARRAY['경주시']::text[], '신라의 수도였어요', false),
('TRAVEL', '해운대 해수욕장이 있는 도시는 어디일까요?', '부산', ARRAY['부산시', '부산광역시']::text[], '우리나라 제2의 도시예요', false),
('TRAVEL', '울릉도 동쪽에 있는 우리나라의 섬은 어디일까요?', '독도', '{}'::text[], '"독"으로 시작해요', false),
('TRAVEL', '"한국의 나폴리"라고 불리는 경상남도의 항구 도시는 어디일까요?', '통영', ARRAY['통영시']::text[], '충무김밥이 유명해요', false),
('TRAVEL', '안동에 있는, 하회탈로 유명한 마을은 어디일까요?', '하회마을', ARRAY['하회', '안동하회마을']::text[], '"하회"로 시작해요', false),
('TRAVEL', '전라남도 보성은 어떤 차를 재배하는 밭으로 유명할까요?', '녹차', ARRAY['녹차밭']::text[], '초록색 차예요', false),
('TRAVEL', '서울 남산 꼭대기에 있는 타워를 흔히 뭐라고 부를까요?', '남산타워', ARRAY['N서울타워', '엔서울타워']::text[], '산 이름이 들어가요', false),
('TRAVEL', '단양팔경으로 유명한 단양은 어느 도에 있을까요?', '충청북도', ARRAY['충북']::text[], '바다가 없는 도예요', false),
('MUSIC', '"울고 넘는 박달재"를 부른 가수는 누구일까요?', '박재홍', '{}'::text[], '성이 박씨예요', false),
('MUSIC', '"님과 함께"를 부른 가수는 누구일까요?', '남진', '{}'::text[], '이름이 두 글자이고 성이 남씨예요', false),
('MUSIC', '2000년대에 강진이 불러 크게 인기를 얻은 노래는 무엇일까요?', '땡벌', '{}'::text[], '벌 이름이 들어가요', false),
('MUSIC', '"어머나"를 부른 가수는 누구일까요?', '장윤정', '{}'::text[], '성이 장씨인 여자 가수예요', false),
('MUSIC', '태진아가 부른 노래로, 사랑은 아무나 할 수 없다는 제목의 노래는 무엇일까요?', '사랑은 아무나 하나', '{}'::text[], '사랑은으로 시작해요', false),
('MUSIC', '"찰랑찰랑"을 부른 가수는 누구일까요?', '이자연', '{}'::text[], '성이 이씨인 여자 가수예요', false),
('MUSIC', '"무조건"을 부른 가수는 누구일까요?', '박상철', '{}'::text[], '성이 박씨예요', false),
('MUSIC', '김연자가 부른 노래로, 제목이 아모르로 시작하는 곡은 무엇일까요?', '아모르 파티', '{}'::text[], '파티라는 말이 들어가요', false),
('MUSIC', '나훈아가 부른 노래로, 멈춘 시계를 제목으로 한 곡은 무엇일까요?', '고장난 벽시계', ARRAY['고장 난 벽시계']::text[], '벽에 걸린 시계예요', false),
('MUSIC', '"목포의 눈물"을 부른 가수는 누구일까요?', '이난영', '{}'::text[], '목포 출신 여자 가수예요', false),
('MUSIC', '이미자가 부른 노래로, 섬에서 일하는 선생님을 제목으로 한 곡은 무엇일까요?', '섬마을 선생님', '{}'::text[], '섬마을로 시작해요', false),
('MUSIC', '"비 내리는 영동교"를 부른 가수는 누구일까요?', '주현미', '{}'::text[], '약사 출신 가수예요', false),
('MUSIC', '"아빠의 청춘"을 부른 가수는 누구일까요?', '오기택', '{}'::text[], '성이 오씨예요', false),
('MUSIC', '"소양강 처녀"를 부른 가수는 누구일까요?', '김태희', '{}'::text[], '성이 김씨인 여자 가수예요', false),
('MUSIC', '"홍도야 우지 마라"를 부른 가수는 누구일까요?', '김영춘', '{}'::text[], '성이 김씨예요', false),
('FOOD', '복날에 닭에 인삼과 찹쌀을 넣고 끓여 먹는 음식은 무엇일까요?', '삼계탕', ARRAY['계삼탕']::text[], '"삼"으로 시작해요', false),
('FOOD', '김장할 때 배춧잎 사이사이에 넣는 양념을 무엇이라고 할까요?', '김칫소', ARRAY['김치소', '김장속', '배추속']::text[], '"김치"로 시작해요', false),
('FOOD', '밀가루 반죽에 팥소를 넣고 물고기 모양 틀에 구운 겨울 간식은 무엇일까요?', '붕어빵', ARRAY['잉어빵']::text[], '물고기 이름이 들어가요', false),
('FOOD', '밥알을 엿기름물에 삭혀 만든 달콤한 전통 음료는 무엇일까요?', '식혜', ARRAY['감주']::text[], '밥알이 동동 떠요', false),
('FOOD', '생강과 계피를 달인 물에 곶감을 넣어 먹는 전통 음료는 무엇일까요?', '수정과', '{}'::text[], '"수"로 시작해요', false),
('FOOD', '평양과 함흥의 이름을 붙인 종류가 있는 차가운 국수 음식은 무엇일까요?', '냉면', ARRAY['평양냉면', '함흥냉면', '물냉면']::text[], '차가울 "냉"자가 들어가요', false),
('FOOD', '가래떡을 고추장 양념에 볶거나 끓인 음식은 무엇일까요?', '떡볶이', '{}'::text[], '"떡"으로 시작해요', false),
('FOOD', '콩을 갈아 만든 차가운 국물에 국수를 말아 먹는 여름 음식은 무엇일까요?', '콩국수', '{}'::text[], '"콩"으로 시작해요', false),
('FOOD', '정월 대보름에 다섯 가지 곡식을 섞어 지어 먹는 밥은 무엇일까요?', '오곡밥', '{}'::text[], '숫자 다섯이 들어가요', false),
('FOOD', '통영을 대표하는, 밥만 만 김밥을 오징어무침·석박지와 따로 먹는 음식은 무엇일까요?', '충무김밥', '{}'::text[], '통영의 옛 이름이 들어가요', false),
('FOOD', '안동을 대표하는, 닭고기와 채소·당면을 간장 양념에 졸인 요리는 무엇일까요?', '안동찜닭', ARRAY['찜닭']::text[], '"찜"이 들어가요', false),
('FOOD', '생일날 아침에 끓여 먹는, 바다 해초로 만든 국은 무엇일까요?', '미역국', '{}'::text[], '아기를 낳은 뒤에도 먹어요', false),
('FOOD', '곱게 간 얼음 위에 삶은 팥을 얹어 먹는 여름 간식은 무엇일까요?', '팥빙수', '{}'::text[], '"팥"으로 시작해요', false),
('FOOD', '무를 네모나게 썰어 담근 김치는 무엇일까요?', '깍두기', '{}'::text[], '"깍"으로 시작해요', false),
('FOOD', '쌀로 빚은, 하얗고 탁한 우리나라 전통 술은 무엇일까요?', '막걸리', '{}'::text[], '막 걸러 낸 술이에요', false),
('TRAVEL', '남한에서 가장 긴 강은 무엇일까요?', '낙동강', '{}'::text[], '경상도를 지나 남해로 흘러가요', false),
('TRAVEL', '흔들바위와 울산바위로 유명한 강원도의 산은 무엇일까요?', '설악산', '{}'::text[], '"설"로 시작해요', false),
('TRAVEL', '서울 종로에 있는, 조선을 세우고 가장 먼저 지은 으뜸 궁궐은 무엇일까요?', '경복궁', '{}'::text[], '광화문이 정문이에요', false),
('TRAVEL', '봄마다 벚꽃 군항제가 열리는 창원시의 지역은 어디일까요?', '진해', ARRAY['진해구', '창원 진해']::text[], '해군 도시로 유명해요', false),
('TRAVEL', '여름마다 머드 축제가 열리는 충청남도의 도시는 어디일까요?', '보령', ARRAY['보령시']::text[], '충청남도 서해안의 도시예요', false),
('TRAVEL', '정조가 쌓은 화성 성곽이 있는 경기도의 도시는 어디일까요?', '수원', ARRAY['수원시']::text[], '갈비로도 유명해요', false),
('TRAVEL', '1967년에 우리나라 첫 국립공원으로 지정된 산은 무엇일까요?', '지리산', '{}'::text[], '경상도와 전라도에 걸쳐 있는 산이에요', false),
('TRAVEL', '봄마다 매화 축제가 열리는, 섬진강을 낀 전라남도의 도시는 어디일까요?', '광양', ARRAY['광양시']::text[], '제철소로도 유명해요', false),
('TRAVEL', '대나무 숲인 죽녹원으로 유명한 전라남도의 고장은 어디일까요?', '담양', ARRAY['담양군']::text[], '떡갈비도 유명해요', false),
('TRAVEL', '한옥마을과 비빔밥으로 유명한 전북의 도시는 어디일까요?', '전주', ARRAY['전주시']::text[], '"전"으로 시작해요', false),
('TRAVEL', '강릉에 있는, 해돋이와 바닷가 기차역으로 유명한 곳은 어디일까요?', '정동진', '{}'::text[], '바닷가에서 해 뜨는 모습을 보기 좋은 곳이에요', false),
('TRAVEL', '설악산 아래 동해안 도시로, 아바이마을과 오징어순대로 유명한 곳은 어디일까요?', '속초', ARRAY['속초시']::text[], '"속"으로 시작해요', false),
('TRAVEL', '백제의 마지막 도읍으로, 낙화암이 있는 충청남도의 고장은 어디일까요?', '부여', ARRAY['부여군']::text[], '"부"로 시작해요', false),
('TRAVEL', '고려의 도읍이었고 지금은 북한에 있는, 인삼으로 유명한 도시는 어디일까요?', '개성', '{}'::text[], '"개"로 시작해요', false),
('TRAVEL', '남한에서 가장 큰 섬은 어디일까요?', '제주도', ARRAY['제주']::text[], '한라산이 있어요', false),
('PROVERB', '속담을 이어 볼까요? 가는 말이 고와야, 그다음은 무엇일까요?', '오는 말이 곱다', ARRAY['오는 말이 고와요']::text[], '"오는 말"로 시작해요', false),
('PROVERB', '속담을 이어 볼까요? 낮말은 새가 듣고, 그다음은 무엇일까요?', '밤말은 쥐가 듣는다', ARRAY['밤말은 쥐가 들어요']::text[], '밤에 다니는 작은 동물이 나와요', false),
('PROVERB', '속담을 이어 볼까요? 소 잃고, 그다음은 무엇일까요?', '외양간 고친다', ARRAY['외양간을 고친다']::text[], '소가 사는 곳이 나와요', false),
('PROVERB', '속담을 이어 볼까요? 원숭이도, 그다음은 무엇일까요?', '나무에서 떨어진다', ARRAY['나무에서 떨어져요']::text[], '원숭이가 사는 곳에서 생기는 일이에요', false),
('PROVERB', '속담을 이어 볼까요? 세 살 버릇, 그다음은 무엇일까요?', '여든까지 간다', ARRAY['여든까지 가요']::text[], '나이가 나와요', false),
('PROVERB', '속담을 이어 볼까요? 백지장도, 그다음은 무엇일까요?', '맞들면 낫다', ARRAY['맞들면 나아요']::text[], '함께 들면 어떻다는 말이에요', false),
('PROVERB', '속담을 이어 볼까요? 등잔 밑이, 그다음은 무엇일까요?', '어둡다', ARRAY['어두워요', '어두워']::text[], '밝다의 반대예요', false),
('PROVERB', '속담을 이어 볼까요? 하늘이 무너져도, 그다음은 무엇일까요?', '솟아날 구멍이 있다', ARRAY['솟아날 구멍이 있어요']::text[], '"솟아날"이 들어가요', false),
('PROVERB', '속담을 이어 볼까요? 티끌 모아, 그다음은 무엇일까요?', '태산', '{}'::text[], '아주 큰 산이에요', false),
('PROVERB', '속담을 이어 볼까요? 고래 싸움에, 그다음은 무엇일까요?', '새우 등 터진다', ARRAY['새우 등이 터진다']::text[], '작은 바다 생물이 나와요', false),
('PROVERB', '속담을 이어 볼까요? 서당 개 삼 년이면, 그다음은 무엇일까요?', '풍월을 읊는다', ARRAY['풍월을 읊어요']::text[], '시를 짓고 노래한다는 뜻의 말이 들어가요', false),
('PROVERB', '속담을 이어 볼까요? 금강산도, 그다음은 무엇일까요?', '식후경', '{}'::text[], '밥을 먹은 뒤라는 뜻이에요', false),
('PROVERB', '속담을 이어 볼까요? 발 없는 말이, 그다음은 무엇일까요?', '천 리 간다', ARRAY['천리 간다', '천 리를 간다']::text[], '아주 먼 거리를 말해요', false),
('PROVERB', '속담을 이어 볼까요? 콩 심은 데 콩 나고, 그다음은 무엇일까요?', '팥 심은 데 팥 난다', ARRAY['팥 심은 데 팥이 난다']::text[], '붉은 곡식이 나와요', false),
('PROVERB', '속담을 이어 볼까요? 우물을 파도, 그다음은 무엇일까요?', '한 우물을 파라', ARRAY['한 우물을 파야 한다']::text[], '숫자 하나가 들어가요', false),
('SEASON', '음력 1월 1일, 떡국을 먹고 세배를 하는 명절은 무엇일까요?', '설날', ARRAY['구정', '설']::text[], '새해 첫날이에요', false),
('SEASON', '음력 8월 15일, 송편을 빚고 성묘하는 명절은 무엇일까요?', '추석', ARRAY['한가위', '중추절']::text[], '가을에 오는 큰 명절이에요', false),
('SEASON', '음력 1월 15일, 부럼을 깨고 오곡밥을 먹는 날은 무엇일까요?', '정월 대보름', ARRAY['대보름']::text[], '달과 관련된 날이에요', false),
('SEASON', '음력 5월 5일, 창포물에 머리를 감고 그네를 뛰는 명절은 무엇일까요?', '단오', ARRAY['단옷날', '수릿날']::text[], '"단"으로 시작해요', false),
('SEASON', '일 년 중 밤이 가장 긴 날로, 팥죽을 먹는 절기는 무엇일까요?', '동지', ARRAY['동짓날']::text[], '겨울 "동"자가 들어가요', false),
('SEASON', '일 년 중 낮이 가장 긴 절기는 무엇일까요?', '하지', '{}'::text[], '여름 "하"자가 들어가요', false),
('SEASON', '추석 전에 조상 산소의 풀을 베어 정리하는 일을 무엇이라고 할까요?', '벌초', ARRAY['금초']::text[], '"벌"로 시작해요', false),
('SEASON', '설날 어른께 세배를 드리고 받는 돈을 무엇이라고 할까요?', '세뱃돈', ARRAY['세배돈']::text[], '"세배"가 들어가요', false),
('SEASON', '음력 한 해의 마지막 날을 무엇이라고 할까요?', '섣달그믐', ARRAY['섣달 그믐']::text[], '"섣달"로 시작해요', false),
('SEASON', '봄이 시작된다는 뜻으로, 24절기 중 첫 번째 절기는 무엇일까요?', '입춘', '{}'::text[], '들어갈 입, 봄 춘이라는 글자를 써요', false),
('SEASON', '개구리가 겨울잠에서 깨어난다는 절기는 무엇일까요?', '경칩', '{}'::text[], '"경"으로 시작해요', false),
('SEASON', '추석 밤에 여럿이 손을 잡고 둥글게 돌며 노래하는 놀이는 무엇일까요?', '강강술래', ARRAY['강강수월래']::text[], '"강강"으로 시작해요', false),
('SEASON', '설날 무렵 긴 널판 양 끝에서 번갈아 뛰어오르는 놀이는 무엇일까요?', '널뛰기', '{}'::text[], '"널"로 시작해요', false),
('SEASON', '정월 대보름에 논두렁 밭두렁에 불을 놓으며 하던 놀이는 무엇일까요?', '쥐불놀이', ARRAY['쥐불']::text[], '작은 동물 이름이 들어가요', false),
('SEASON', '여름 삼복 가운데 가장 마지막 날은 무엇일까요?', '말복', '{}'::text[], '"끝"이라는 뜻의 글자가 들어가요', false);
-- ⑦ 끝
