#!/usr/bin/env bash
# 도란도란 서버 켜기 (맥·리눅스). 터미널에서: cd server && ./start-server.sh
# 하는 일: 설정 파일(.env) 준비 → 서버·DB·터널 켜기 → 폰에 넣을 HTTPS 주소 보여 주기
set -euo pipefail
cd "$(dirname "$0")"
C=(docker compose -f docker-compose.team.yml)

echo "[1/4] Docker 확인..."
docker info >/dev/null 2>&1 || { echo "Docker Desktop이 꺼져 있어요. 켜고 다시 실행해 주세요."; exit 1; }

echo "[2/4] 설정 파일 확인..."
[ -f .env ] || { cp .env.example .env; echo "      .env 를 새로 만들었어요."; }
if grep -Eq '^JWT_SECRET=(여기에.*|dev-secret.*)?[[:space:]]*$' .env; then
  secret=$(openssl rand -base64 48 | tr -d '\n=' | tr '+/' '-_')
  tmp=$(mktemp); sed "s|^JWT_SECRET=.*|JWT_SECRET=${secret}|" .env > "$tmp" && mv "$tmp" .env
  echo "      토큰 서명 열쇠(JWT_SECRET)를 무작위로 만들었어요."
fi
if grep -Eq '^AI_MODULE=[[:space:]]*llm[[:space:]]*$' .env; then echo "      AI 모드: 실제 LLM (요금 나감)"; else echo "      AI 모드: 시험용 가짜 AI (요금 없음)"; fi

echo "[3/4] 서버·DB·터널 켜는 중... (처음엔 몇 분 걸려요)"
"${C[@]}" up -d --build
for _ in $(seq 60); do curl -fsS http://localhost:8000/health >/dev/null 2>&1 && break; sleep 2; done
curl -fsS http://localhost:8000/health >/dev/null 2>&1 || { "${C[@]}" logs --tail 30 api; echo "서버가 응답하지 않아요."; exit 1; }

echo "[4/4] HTTPS 주소 받는 중..."
url=""
for _ in $(seq 30); do
  url=$("${C[@]}" logs tunnel 2>&1 | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -1 || true)
  [ -n "$url" ] && break; sleep 2
done
[ -n "$url" ] || { "${C[@]}" logs --tail 20 tunnel; echo "터널 주소를 못 받았어요."; exit 1; }
printf '%s' "$url" > SERVER_URL.txt
command -v pbcopy >/dev/null && printf '%s' "$url" | pbcopy || true

echo
echo "=============================================================="
echo "  서버가 켜졌어요. 앱의 서버 주소에 이걸 넣으세요:"
echo
echo "      $url"
echo
echo "  - 이 컴퓨터를 끄거나 재우면 서버도 멈춰요."
echo "  - Docker를 껐다 켜면 주소가 바뀌어요. 다시 실행해서 새 주소를 받으세요."
echo "  - 끄기: ./stop-server.sh"
echo "=============================================================="
