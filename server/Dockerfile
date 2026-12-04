# 서버 이미지. 배포용 docker-compose.prod.yml이 이걸로 서버를 띄운다.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1
WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 서버에 필요한 것만 넣는다 (평가 스크립트·결과, .env는 넣지 않음 → .dockerignore)
COPY app ./app
COPY ai ./ai
COPY migrations ./migrations

# root가 아닌 일반 사용자로 실행: 서버가 뚫려도 컨테이너 안에서 할 수 있는 일을 줄인다
RUN useradd --create-home --uid 10001 appuser
USER appuser

EXPOSE 8000
# --proxy-headers: 앞의 Caddy가 알려 주는 진짜 접속 IP를 믿는다 (횟수 제한·접속 기록에 필요)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--workers", "1"]
