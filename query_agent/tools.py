"""ADK 도구 — 일반 Python 함수. ADK가 시그니처·docstring으로 자동 스키마화한다."""
from __future__ import annotations

import os
import time

from sqlalchemy import inspect, text

from .audit import audit_append
from .db import _profiles, get_engine, guard_readonly, run_readonly_sql


def _audit_user(tool_context) -> str | None:
    """ToolContext.user_id — ADK가 자동 주입한다(미주입 시 None)."""
    try:
        return getattr(tool_context, "user_id", None)
    except Exception:  # noqa: BLE001
        return None


def _guard(fn):
    """도구 예외를 반환값으로 바꾼다 — 에이전트가 오류를 읽고 스스로 수정·재시도하게 한다.
    (예외를 그대로 던지면 ADK 노드가 실패로 종료됨)"""
    import functools
    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001 - 오류 메시지가 곧 에이전트의 피드백
            return {"error": f"{type(e).__name__}: {str(e)[:400]}"}
    return wrapped


@_guard
def list_databases() -> dict:
    """등록된 데이터베이스 연결 프로필과 종류를 반환한다. 항상 먼저 호출해 어느 DB를 다룰지 확인한다."""
    out = {}
    for name, url in sorted(_profiles().items()):
        kind = url.split(":", 1)[0].split("+", 1)[0]
        try:
            get_engine(name).connect().close()
            status = "ok"
        except Exception as e:  # noqa: BLE001 - 도구는 실패 사유를 에이전트에 전달
            status = f"연결 실패: {e.__class__.__name__}"
        out[name] = {"kind": kind, "status": status}
    return {"databases": out}


def _quote(engine, name: str) -> str:
    """방언별 식별자 인용 — MySQL은 백틱, 그 외는 큰따옴표."""
    return engine.dialect.identifier_preparer.quote(name)


@_guard
def list_tables(database: str) -> dict:
    """지정한 데이터베이스의 테이블 목록과 대략의 행 수를 반환한다."""
    engine = get_engine(database)
    insp = inspect(engine)
    tables = {}
    for tname in insp.get_table_names():
        try:
            with engine.connect() as conn:
                n = conn.execute(text(f"SELECT COUNT(*) FROM {_quote(engine, tname)}")).scalar()
        except Exception:  # noqa: BLE001
            n = None
        tables[tname] = {"row_estimate": n}
    return {"database": database, "tables": tables}


@_guard
def describe_table(database: str, table: str) -> dict:
    """테이블의 컬럼(이름·타입·NULL 가능·기본값), 기본 키, 인덱스를 반환한다."""
    engine = get_engine(database)
    insp = inspect(engine)
    if table not in insp.get_table_names():
        return {"error": f"테이블 '{table}'이(가) 없습니다.", "available": insp.get_table_names()}
    cols = [
        {
            "name": c["name"],
            "type": str(c["type"]),
            "nullable": c.get("nullable", True),
            "default": str(c.get("default")) if c.get("default") is not None else None,
        }
        for c in insp.get_columns(table)
    ]
    pk = insp.get_pk_constraint(table).get("constrained_columns") or []
    indexes = [
        {"name": i["name"], "columns": i.get("column_names"), "unique": bool(i.get("unique"))}
        for i in insp.get_indexes(table)
    ]
    fks = [
        {"from": fk["constrained_columns"], "to": f"{fk['referred_table']}.{fk['referred_columns']}"}
        for fk in insp.get_foreign_keys(table)
    ]
    return {"database": database, "table": table, "columns": cols, "primary_key": pk,
            "indexes": indexes, "foreign_keys": fks}


