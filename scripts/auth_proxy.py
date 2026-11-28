"""Query Agent 웹 UI용 Basic Auth 리버스 프록시.

adk api_server는 인증이 없으므로(ADK 문서 명시), 이 프록시를 외부 접점으로
쓴다. 모든 경로에 HTTP Basic Auth를 요구하고, 인증된 요청만 127.0.0.1의
업스트림으로 스트리밍 프록시한다(SSE 안전 — 버퍼링 없음).

자격증명 파일: <repo>/.server_auth — 한 줄에 user:password 형식(여러 줄 가능).
chmod 600 필수. .gitignore 에 포함되어 커밋되지 않는다.

사용: bash scripts/run_server.sh   (adk api_server + 이 프록시 함께 기동)
"""
from __future__ import annotations

import base64
import hmac
import os
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from starlette.background import BackgroundTask

REPO = Path(__file__).resolve().parent.parent
AUTH_FILE = Path(os.environ.get("QA_AUTH_FILE", REPO / ".server_auth"))
UPSTREAM = os.environ.get("QA_UPSTREAM", "http://127.0.0.1:8000")
WEB_DIR = (REPO / "web").resolve()

app = FastAPI()


def _client() -> httpx.AsyncClient:
    """프로시용 AsyncClient (lazy 생성, shutdown에서 정리)."""
    if not hasattr(app.state, "client"):
        app.state.client = httpx.AsyncClient(base_url=UPSTREAM, timeout=httpx.Timeout(600.0))
    return app.state.client


@app.on_event("shutdown")
async def _close_client() -> None:
    client = getattr(app.state, "client", None)
    if client is not None:
        await client.aclose()


def _load_credentials() -> dict[str, str]:
    """자격증명 파일을 매 요청마다 읽는다 — 파일 수정 시 재시작 불필요."""
    creds: dict[str, str] = {}
    if AUTH_FILE.exists():
        for line in AUTH_FILE.read_text().splitlines():
            line = line.strip()
            if line and ":" in line and not line.startswith("#"):
                user, _, password = line.partition(":")
                creds[user] = password
    return creds


def _check_auth(request: Request) -> None:
    header = request.headers.get("authorization", "")
    if not header.startswith("Basic "):
        raise HTTPException(401, "인증 필요", {"WWW-Authenticate": "Basic realm=query-agent"})
    try:
        decoded = base64.b64decode(header[6:]).decode("utf-8")
        user, _, password = decoded.partition(":")
    except Exception:  # noqa: BLE001
        raise HTTPException(401, "잘못된 인증 헤더", {"WWW-Authenticate": "Basic realm=query-agent"})
    creds = _load_credentials()
    if not creds:
        raise HTTPException(503, f"자격증명 파일이 없거나 비어 있음: {AUTH_FILE}")
    expected = creds.get(user)
    if expected is None or not hmac.compare_digest(password, expected):
        raise HTTPException(401, "인증 실패", {"WWW-Authenticate": "Basic realm=query-agent"})


def _serve_static_or_none(request: Request, path: str) -> FileResponse | None:
    """web/ 아래 정적 파일이면 인증 후 서빙. 아니면 None (프록시로 진행)."""
    if request.method not in ("GET", "HEAD"):
        return None
    target = (WEB_DIR / path).resolve()
    if path and target.is_file() and target.is_relative_to(WEB_DIR):
        _check_auth(request)
        return FileResponse(target)
    return None


HOP_BY_HOP = {
    "connection", "keep-alive", "transfer-encoding", "te", "trailer",
    "proxy-authorization", "proxy-authenticate", "upgrade",
    "host", "content-length", "authorization",
}


@app.api_route(
    "/{path:path}",
    methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"],
)
async def entry(request: Request, path: str) -> Response:
    static_response = _serve_static_or_none(request, path)
    if static_response is not None:
        return static_response

    _check_auth(request)

    if not path:  # "/"
        return FileResponse(WEB_DIR / "index.html")

    client = _client()
    headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_BY_HOP}
    body = await request.body()
    upstream = await client.send(
        client.build_request(request.method, f"{UPSTREAM}/{path}", headers=headers, content=body),
        stream=True,
    )
    resp_headers = {
        k: v for k, v in upstream.headers.items()
        if k.lower() not in HOP_BY_HOP and k.lower() != "content-encoding"
    }
    if (upstream.headers.get("content-type") or "").startswith("text/event-stream"):
        return StreamingResponse(
            upstream.aiter_raw(),
            status_code=upstream.status_code,
            headers=resp_headers,
            background=BackgroundTask(upstream.aclose),
        )
    content = await upstream.aread()
    return Response(
        content,
        status_code=upstream.status_code,
        headers=resp_headers,
        background=BackgroundTask(upstream.aclose),
    )


if __name__ == "__main__":
    uvicorn.run(app, host=os.environ.get("QA_HOST", "0.0.0.0"), port=int(os.environ.get("QA_PORT", "8080")))
