#!/usr/bin/env bash
# 도란도란 서버 AI를 GPT-6 Luna(OpenAI)로 바꾼다. 키는 화면에 보이지 않게 입력받고, 시험 호출이 성공할 때만 바꾼다.
set -euo pipefail
cd "$(dirname "$0")"
C=(sudo docker compose -f docker-compose.prod.yml)
MODEL=gpt-6-luna

read -rsp "OpenAI API 키를 붙여 넣고 Enter (화면에 안 보여요): " KEY; echo
[ -n "$KEY" ] || { echo "키가 비어 있어요. 아무것도 바꾸지 않았어요."; exit 1; }

echo "1/3 키로 $MODEL 시험 호출 중..."
if ! printf '%s' "$KEY" | "${C[@]}" exec -T api python -c "
import sys, openai
c = openai.OpenAI(api_key=sys.stdin.read().strip(), timeout=30)
c.responses.create(model='$MODEL', input='Reply with the word OK.', store=False)
" >/dev/null 2>/tmp/gpt_check.err; then
  echo "시험 호출 실패. 서버는 그대로 Gemini로 돌아가요. 오류 마지막 줄:"
  tail -1 /tmp/gpt_check.err | sed -E 's/sk-[A-Za-z0-9_-]+/sk-***/g'; rm -f /tmp/gpt_check.err; exit 1
fi
rm -f /tmp/gpt_check.err

echo "2/3 .env 바꾸는 중 (예전 설정은 .env.bak-gemini 로 보관)"
cp -p .env .env.bak-gemini
KEY="$KEY" MODEL="$MODEL" python3 - <<'PY'
import os, re
p = ".env"; s = open(p, encoding="utf-8").read()
for k, v in {"AI_MODULE": "llm", "AI_PROVIDER": "openai", "AI_MODEL": os.environ["MODEL"], "OPENAI_API_KEY": os.environ["KEY"]}.items():
    s, n = re.subn(rf"^{k}=.*$", lambda m: f"{k}={v}", s, flags=re.M)
    if n == 0: s += f"\n{k}={v}\n"
open(p, "w", encoding="utf-8").write(s)
PY
chmod 600 .env .env.bak-gemini
unset KEY

echo "3/3 API 서버 다시 켜는 중..."
"${C[@]}" up -d --force-recreate api >/dev/null
for i in $(seq 1 30); do curl -fsS https://dorandoranchat.duckdns.org/health >/dev/null 2>&1 && break; sleep 2; done
curl -fsS https://dorandoranchat.duckdns.org/health && echo
grep -E "^AI_(PROVIDER|MODEL)=" .env
echo "끝. 되돌리려면: cp -p .env.bak-gemini .env && ${C[*]} up -d --force-recreate api"
