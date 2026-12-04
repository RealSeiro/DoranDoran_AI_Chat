"""보안 조치 검사: 횟수 제한, 요청 크기 제한, 운영 모드에서 /docs 숨김, 보안 헤더, 오류 내용 숨김.
실행: python scripts/security_check.py   (DB가 켜져 있어야 함. AI는 시험용 fake로 돌므로 API 비용 없음)
마지막에 '보안 검사 모두 통과'가 나오면 성공."""
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["SCHEDULER_ENABLED"] = "0"
os.environ["AI_MODULE"] = "fake"
os.environ.setdefault("JWT_SECRET", "security-check-only-" + "x" * 40)
# 검사를 빨리 끝내려고 한도를 작게 둔다
os.environ.update(LIMIT_AI_PER_MINUTE="4", LIMIT_ELDER_SIGNUP_PER_HOUR="3", LIMIT_LOGIN_FAILS="3",
                  APP_ENV="production")

from fastapi.testclient import TestClient  # noqa: E402

from app import limits  # noqa: E402
from app.main import app  # noqa: E402

c = TestClient(app, raise_server_exceptions=False)
stamp = datetime.now().strftime("%H%M%S%f")
n = 0


def check(cond, msg):
    global n
    if not cond:
        raise SystemExit(f"✗ 확인 실패: {msg}")
    n += 1
    print(f"  ✓ {msg}")


limits.reset()

# 1) 운영 모드: API 설명서 숨김, 보안 헤더
check(c.get("/docs").status_code == 404 and c.get("/openapi.json").status_code == 404, "운영 모드에서 /docs·/openapi.json 숨김")
h = c.get("/health").headers
check(h.get("x-content-type-options") == "nosniff" and h.get("cache-control") == "no-store"
      and "max-age" in h.get("strict-transport-security", ""), "보안 헤더(nosniff, no-store, HSTS) 붙음")

# 2) 어르신 계정 대량 생성 막기 (같은 IP 시간당 3개로 낮춰 둠)
codes = [c.post("/auth/elder", json={"name": f"검사{i}"}).status_code for i in range(4)]
check(codes[:3] == [200, 200, 200] and codes[3] == 429, f"같은 IP에서 계정 4번째 생성은 429 ({codes})")

# 3) AI 호출 횟수 제한 (1분 4번으로 낮춰 둠). 대화 시작 1번 + 말 3번 = 4번까지 통과, 5번째 429
limits.reset()
tok = c.post("/auth/elder", json={"name": "한도검사"}).json()["token"]
H = {"Authorization": f"Bearer {tok}"}
cid = c.post("/conversations", headers=H).json()["conversation_id"]
codes = [c.post(f"/conversations/{cid}/turns", headers=H, json={"text": "안녕"}).status_code for _ in range(4)]
check(codes[:3] == [200, 200, 200] and codes[3] == 429, f"AI 호출 5번째는 429 ({codes})")
r = c.post(f"/conversations/{cid}/turns", headers=H, json={"text": "안녕"})
check(r.status_code == 429 and int(r.headers.get("retry-after", "0")) > 0, "429에 Retry-After(몇 초 뒤 재시도) 포함")
check(c.post(f"/conversations/{cid}/end", headers=H).status_code == 200, "한도에 걸려도 대화 끝내기(요약 저장)는 됨")

# 4) 로그인 비밀번호 맞히기 막기 (10분 3번으로 낮춰 둠)
limits.reset()
email = f"sec{stamp}@t.com"
check(c.post("/auth/signup", json={"name": "보호자", "email": email, "password": "right-pw"}).status_code == 200, "보호자 가입")
codes = [c.post("/auth/login", json={"email": email, "password": "wrong"}).status_code for _ in range(4)]
check(codes == [401, 401, 401, 429], f"비밀번호 3번 틀린 뒤엔 429 ({codes})")
check(c.post("/auth/login", json={"email": email, "password": "right-pw"}).status_code == 429,
      "잠긴 동안엔 맞는 비밀번호도 거절 (맞히기 공격이 성공 여부를 알 수 없게)")
limits.reset()
check(c.post("/auth/login", json={"email": email, "password": "right-pw"}).status_code == 200, "시간이 지나면(초기화) 다시 로그인됨")

# 5) 입력 크기 제한
check(c.post("/auth/login", json={"email": email, "password": "x" * 200}).status_code == 422, "비밀번호 128자 초과는 입력 오류")
check(c.post("/auth/signup", json={"name": "a", "email": "not-an-email", "password": "pw1234"}).status_code == 422,
      "이메일 모양이 아니면 입력 오류")
big = c.post("/auth/elder", content=b'{"name":"' + b"a" * 70000 + b'"}', headers={"content-type": "application/json"})
check(big.status_code == 413, "64KB 넘는 요청은 413")

# 6) 토큰 없거나 위조면 거절
check(c.post("/conversations").status_code in (401, 403), "토큰 없이 대화 시작 불가")
check(c.post("/conversations", headers={"Authorization": "Bearer forged.token.value"}).status_code == 401, "위조 토큰 거절")

# 7) 예상 못 한 오류도 내부 정보 없이 짧은 안내만
@app.get("/__boom")
def _boom():
    raise RuntimeError("secret detail: OPENAI_API_KEY=sk-...")
r = c.get("/__boom")
check(r.status_code == 500 and "secret" not in r.text and "OPENAI" not in r.text, "500 오류 응답에 내부 내용이 안 나감")

# 8) 터널 뒤 진짜 IP: 설정이 꺼져 있으면 CF-Connecting-IP를 믿지 않음 (위조 방지)
limits.reset()
codes = [c.post("/auth/elder", json={"name": "위조"}, headers={"CF-Connecting-IP": f"9.9.9.{i}"}).status_code
         for i in range(4)]
check(codes[3] == 429, f"TRUST_CF_HEADER가 꺼져 있으면 머리글로 IP를 바꿔도 제한을 못 피함 ({codes})")
limits.TRUST_CF_HEADER = True     # 터널 모드
limits.reset()
a = [c.post("/auth/elder", json={"name": "갑"}, headers={"CF-Connecting-IP": "1.1.1.1"}).status_code for _ in range(4)]
b = c.post("/auth/elder", json={"name": "을"}, headers={"CF-Connecting-IP": "2.2.2.2"}).status_code
check(a[3] == 429 and b == 200, f"터널 모드에선 접속자별로 따로 셈: 1.1.1.1 {a}, 다른 사람 {b}")
limits.TRUST_CF_HEADER = False

limits.reset()
print(f"\n보안 검사 모두 통과 ({n}개)")
