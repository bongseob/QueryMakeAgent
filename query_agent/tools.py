"""ADK 도구 — 일반 Python 함수. ADK가 시그니처·docstring으로 자동 스키마화한다."""
from __future__ import annotations

from sqlalchemy import inspect, text

from .db import _profiles, get_engine, guard_readonly, run_readonly_sql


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
def sample_rows(database: str, table: str, rows: int = 5) -> dict:
    """테이블의 실제 데이터를 최대 20행까지 미리 본다. 값 분포 파악용."""
    rows = max(1, min(20, int(rows)))
    engine = get_engine(database)
    return run_readonly_sql(database, f"SELECT * FROM {_quote(engine, table)} LIMIT {rows}")


@_guard
def dry_run_sql(database: str, sql: str) -> dict:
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
    with engine.connect() as conn:
        plan = [dict(r._mapping) for r in conn.execute(text(plan_sql))]
    return {"database": database, "dialect": dialect, "plan": plan}


@_guard
def run_readonly(database: str, sql: str) -> dict:
    """검증된 SELECT/SHOW 쿼리를 실행한다. 결과는 최대 200행. 쓰기 문법은 자동 거부된다."""
    return run_readonly_sql(database, sql)
