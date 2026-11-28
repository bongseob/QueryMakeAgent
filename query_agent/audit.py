"""쿼리 감사 로그 — 누가 언제 어떤 SQL을 실행했는지 JSONL로 기록.

도구(run_readonly, dry_run_sql)가 실행 시점마다 audit_append()를 호출한다.
파일: <repo>/audit/audit_log.jsonl (git 제외). 10MB 초과 시 audit_log.jsonl.1 로 롤링.

조회: python -m query_agent.audit --tail 20
"""
from __future__ import annotations

import argparse
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

_AUDIT_DIR = Path(__file__).resolve().parent.parent / "audit"
_AUDIT_FILE = _AUDIT_DIR / "audit_log.jsonl"
_MAX_BYTES = 10 * 1024 * 1024
_LOCK = threading.Lock()

SQL_MAX_CHARS = 2000


def audit_append(
    tool: str,
    database: str,
    sql: str = "",
    rows: int | None = None,
    elapsed_ms: float | None = None,
    user_id: str | None = None,
    invocation_id: str | None = None,
    agent_name: str | None = None,
    error: str | None = None,
) -> None:
    """감사 레코드 1건을 추가한다. 로깅 실패가 도구 동작을 막지 않게 한다."""
    try:
        record = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "user_id": user_id,
            "invocation_id": invocation_id,
            "agent": agent_name,
            "tool": tool,
            "database": database,
            "sql": (sql or "")[:SQL_MAX_CHARS],
            "rows": rows,
            "elapsed_ms": elapsed_ms,
            "error": error,
        }
        _AUDIT_DIR.mkdir(parents=True, exist_ok=True)
        with _LOCK:
            _rotate_if_needed()
            with _AUDIT_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 — 감사 실패가 에이전트를 막으면 안 된다
        pass


def _rotate_if_needed() -> None:
    if _AUDIT_FILE.exists() and _AUDIT_FILE.stat().st_size > _MAX_BYTES:
        rotated = _AUDIT_FILE.with_suffix(".jsonl.1")
        rotated.unlink(missing_ok=True)
        _AUDIT_FILE.rename(rotated)


def _main() -> None:
    ap = argparse.ArgumentParser(description="감사 로그 조회")
    ap.add_argument("--tail", type=int, default=20, help="마지막 N건")
    ap.add_argument("--user", type=str, default=None, help="특정 user_id만")
    ap.add_argument("--database", type=str, default=None, help="특정 DB만")
    args = ap.parse_args()

    if not _AUDIT_FILE.exists():
        print(f"감사 로그가 없습니다: {_AUDIT_FILE}")
        return
    lines = _AUDIT_FILE.read_text(encoding="utf-8").splitlines()
    records = [json.loads(l) for l in lines[-args.tail * 4:] if l.strip()]
    if args.user:
        records = [r for r in records if r.get("user_id") == args.user]
    if args.database:
        records = [r for r in records if r.get("database") == args.database]
    for r in records[-args.tail:]:
        user = r.get("user_id") or "-"
        sql = (r.get("sql") or "").replace("\n", " ")[:80]
        err = f" ERROR={r['error'][:60]}" if r.get("error") else ""
        print(f"{r['ts']}  user={user:<10} inv={str(r.get('invocation_id'))[:12]:<12} "
              f"{r['tool']:<11} {r['database']:<10} rows={r.get('rows')}  {sql}{err}")


if __name__ == "__main__":
    _main()
