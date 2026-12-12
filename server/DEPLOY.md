# 서버 열기와 보안 (서버·DB 담당: 김도현)

앱은 이 서버하고만 통신하고, LLM API 키는 이 서버에만 있습니다. **API 키를 앱(APK)에 넣지 않습니다.**
APK는 누구나 풀어 볼 수 있어서, 앱에 넣은 키는 쉽게 꺼낼 수 있기 때문입니다.

**팀 서버는 클라우드에 24시간 켜져 있습니다: `https://dorandoranchat.duckdns.org`** (앱의 기본 주소)

- **운영 중인 서버 관리:** 바로 아래 "지금 운영 중인 서버"
- **내 컴퓨터로 시험용 서버 열기:** 서버 코드를 고쳐서 올리기 전에 시험할 때. 그 아래 "팀원용: 내 컴퓨터로 서버 열기"
- **새 클라우드 서버에 처음부터 배포하기:** 맨 아래 "클라우드 배포"

## 지금 운영 중인 서버

| 항목 | 값 |
|---|---|
| 주소 | `https://dorandoranchat.duckdns.org` (DuckDNS 무료 도메인 → 아래 IP) |
| 클라우드 | Azure for Students 구독 (크레딧 100달러, 2027-12-11 만료) |
| VM | 이름 `dorandoran`, 리소스 그룹 `dorandoran-rg`, 리전 Japan East, 크기 Standard_B2ts_v2 (CPU 2개·메모리 1GB), Ubuntu 24.04 |
| 공인 IP | `20.46.182.220` |
| 접속 계정 | `azureuser` + SSH 키 `dorandoran_key.pem` (서버 담당자 컴퓨터의 `~/.ssh/`에만 있음, **GitHub·단톡에 올리지 않음**) |
| 서버 위치 | VM의 `~/dorandoran/server` (`.env`도 여기. 권한 600) |
| 구성 | `docker-compose.prod.yml` (Caddy HTTPS → api → Postgres). 세 컨테이너 모두 자동 재시작이라 VM이 재부팅돼도 알아서 켜짐 |
| 그 밖에 | 메모리가 1GB라 스왑 2GB를 잡아 둠, 시간대 Asia/Seoul |

Korea Central·Korea South는 학생 구독 정책상 VM을 만들 수 없어서 Japan East에 두었습니다. 서울과의 왕복 지연은 30~40ms 정도라 체감 차이는 없습니다.

아래 명령은 모두 **서버 담당자 컴퓨터의 PowerShell**에서, 저장소 맨 위 폴더 기준입니다.

**서버에 접속하기**
```
ssh -i $HOME\.ssh\dorandoran_key.pem azureuser@20.46.182.220
```

**서버 코드 업데이트 (server 폴더를 고친 뒤)**
```
tar -czf server.tgz --exclude=pilot_results --exclude=.env --exclude=__pycache__ server
scp -i $HOME\.ssh\dorandoran_key.pem server.tgz azureuser@20.46.182.220:~/
ssh -i $HOME\.ssh\dorandoran_key.pem azureuser@20.46.182.220 "tar -xzf server.tgz -C ~/dorandoran && rm server.tgz && cd ~/dorandoran/server && sudo docker compose -f docker-compose.prod.yml up -d --build"
Remove-Item server.tgz
```
- 서버의 `.env`는 압축에 넣지 않으므로 그대로 남습니다.
- 끝나면 `https://dorandoranchat.duckdns.org/health`가 `{"ok":true}`인지 확인합니다.

**아래 명령은 서버에 접속한 뒤 (`cd ~/dorandoran/server` 에서)**

| 하고 싶은 것 | 명령 |
|---|---|
| 상태 보기 | `sudo docker compose -f docker-compose.prod.yml ps` |
| 서버 로그 보기 (Ctrl+C로 나감) | `sudo docker compose -f docker-compose.prod.yml logs -f api` |
| 다시 켜기 | `sudo docker compose -f docker-compose.prod.yml restart api` |
| 메모리 보기 | `free -m` |
| DB 백업 | `sudo docker compose -f docker-compose.prod.yml exec -T db pg_dump -U anbu anbu > backup-$(date +%F).sql` |

