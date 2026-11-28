# Query Agent (ADK) — 자연어 → SQL 에이전트

Google ADK(Agent Development Kit) + GLM(z.ai, LiteLLM 경유)로 만든 멀티 데이터베이스 쿼리 작성 에이전트.

## 구조

```
루트 에이전트 (query_agent)
 ├ 도구: list_databases / list_tables / describe_table / sample_rows
 ├ 도구: dry_run_sql   (EXPLAIN — 실행 계획만)
 ├ 도구: run_readonly  (SELECT/SHOW만 허용, 자동 타임아웃·행 제한)
 └ 서브 에이전트: validator (위험 문법 검토 · 결과 요약)
```

- **지원 DB**: SQLite / MySQL / PostgreSQL (SQLAlchemy로 통합, 접속은 `.env`의 `DB_*` 항목)
- **모델**: GLM (OpenAI 호환 엔드포인트 → LiteLLM → ADK)
- **안전장치**: 읽기 전용 강제(SET TRANSACTION READ ONLY + 문법 화이트리스트), DDL/DML 차단, 행 제한

## 실행

```sh
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# 데모 DB 생성 (SQLite 2종: karaoke / shop)
python demo/seed_demo.py

# CLI 대화
adk run query_agent

# 웹 UI (ADK 개발 UI)
adk web

# 커스텀 웹 챗 (정적 페이지 + API 서버)
adk api_server --allow_origins=http://localhost:8000   # 후에 web/index.html 참조
```

## 환경 변수

`/opt/data/.env`의 `GLM_API_KEY`, `GLM_BASE_URL`을 자동으로 읽습니다(없으면 프로젝트 `.env` 사용).

```dotenv
# .env (선택 — 프로젝트 로컬 오버라이드)
GLM_MODEL=glm-4.6
DB_KARAOKE=sqlite:///demo/karaoke.db
DB_SHOP=sqlite:///demo/shop.db
# DB_MYSQL=mysql+pymysql://user:pass@127.0.0.1:3307/tj_karaoke
# DB_PG=postgresql+psycopg://user:pass@127.0.0.1:5432/mydb
```

## 도구 목록 (ADK가 자동 스키마화)

| 도구 | 역할 |
|---|---|
| `list_databases()` | 등록된 연결 프로필 목록 |
| `list_tables(db)` | 테이블 목록 + 행 수 |
| `describe_table(db, table)` | 컬럼·타입·PK·인덱스 |
| `sample_rows(db, table, n)` | 안전한 미리보기 (기본 5행) |
| `dry_run_sql(db, sql)` | EXPLAIN 실행 계획만 확인 |
| `run_readonly(db, sql)` | SELECT/SHOW만 실행, 200행 제한 |

## 평가 (eval)

```sh
bash eval/run_eval.sh                          # golden_v1 전체 (14케이스)
bash eval/run_eval.sh eval/golden_smoke.eval.json   # judge 동작 확인용 1케이스
```

- **judge**: `eval-judge/openai/glm-4.6` (query_agent/judge.py 래퍼가 GLM의
  자유 서술+중복 Verdict 출력을 정식 채점 블록으로 재조립)
- **DB 고정**: evalset은 데모 SQLite(demo/*.db) 기준이라 `run_eval.sh`가
  `DB_KARAOKE`를 빈 값으로 강제한다 — 실서비스 MySQL이 .env에 있어도 무관
- 결과는 `query_agent/.adk/eval_history/` 에 기록된다(git 제외)

### 금융 데모 DB (내부 리서치 도구 시나리오)

```sh
python demo/seed_finance.py    # demo/finance.db 생성 (종목15·시세1950·NAV390·보유39행)
bash eval/run_eval.sh eval/golden_finance.eval.json   # 금융 골든 10케이스
```

- `finance` 프로필은 demo/finance.db가 있으면 자동 등록된다 (db.py)
- 정답은 시드 고정(seed=2026)값이라 `eval/gen_finance_golden.py`로 evalset 재생성 시 항상 재현됨
