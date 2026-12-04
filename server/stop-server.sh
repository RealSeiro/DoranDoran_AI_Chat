#!/usr/bin/env bash
# 서버 끄기 (데이터는 남음). 데이터까지 지우려면: docker compose -f docker-compose.team.yml down -v
cd "$(dirname "$0")" && docker compose -f docker-compose.team.yml down && echo "서버를 껐어요. 데이터는 남아 있어요."
