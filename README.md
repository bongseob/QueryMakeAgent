# Query Agent (ADK) — 자연어 → SQL 에이전트

Google ADK(Agent Development Kit) + GLM(z.ai, LiteLLM 경유)로 만든 멀티 데이터베이스 쿼리 작성 에이전트.

## 구조

```
루트 에이전트 (query_agent)
 ├ 도구: list_databases / list_tables / describe_table / table_profile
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

## 데이터 외부 전송 제한

LLM에는 스키마와 집계 통계만 전송되고 실제 행 값은 전송되지 않는다.

- `sample_rows`(SELECT * 미리보기)는 제거되고 `table_profile`로 대체됐다:
  컬럼별 non-null/null 비율·distinct 수, 숫자 컬럼 min/max/avg,
  날짜 컬럼 min/max, 텍스트 컬럼 길이 min/max만 반환한다.
- 카테고리 코드(status, market 등)의 실제 값은 WHERE 절 작성에 필요하므로
  `.env`의 `QUERYAGENT_SAMPLE_VALUE_COLUMNS` 화이트리스트에 컬럼명을 나열한 경우에만
  distinct ≤ 20인 컬럼에 한해 상위 값이 노출된다.
  예: `QUERYAGENT_SAMPLE_VALUE_COLUMNS=status,market,sector,channel,brand`
- 실행 결과(`run_readonly`)는 사용자 질의에 필요한 조회 결과이며, 이는
  사용자 화면으로만 간다(세션 기록은 사내 서버에 저장).

## 웹 UI 서버 기동 (Basic Auth)

```sh
bash scripts/run_server.sh
# → http://<host>:8080/  (Basic Auth 후 web/index.html, API 동일 오리진)
```

- 외부 접점은 `scripts/auth_proxy.py`(Basic Auth 프록시, :8080)뿐이고
  adk api_server는 127.0.0.1에만 바인딩된다
- 자격증명: `.server_auth` 파일 — `user:password` 한 줄, chmod 600,
  줄을 추가하면 사용자 여러 명 가능 (재시작 불필요)
- 비밀번호 생성: `python3 -c "import secrets; print(f'researcher:{secrets.token_urlsafe(16)}')"`

## 감사 로그

- `run_readonly`/`dry_run_sql` 실행마다 `audit/audit_log.jsonl`에 기록된다:
  시각, user_id, invocation_id, 도구, DB, SQL, 결과 행 수, 소요시간, 오류
- 조회: `python3 query_agent/audit.py --tail 20` (`--user`, `--database` 필터 지원)
- 10MB 초과 시 `audit_log.jsonl.1` 로 롤링된다. 디렉터리는 git 제외