**진짜 AI (요금 발생):** 지금은 `AI_MODULE=llm`, `AI_PROVIDER=openai`, `AI_MODEL=gpt-6-luna`로 켜져 있습니다 (2026-12-12부터. 그 전에는 개발용으로 `gemini-3.5-flash-lite`를 썼습니다).

**OpenAI 키 바꾸기:** 서버에 접속한 뒤
```
~/dorandoran/server/switch-to-gpt.sh
```
키를 붙여 넣으라는 안내가 나오면 붙이고 Enter (화면에 안 보임). 스크립트가 그 키로 GPT-6 Luna를 먼저 시험 호출하고, 성공할 때만 예전 `.env`를 `.env.bak-gemini`로 보관한 뒤 `.env`를 바꾸고 API 서버를 다시 켭니다. 크레딧이 없거나 키가 틀리면 아무것도 바꾸지 않고 멈춥니다.
되돌리기: `cp -p .env.bak-gemini .env && sudo docker compose -f docker-compose.prod.yml up -d --force-recreate api`

**다른 회사·모델로 바꾸기**
1. 서버에 접속해서 `nano ~/dorandoran/server/.env`
2. `AI_MODULE=llm`으로 바꾸고, `OPENAI_API_KEY=` 뒤에 키를 붙여 넣기 (다른 회사면 `AI_PROVIDER`·`AI_MODEL`과 해당 키). Ctrl+O, Enter로 저장 → Ctrl+X로 나가기
3. `cd ~/dorandoran/server && sudo docker compose -f docker-compose.prod.yml up -d --force-recreate api`
- **키는 채팅·스크린샷·커밋에 절대 남기지 않습니다.** 서버의 `.env`에만 둡니다.
- LLM 회사 콘솔에서 월 사용 한도(spending limit)를 꼭 걸어 둡니다.

**요금 확인**
- VM은 시간당 약 0.0136달러이고, 디스크·공인 IP까지 합쳐 한 달 10~15달러 정도가 크레딧에서 빠집니다. Azure 포털 → **Education → Overview**에서 남은 크레딧을 봅니다.
- 크레딧이 떨어지면 자동 결제 없이 서버가 멈춥니다. 그 전에 다른 학생 계정으로 옮기거나 구독을 갱신합니다.
- 프로젝트가 끝나면 포털에서 리소스 그룹 `dorandoran-rg`를 지우면 VM·디스크·IP가 한꺼번에 정리됩니다. (DB 백업 먼저)

**IP가 바뀌었을 때:** VM을 지우고 다시 만들면 공인 IP가 바뀝니다. 그때는 https://www.duckdns.org 에서 `dorandoranchat`의 current ip를 새 IP로 바꾸면 앱은 그대로 씁니다. 평소 재부팅·정지 후 시작으로는 바뀌지 않습니다.

## 팀원용: 내 컴퓨터로 서버 열기 (시험용)

```
팀원 폰 ──HTTPS──▶ Cloudflare ◀══터널══ 내 컴퓨터 (서버 + DB, 전부 Docker 안)
```

내 컴퓨터가 Cloudflare 쪽으로 먼저 연결을 거는 방식이라 **공유기 설정이 필요 없고 집 IP도 드러나지 않습니다.** HTTPS도 자동입니다.