@_guard
def table_profile(database: str, table: str) -> dict:
    """테이블의 컬럼별 통계 프로파일을 반환한다. 실제 행 값은 외부로 보내지 않는다.

    컬럼마다 non-null 수·null 비율·distinct 수를 계산하고,
      - 숫자 컬럼: min / max / 평균 (집계값만)
      - 날짜성 컬럼: min / max (데이터 커버리지 확인용)
      - 텍스트 컬럼: 문자열 길이 min / max (값 자체는 제외)
    를 제공한다. 값 분포가 필요한 경우 쿼리 실행으로 확인한다.
    """
    engine = get_engine(database)
    insp = inspect(engine)
    if table not in insp.get_table_names():
        return {"error": f"테이블 '{table}'이(가) 없습니다.", "available": insp.get_table_names()}
    cols = insp.get_columns(table)
    q = _quote(engine, table)
    whitelist = {
        c.strip() for c in os.environ.get("QUERYAGENT_SAMPLE_VALUE_COLUMNS", "").split(",")
        if c.strip()
    }

    with engine.connect() as conn:
        total = conn.execute(text(f"SELECT COUNT(*) FROM {q}")).scalar()
        profile = {}
        for c in cols:
            name, ctype = c["name"], str(c["type"]).upper()
            cq = _quote(engine, name)
            stat = {
                "type": ctype,
                "non_null": conn.execute(
                    text(f"SELECT COUNT({cq}) FROM {q}")).scalar(),
                "distinct": conn.execute(
                    text(f"SELECT COUNT(DISTINCT {cq}) FROM {q}")).scalar(),
            }
            stat["null_ratio"] = round(1 - stat["non_null"] / total, 4) if total else 0.0
            is_numeric = any(t in ctype for t in ("INT", "REAL", "FLOA", "DOUB", "DEC", "NUM"))
            is_date = "DATE" in ctype or "TIME" in ctype
            if is_numeric:
                stat["min"], stat["max"], stat["avg"] = conn.execute(
                    text(f"SELECT MIN({cq}), MAX({cq}), AVG({cq}) FROM {q}")).fetchone()
                if stat["avg"] is not None:
                    stat["avg"] = round(float(stat["avg"]), 4)
            elif is_date:
                stat["min"], stat["max"] = conn.execute(
                    text(f"SELECT MIN({cq}), MAX({cq}) FROM {q}")).fetchone()
            else:
                stat["min_len"], stat["max_len"] = conn.execute(
                    text(f"SELECT MIN(LENGTH({cq})), MAX(LENGTH({cq})) FROM {q}")).fetchone()
            # 화이트리스트에 있고 카디널리티가 낮은 컬럼만 상위 값 노출 (카테고리 코드)
            if name.lower() in whitelist and stat["distinct"] and stat["distinct"] <= 20:
                vals = conn.execute(
                    text(f"SELECT {cq} v, COUNT(*) n FROM {q} WHERE {cq} IS NOT NULL"
                         f" GROUP BY {cq} ORDER BY n DESC LIMIT 20")).fetchall()
                stat["top_values"] = {str(r[0]): r[1] for r in vals}
            profile[name] = stat
    return {
        "database": database,
        "table": table,
        "total_rows": total,
        "note": "행 값 미노출 모드. WHERE 절에 쓸 카테고리 코드는 "
                "QUERYAGENT_SAMPLE_VALUE_COLUMNS 화이트리스트로만 노출된다.",
        "columns": profile,
    }


@_guard
def dry_run_sql(database: str, sql: str, tool_context=None) -> dict:
    """실행 계획(EXPLAIN)만 확인한다. 데이터를 읽지 않으므로 무거운 쿼리 검토에 안전하다."""
    sql = guard_readonly(sql)
    engine = get_engine(database)
    dialect = engine.dialect.name
    if dialect == "sqlite":
        plan_sql = f"EXPLAIN QUERY PLAN {sql}"
    elif dialect == "mysql":
        plan_sql = f"EXPLAIN FORMAT=JSON {sql}"
    else:  # postgresql 등
        plan_sql = f"EXPLAIN (FORMAT JSON) {sql}"
    started = time.time()
    with engine.connect() as conn:
        plan = [dict(r._mapping) for r in conn.execute(text(plan_sql))]
    audit_append(
        tool="dry_run_sql", database=database, sql=sql,
        elapsed_ms=round((time.time() - started) * 1000, 1),
        user_id=_audit_user(tool_context),
        invocation_id=getattr(tool_context, "invocation_id", None),
        agent_name=getattr(tool_context, "agent_name", None),
    )
    return {"database": database, "dialect": dialect, "plan": plan}


@_guard
def run_readonly(database: str, sql: str, tool_context=None) -> dict:
    """검증된 SELECT/SHOW 쿼리를 실행한다. 결과는 최대 200행. 쓰기 문법은 자동 거부된다."""
    started = time.time()
    try:
        result = run_readonly_sql(database, sql)
    except Exception as e:  # noqa: BLE001 — 실패도 감사 기록 후 재raise
        audit_append(
            tool="run_readonly", database=database, sql=sql,
            elapsed_ms=round((time.time() - started) * 1000, 1),
            user_id=_audit_user(tool_context),
            invocation_id=getattr(tool_context, "invocation_id", None),
            agent_name=getattr(tool_context, "agent_name", None),
            error=f"{type(e).__name__}: {str(e)[:200]}",
        )
        raise
    audit_append(
        tool="run_readonly", database=database, sql=sql,
        rows=result.get("row_count"),
        elapsed_ms=round((time.time() - started) * 1000, 1),
        user_id=_audit_user(tool_context),
        invocation_id=getattr(tool_context, "invocation_id", None),
        agent_name=getattr(tool_context, "agent_name", None),
    )
    return result
