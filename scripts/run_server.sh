#!/usr/bin/env bash
# Query Agent 서버 기동 — adk api_server(내부) + Basic Auth 프록시(외부 접점).
#
#   bash scripts/run_server.sh
#   QA_HOST=192.168.1.10 QA_PORT=8080 bash scripts/run_server.sh
#
# 자격증명: .server_auth 파일 (user:password, chmod 600)
# 웹 UI:    http://<host>:8080/   (인증 후 web/index.html 로딩, API 동일 오리진)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"
cd "$ROOT"
source venv/bin/activate

if [ ! -s .server_auth ]; then
  echo "자격증명 파일(.server_auth)이 없습니다. 다음으로 생성하세요:" >&2
  echo "  python3 -c \"import secrets; print(f'researcher:{secrets.token_urlsafe(16)}')\" > .server_auth && chmod 600 .server_auth" >&2
  exit 1
fi

# 내부 API 서버 (외부 노출 금지 — 반드시 127.0.0.1 바인딩)
adk api_server --host 127.0.0.1 --port 8000 --allow_origins="*" &
ADK_PID=$!
trap 'kill $ADK_PID 2>/dev/null || true' EXIT

# 업스트림 준비 대기
for i in $(seq 1 30); do
  curl -s -o /dev/null http://127.0.0.1:8000/list-apps && break
  sleep 1
done

echo "웹 UI: http://${QA_HOST:-0.0.0.0}:${QA_PORT:-8080}/  (Basic Auth 필수)"
exec python scripts/auth_proxy.py