**처음 한 번**
1. [Docker Desktop](https://www.docker.com/products/docker-desktop/)을 설치하고 켭니다. (Python·DB를 따로 설치할 필요 없음)
2. 저장소를 받습니다. GitHub에서 **Code → Download ZIP** 후 압축을 풀어도 됩니다.

**켜기:** `server` 폴더의 **`start-server.bat`** 더블클릭 (맥: 터미널에서 `./start-server.sh`)
- 처음엔 몇 분 걸립니다. 끝나면 `https://xxxx.trycloudflare.com` 주소가 크게 나오고 클립보드에 복사됩니다 (`SERVER_URL.txt`에도 저장).
- 이 주소를 앱의 서버 주소에 넣으면 팀원 폰 어디서든 접속됩니다.

**끄기:** **`stop-server.bat`** 더블클릭 (맥: `./stop-server.sh`). 데이터는 남습니다.

**알아 둘 것**
- **AI 모드:** 처음엔 시험용 가짜 AI(요금 없음)로 켜집니다. 실제 LLM으로 하려면 `server/.env`에서 `AI_MODULE=llm`으로 바꾸고 API 키를 넣은 뒤 다시 켭니다. **API 키는 팀 단톡이나 GitHub에 올리지 말고 개인 메시지로만** 주고받습니다.
- **주소는 켤 때마다 바뀔 수 있습니다.** Docker를 껐다 켜거나 컴퓨터를 재시작하면 새 주소가 나오니, 앱의 서버 주소도 바꿔야 합니다.
- **컴퓨터가 꺼지거나 절전 모드로 들어가면 서버도 멈춥니다.** 시연 날엔 절전 모드를 꺼 두세요.
- **데이터는 서버를 켠 컴퓨터마다 따로입니다.** 민경 님 컴퓨터에서 만든 계정은 현준 님 컴퓨터 서버에는 없습니다. 시연은 한 사람 컴퓨터로 통일하세요.
- 이 컴퓨터에서는 `http://localhost:8000/health`로 서버 상태를 볼 수 있습니다. 바깥(터널)에서는 API 설명서(`/docs`)가 숨겨져 있습니다. `/docs`가 필요하면 `server/README.md`의 "처음 실행" 방식으로 개발 모드 서버를 켭니다.
- 무료 임시 터널이라 속도·가용성 보장은 없습니다. 시험과 시연에는 충분하지만, 실제 운영은 아래 클라우드 배포로 합니다.

## 클라우드 배포 (새 서버에 처음부터)

지금 서버(위 "지금 운영 중인 서버")가 이 순서로 만들어졌습니다. 서버를 새로 만들거나 다른 계정으로 옮길 때 씁니다.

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
| 터널 뒤에서 횟수 제한이 팀 전체 합계가 되는 문제 | 터널 모드에서만 Cloudflare가 알려 준 진짜 접속자 IP 사용 (그 외엔 위조 방지를 위해 무시) | `app/limits.py`, `docker-compose.team.yml` |
| 초대 코드 맞히기 | 보호자 1명당 10분에 5번 | `app/routers/accounts.py` |
| 큰 요청으로 서버 괴롭히기 | 요청 하나 64KB, 말 한 마디 1000자, 비밀번호 128자 | `Caddyfile`, `app/main.py`, 각 API |
| 내부 정보 노출 | 운영 시 API 설명서(`/docs`) 숨김, 예상 못 한 오류도 앱엔 짧은 안내만 | `app/main.py` |
| 남의 데이터 조회 | 모든 조회에서 주인 확인, 보호자는 연결·항목별 동의 확인 (기존) | `app/auth.py` |
| 비밀번호 유출 | PBKDF2 해시로만 저장 (기존) | `app/auth.py` |
| 서버가 뚫렸을 때 피해 | 컨테이너를 일반 사용자로 실행, DB는 바깥에 안 열림, 팀원용은 공유기 포트도 안 엶 | `Dockerfile`, `docker-compose.prod.yml` |
| 사고 추적 | 접속 기록: 시각·IP·사용자 번호·주소·결과·걸린 시간. 대화 내용·토큰·비밀번호는 안 남김 | `app/main.py` |

## 횟수 제한 숫자를 바꾸고 싶으면

`.env`의 `LIMIT_...` 값을 바꾸고 `docker compose -f docker-compose.prod.yml up -d`로 다시 켭니다.
한도에 걸리면 앱은 `429` 응답과 `Retry-After`(몇 초 뒤 다시 시도할지)를 받습니다. 앱은 안내 문구를 보여 주면 됩니다.

## 키 관리 습관

- LLM 회사 콘솔에서 **월 사용 한도(spending limit)**를 걸어 둡니다. 서버 제한과 별개로 마지막 안전장치입니다.
- 키가 채팅·스크린샷·커밋에 한 번이라도 노출되면 바로 폐기하고 새로 만듭니다.
- 발표·시연이 끝나면 시연용 키를 폐기합니다.
