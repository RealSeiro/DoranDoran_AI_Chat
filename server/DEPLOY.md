# 클라우드 배포와 보안 (서버·DB 담당: 김도현)

앱은 이 서버하고만 통신하고, LLM API 키는 이 서버에만 있습니다. **API 키를 앱(APK)에 넣지 않습니다.**
APK는 누구나 풀어 볼 수 있어서, 앱에 넣은 키는 쉽게 꺼낼 수 있기 때문입니다.

```
폰 앱 ──HTTPS(443)──▶ Caddy ──▶ 서버(api:8000) ──▶ DB(db:5432)
                       (인증서)        │
                                      └──▶ LLM API (키는 서버의 .env에만)
```

바깥에 열리는 문은 Caddy의 80·443뿐입니다. 서버와 DB는 바깥에서 직접 접속할 수 없습니다.

## 배포 순서 (Ubuntu 클라우드 서버 한 대 기준)

1. 클라우드에서 서버를 하나 만들고 (1GB 메모리로 충분), 방화벽에서 **22(SSH), 80, 443만** 엽니다.
2. 도메인을 서버 IP에 연결합니다. 무료라면 DuckDNS 등에서 `dorandoran.duckdns.org` 같은 주소를 만들어 서버 IP를 적습니다.
3. 서버에 Docker를 설치하고 저장소를 받습니다.
   ```
   curl -fsSL https://get.docker.com | sh
   git clone https://github.com/RealSeiro/DoranDoran_AI_Chat.git && cd DoranDoran_AI_Chat/server
   ```
4. `.env`를 만듭니다. `cp .env.example .env` 후 아래 값을 채웁니다.
   - `JWT_SECRET`, `POSTGRES_PASSWORD`: 각각 `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`로 만든 값
   - `DOMAIN`, `POSTGRES_USER`, `POSTGRES_DB`
   - `AI_MODULE=llm`, `AI_PROVIDER`, `AI_MODEL`, 해당 회사의 API 키
   - (푸시를 쓰면) `FIREBASE_CREDENTIALS` 파일을 `server/` 안에 두고 경로를 적기
   - `chmod 600 .env` (서버의 다른 계정이 못 읽게)
5. 켭니다.
   ```
   docker compose -f docker-compose.prod.yml up -d --build
   curl https://<도메인>/health        # {"ok":true} 이면 성공
   ```
6. 앱의 서버 주소를 `https://<도메인>`으로 바꿉니다. (`http://`는 쓰지 않음)

로그 보기: `docker compose -f docker-compose.prod.yml logs -f api`

## 들어가 있는 보안 조치

성능(응답 속도·AI 답변 품질)에 영향이 없는 것만 넣었습니다.

| 막는 것 | 조치 | 어디 |
|---|---|---|
| API 키 유출 | 키는 서버 `.env`에만. 앱·저장소·이미지에 없음 | `.gitignore`, `.dockerignore` |
| 도청·변조 | HTTPS만 사용 (인증서 자동 발급·갱신), HSTS | `Caddyfile`, `app/main.py` |
| 외부 LLM으로 개인정보 전송 | 전화번호·주민번호·계좌·이메일·상세 주소를 보내기 직전에 `[전화번호]`처럼 가림. 이름·지역·나이는 대화에 필요해서 그대로 보냄 | `ai/privacy.py` |
| LLM 회사 쪽 저장 | OpenAI에 저장하지 말라고 요청 (`store=False`) | `ai/llm.py` |
| AI 요금 폭주 | 어르신 1명당 1분 30번·하루 600번, 서버 전체 하루 20000번 | `app/limits.py` |
| 계정 대량 생성 | 같은 IP에서 시간당 계정 10개 | `app/routers/accounts.py` |
| 비밀번호 맞히기 | 10분 동안 같은 IP, 같은 이메일로 각각 10번까지만 틀릴 수 있음 | `app/routers/accounts.py` |
| 초대 코드 맞히기 | 보호자 1명당 10분에 5번 | `app/routers/accounts.py` |
| 큰 요청으로 서버 괴롭히기 | 요청 하나 64KB, 말 한 마디 1000자, 비밀번호 128자 | `Caddyfile`, `app/main.py`, 각 API |
| 내부 정보 노출 | 운영 시 API 설명서(`/docs`) 숨김, 예상 못 한 오류도 앱엔 짧은 안내만 | `app/main.py` |
| 남의 데이터 조회 | 모든 조회에서 주인 확인, 보호자는 연결·항목별 동의 확인 (기존) | `app/auth.py` |
| 비밀번호 유출 | PBKDF2 해시로만 저장 (기존) | `app/auth.py` |
| 서버가 뚫렸을 때 피해 | 컨테이너를 일반 사용자로 실행, DB는 바깥에 안 열림 | `Dockerfile`, `docker-compose.prod.yml` |
| 사고 추적 | 접속 기록: 시각·IP·사용자 번호·주소·결과·걸린 시간. 대화 내용·토큰·비밀번호는 안 남김 | `app/main.py` |

## 횟수 제한 숫자를 바꾸고 싶으면

`.env`의 `LIMIT_...` 값을 바꾸고 `docker compose -f docker-compose.prod.yml up -d`로 다시 켭니다.
한도에 걸리면 앱은 `429` 응답과 `Retry-After`(몇 초 뒤 다시 시도할지)를 받습니다. 앱은 안내 문구를 보여 주면 됩니다.

## 키 관리 습관

- LLM 회사 콘솔에서 **월 사용 한도(spending limit)**를 걸어 둡니다. 서버 제한과 별개로 마지막 안전장치입니다.
- 키가 채팅·스크린샷·커밋에 한 번이라도 노출되면 바로 폐기하고 새로 만듭니다.
- 발표·시연이 끝나면 시연용 키를 폐기합니다.
