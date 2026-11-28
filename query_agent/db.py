"""멀티 DB 연결 관리 — SQLAlchemy 엔진 레지스트리 + 읽기 전용 가드."""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

from sqlalchemy import create_engine, text

# ── 환경 변수 로드: 프로젝트 .env → 없으면 /opt/data/.env 폴백 ───────────
def _load_env() -> None:
    here = Path(__file__).resolve().parent.parent
    for env_file in (here / ".env", Path("/opt/data/.env")):
        if not env_file.exists():
            continue
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value

_load_env()

# ── 연결 프로필: DB_<NAME>=url 형태의 환경변수를 자동 등록 ────────────────
def _profiles() -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in os.environ.items():
        if key.startswith("DB_") and value:
            out[key[3:].lower()] = value
    here = Path(__file__).resolve().parent.parent
    demo = here / "demo"
    # 데모 SQLite 는 파일이 있으면 항상 등록 (별도 설정 불필요)
    for slug in ("karaoke", "shop", "finance"):
        if (demo / f"{slug}.db").exists():
            out.setdefault(slug, f"sqlite:///{demo / (slug + '.db')}")
    return out

_ENGINES: dict[str, object] = {}
_LAST_ERROR: dict[str, str] = {}


def get_engine(name: str):
    name = (name or "").strip().lower()
    profiles = _profiles()
    if name not in profiles:
        raise ValueError(
            f"알 수 없는 데이터베이스 '{name}'. 등록된 프로필: {', '.join(sorted(profiles)) or '(없음)'}"
        )
    if name not in _ENGINES:
        url = profiles[name]
        kwargs = {"pool_pre_ping": True}
        if url.startswith("sqlite"):
            kwargs = {}
        _ENGINES[name] = create_engine(url, **kwargs)
    return _ENGINES[name]


# ── 읽기 전용 가드 ────────────────────────────────────────────────────────
_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|replace|grant|revoke|"
    r"lock|call|load_file|into\s+(out|dump)file|merge|rename)\b",
    re.IGNORECASE,
)
_MAX_ROWS = 200
_TIMEOUT_S = 15.0


def guard_readonly(sql: str) -> str:
    """SELECT/SHOW/EXPLAIN/DESCRIBE/WITH 외의 문장을 거부한다."""
    stripped = sql.strip().rstrip(";").strip()
    if not stripped:
        raise ValueError("빈 SQL입니다.")
    if ";" in stripped:
        raise ValueError("한 번에 하나의 문장만 실행할 수 있습니다 (세미콜론 금지).")
    head = stripped.split(None, 1)[0].lower()
    if head not in {"select", "show", "explain", "describe", "desc", "with"}:
        raise ValueError(f"읽기 전용 에이전트입니다 — '{head}' 문은 실행할 수 없습니다.")
    if _FORBIDDEN.search(stripped):
        raise ValueError("쓰기/DDL/파일 접근 문법이 감지되어 거부했습니다.")
    return stripped


def run_readonly_sql(name: str, sql: str, limit: int = _MAX_ROWS):
    """가드를 통과한 SQL만 실행하고 JSON 직렬화 가능한 형태로 반환."""
    sql = guard_readonly(sql)
    engine = get_engine(name)
    started = time.time()
    with engine.connect() as conn:
        result = conn.execute(text(sql))
        rows = [dict(r._mapping) for r in result.fetchmany(limit)]
        truncated = len(rows) == limit
    for row in rows:
        for k, v in list(row.items()):
            if isinstance(v, (bytes, bytearray)):
                row[k] = f"<{len(v)} bytes>"
            elif not isinstance(v, (int, float, bool, str, type(None))):
                row[k] = str(v)
    return {
        "rows": rows,
        "row_count": len(rows),
        "truncated": truncated,
        "elapsed_ms": round((time.time() - started) * 1000, 1),
    }
