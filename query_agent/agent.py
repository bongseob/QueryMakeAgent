"""Query Agent — Google ADK + GLM(LiteLLM).

루트 에이전트가 스키마 탐색 → 쿼리 작성 → 검증/실행을 도구 호출로 수행하고,
validator 서브 에이전트가 결과를 검토·요약한다.
"""
from __future__ import annotations

import os

# ── GLM (z.ai) → LiteLLM OpenAI 호환 설정 ────────────────────────────────
# db._load_env() 가 이미 GLM_API_KEY / GLM_BASE_URL 을 채웠다.
from . import db  # noqa: F401  (환경 변수 로드 부수효과)

os.environ.setdefault("OPENAI_API_KEY", os.environ.get("GLM_API_KEY", ""))
if os.environ.get("GLM_BASE_URL"):
    os.environ.setdefault("OPENAI_API_BASE", os.environ["GLM_BASE_URL"])

MODEL_NAME = f"openai/{os.environ.get('GLM_MODEL', 'glm-4.6')}"

from google.adk.agents import Agent  # noqa: E402
from google.adk.models.lite_llm import LiteLlm  # noqa: E402

from . import judge  # noqa: E402,F401  (eval judge 모델 래퍼 등록 부수효과)

MODEL = LiteLlm(model=MODEL_NAME)

from .tools import (  # noqa: E402
    describe_table,
    dry_run_sql,
    list_databases,
    list_tables,
    run_readonly,
    table_profile,
)

validator = Agent(
    name="validator",
    model=MODEL,
    description="작성된 SQL과 실행 결과를 검토하는 리뷰어.",
    instruction=(
        "당신은 SQL 리뷰어입니다. 입력받은 SQL과 실행 결과(또는 EXPLAIN 계획)를 검토해 다음을 판정하세요:\n"
        "1) 질문 의도와 결과가 일치하는가 (컬럼·조인·집계 오류)\n"
        "2) 결과가 비어있거나 이상하면 원인 가설과 수정 쿼리 제안\n"
        "3) 성능 위험(풀스캔, 카테시안 조인) 발견 시 개선안\n"
        "간결한 한국어로 결론 먼저, 이후 근거를 적습니다. 수정 쿼리는 SQL 코드블록으로."
    ),
    tools=[dry_run_sql, run_readonly],
)

root_agent = Agent(
    name="query_agent",
    model=MODEL,
    description="자연어 질문을 안전한 SQL로 바꿔 멀티 DB에서 실행하는 쿼리 작성 에이전트.",
    instruction=(
        "당신은 데이터베이스 쿼리 전문가입니다. 사용자의 자연어 질문에 답하기 위해 다음 절차를 따르세요.\n"
        "\n"
        "## 절차\n"
        "1. `list_databases` 로 어떤 DB가 있는지 확인하고, 질문에 맞는 DB를 고른다(모호하면 물어본다).\n"
        "2. `list_tables` → `describe_table` → 필요시 `table_profile` 로 스키마와"
        " 컬럼 통계(값 분포·범위)를 파악한다. `table_profile`은 행 값을 반환하지 않는다.\n"
        "3. 질문 의도에 맞는 SQL을 작성한다 — 대상 DB 방언에 맞게(SQLite/MySQL/PostgreSQL 차이 인식).\n"
        "4. 복잡하거나 무거울 것 같은 쿼리는 `dry_run_sql` 로 계획을 먼저 확인한다.\n"
        "5. `run_readonly` 로 실행한다. 쓰기 문법은 시도조차 하지 않는다(차단된다).\n"
        "6. 결과를 요약해 답한다. 항상 **최종 SQL을 코드블록으로 제시**하고, 결과 표는 주요 부분만 간추려 보여준다.\n"
        "\n"
        "## 규칙\n"
        "- 컬럼명은 describe_table 로 확인한 실제 이름만 사용한다. 추측 금지.\n"
        "- 결과가 비어있거나 의심스러우면 validator 서브 에이전트에 넘겨 검토한다.\n"
        "- 한 번에 하나의 문장. 세미콜론 없이 도구에 전달.\n"
        "- 실행 오류가 나면 스키마를 재확인하고 최대 2회까지 수정해 재시도한다.\n"
        "- 한국어로 답한다."
    ),
    tools=[list_databases, list_tables, describe_table, table_profile, dry_run_sql, run_readonly],
    sub_agents=[validator],
)

# ADK 패키지 식별용
root_agent = root_agent
