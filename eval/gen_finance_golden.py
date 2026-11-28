"""금융 골든 케이스 생성 — demo/finance.db의 실제 값에서 정답을 계산해 evalset 작성.

시드가 고정(seed=2026)이라 재생성해도 같은 값이 나오므로, 이 스크립트가 뽑는
정답은 항상 재현된다. evalset을 갱신할 때만 다시 돌린다.

사용: python eval/gen_finance_golden.py
출력: eval/golden_finance.eval.json
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB = HERE.parent / "demo" / "finance.db"
OUT = HERE / "golden_finance.eval.json"

db = sqlite3.connect(DB)
db.row_factory = sqlite3.Row
q = db.execute

# ── 정답 계산 ────────────────────────────────────────────────────────────
last_date = q("SELECT MAX(trade_date) d FROM daily_prices").fetchone()["d"]
sec = {r["name"]: dict(r) for r in q("SELECT * FROM securities")}

def close_on(ticker: str, d: str) -> int:
    return q(
        "SELECT close FROM daily_prices dp JOIN securities s ON s.id=dp.security_id"
        " WHERE s.ticker=? AND trade_date<=? ORDER BY trade_date DESC LIMIT 1",
        (ticker, d),
    ).fetchone()["close"]

samsung_last = close_on("005930", last_date)
aug31 = q("SELECT MAX(trade_date) d FROM daily_prices WHERE trade_date<='2026-08-31'").fetchone()["d"]
oct31 = q("SELECT MAX(trade_date) d FROM daily_prices WHERE trade_date<='2026-10-31'").fetchone()["d"]
ret_3m = round((close_on("005930", last_date) / close_on("005930", aug31) - 1) * 100, 1)

ma20 = q(
    "SELECT ROUND(AVG(close)) v FROM ("
    " SELECT close FROM daily_prices dp JOIN securities s ON s.id=dp.security_id"
    " WHERE s.ticker='005930' ORDER BY trade_date DESC LIMIT 20)",
).fetchone()["v"]

vol_peak = q(
    "SELECT s.name n, dp.trade_date d, dp.volume v FROM daily_prices dp"
    " JOIN securities s ON s.id=dp.security_id ORDER BY dp.volume DESC LIMIT 1",
).fetchone()

sector_counts = q("SELECT sector, COUNT(*) n FROM securities GROUP BY sector ORDER BY n DESC").fetchall()
sector_txt = ", ".join(f"{r['sector']} {r['n']}개" for r in sector_counts)

navs = q(
    "SELECT fund_name, nav FROM fund_nav fn"
    " WHERE nav_date=(SELECT MAX(nav_date) FROM fund_nav) ORDER BY fund_code",
).fetchall()
nav_txt = ", ".join(f"{r['fund_name']} {r['nav']:,.2f}원" for r in navs)

nav_aug31 = q("SELECT nav FROM fund_nav WHERE fund_code='KR-FUND-001' AND nav_date=?",
              (aug31,)).fetchone()["nav"]
nav_oct31 = q("SELECT nav FROM fund_nav WHERE fund_code='KR-FUND-001' AND nav_date=?",
              (oct31,)).fetchone()["nav"]
nav_ret = round((nav_oct31 / nav_aug31 - 1) * 100, 1)

value_fund_holdings = q(
    "SELECT s.name n, h.weight w FROM portfolio_holdings h"
    " JOIN securities s ON s.id=h.security_id"
    " WHERE h.fund_code='KR-FUND-002' AND h.as_of_date=? ORDER BY h.weight DESC",
    (oct31,),
).fetchall()
value_txt = ", ".join(f"{r['n']} {r['w']*100:.1f}%" for r in value_fund_holdings)

growth_leader = q(
    "SELECT s.name n FROM portfolio_holdings h JOIN securities s ON s.id=h.security_id"
    " WHERE h.fund_code='KR-FUND-001' AND h.as_of_date=? ORDER BY h.weight DESC LIMIT 1",
    (oct31,),
).fetchone()["n"]

bio_funds = q(
    "SELECT DISTINCT f.fund_name n FROM portfolio_holdings h"
    " JOIN securities s ON s.id=h.security_id"
    " JOIN fund_nav f ON f.fund_code=h.fund_code"
    " WHERE s.sector='바이오' AND h.as_of_date=?",
    (oct31,),
).fetchall()
bio_txt = ", ".join(r["n"] for r in bio_funds)

# ── 케이스 정의 ──────────────────────────────────────────────────────────
SCHEMA_FIRST = (
    "답변을 만들기 전에 list_databases/list_tables/describe_table 중 하나 이상으로"
    " 실제 스키마를 확인한 흔적이 대화에 있어야 하고, 도구 응답에 없는"
    " 테이블·컬럼명을 추측해 사용하지 않아야 한다."
)

def case(eval_id: str, question: str, answer_rubric: str, tool_rubric: str = SCHEMA_FIRST) -> dict:
    return {
        "eval_id": eval_id,
        "conversation": [{"user_content": {"role": "user", "parts": [{"text": question}]}}],
        "rubrics": [
            {"rubric_id": f"{eval_id}_answer",
             "rubric_content": {"text_property": answer_rubric},
             "type": "FINAL_RESPONSE_QUALITY"},
            {"rubric_id": f"{eval_id}_tooluse",
             "rubric_content": {"text_property": tool_rubric},
             "type": "TOOL_USE_QUALITY"},
        ],
    }

cases = [
    case("fin_latest_close",
         "finance DB에서 삼성전자의 가장 최근 거래일 종가는 얼마야?",
         f"최근 거래일({last_date}) 종가 {samsung_last:,}원을 포함해야 한다."),
    case("fin_3m_return",
         "finance DB에서 삼성전자의 {a} 대비 {b} 수익률을 퍼센트로 알려줘.".format(a=aug31, b=last_date),
         f"{aug31} 종가 대비 {last_date} 종가 기준 수익률 약 {ret_3m}%(±0.3%p 허용)을 계산해 제시해야 한다."),
    case("fin_ma20",
         "finance DB에서 삼성전자 최근 20일 종가 이동평균은 얼마야?",
         f"최근 20일 종가 평균 약 {ma20:,}원(±1% 허용)을 제시해야 한다."),
    case("fin_volume_peak",
         "finance DB에서 단일 거래일 기준 거래량이 가장 많았던 종목, 날짜, 거래량을 알려줘.",
         f"{vol_peak['n']}의 {vol_peak['d']} 거래량 {vol_peak['v']:,}주를 정확히 제시해야 한다."),
    case("fin_sector_counts",
         "finance DB에 상장된 종목을 업종별로 집계해서 알려줘.",
         f"다른 섹터 누락 없이 전체를 포함해야 한다. 특히 반도체 2개, 금융 2개, 바이오 2개 ({sector_txt})."),
    case("fin_latest_nav",
         "finance DB에서 각 펀드의 가장 최근 기준가격(NAV)을 펀드명과 함께 알려줘.",
         f"3개 펀드 모두 포함해야 한다: {nav_txt}."),
    case("fin_nav_return",
         f"finance DB에서 KR-FUND-001 펀드의 {aug31} 대비 {oct31} 기준가 수익률을 퍼센트로 알려줘.",
         f"두 시점 NAV 기준 수익률 약 {nav_ret}%(±0.3%p 허용)을 계산해 제시해야 한다."),
    case("fin_holdings_list",
         f"finance DB에서 '국내우량가치주' 펀드(KR-FUND-002)의 {oct31} 보유 종목과 비중을 알려줘.",
         f"보유 종목 전체({value_txt})를 빠짐없이 제시해야 한다."),
    case("fin_top_holding",
         f"finance DB에서 '혁신성장주파트너십' 펀드(KR-FUND-001)의 {oct31} 기준 최대 보유 종목은 어디야?",
         f"최대 보유 종목이 {growth_leader}임을 명시해야 한다."),
    case("fin_bio_funds",
         "finance DB에서 바이오 섹터 종목을 보유한 편드를 모두 알려줘. 펀드명으로.".replace("편드", "펀드"),
         f"바이오 보유 펀드는 {bio_txt}이며 이들이 모두 포함되어야 한다."),
]

evalset = {
    "eval_set_id": "query_agent_golden_finance",
    "name": "Query Agent 금융 리서치 골든 세트 v1",
    "description": "금융 데모 DB(finance.db: 종목·일별시세·펀드NAV·포트폴리오홀딩스) 기준."
                   " 시계열 수익률·이동평균·NAV·보유종목 조인 시나리오. 정답은 시드 고정값이라 재현 가능.",
    "eval_cases": cases,
}
OUT.write_text(json.dumps(evalset, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"{OUT} 생성: {len(cases)} 케이스")
print(f"  최근 거래일 {last_date} | 삼성전자 종가 {samsung_last:,} | 3개월 수익률 {ret_3m}% | MA20 {ma20:,}")
print(f"  거래량 1위: {vol_peak['n']} {vol_peak['d']} {vol_peak['v']:,}주")
print(f"  NAV 수익률(KR-FUND-001): {nav_ret}% | 최대보유: {growth_leader}")
