"""금융 데모 DB 시드 — SQLite 1종 (finance: 종목·일별시세·펀드NAV·포트폴리오홀딩스).

내부 리서치 도구 시나리오 검증용. 가격은 seed 고정 랜덤워크라 재생성 시
항상 동일한 값이 나오고, 골든 케이스 정답도 재현 가능하다.
"""
from __future__ import annotations

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
random.seed(2026)

# 종목: (ticker, name, market, sector, 기준가격)
SECURITIES = [
    ("005930", "삼성전자", "KOSPI", "반도체", 75000),
    ("000660", "SK하이닉스", "KOSPI", "반도체", 130000),
    ("035420", "NAVER", "KOSPI", "인터넷", 180000),
    ("035720", "카카오", "KOSPI", "인터넷", 40000),
    ("005380", "현대차", "KOSPI", "자동차", 250000),
    ("000270", "기아", "KOSPI", "자동차", 110000),
    ("068270", "셀트리온", "KOSPI", "바이오", 180000),
    ("326190", "삼성바이오로직스", "KOSPI", "바이오", 900000),
    ("051910", "LG화학", "KOSPI", "화학", 350000),
    ("005490", "POSCO홀딩스", "KOSPI", "철강", 500000),
    ("105560", "KB금융", "KOSPI", "금융", 60000),
    ("055550", "신한지주", "KOSPI", "금융", 50000),
    ("251270", "넷마블", "KOSDAQ", "게임", 30000),
    ("066570", "LG전자", "KOSPI", "전자", 100000),
    ("017670", "SK텔레콤", "KOSPI", "통신", 55000),
]

FUNDS = [
    ("KR-FUND-001", "혁신성장주파트너십"),
    ("KR-FUND-002", "국내우량가치주"),
    ("KR-FUND-003", "바이오헬스케어"),
]

# 펀드별 보유 종목 (ticker 목록) — 비중은 시드 계산으로 결정
FUND_HOLDINGS = {
    "KR-FUND-001": ["005930", "000660", "035420", "251270"],
    "KR-FUND-002": ["005930", "005380", "105560", "055550", "017670"],
    "KR-FUND-003": ["068270", "326190", "005930", "051910"],
}


def business_days(start: date, end: date) -> list[date]:
    days, cur = [], start
    while cur <= end:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def seed_finance() -> None:
    db = sqlite3.connect(HERE / "finance.db")
    db.executescript(
        """
        DROP TABLE IF EXISTS securities;
        DROP TABLE IF EXISTS daily_prices;
        DROP TABLE IF EXISTS fund_nav;
        DROP TABLE IF EXISTS portfolio_holdings;

        CREATE TABLE securities (
            id INTEGER PRIMARY KEY,
            ticker TEXT NOT NULL UNIQUE,     -- 6자리 종목코드
            name TEXT NOT NULL,              -- 종목명
            market TEXT NOT NULL,            -- KOSPI / KOSDAQ
            sector TEXT NOT NULL             -- 업종
        );
        CREATE INDEX idx_sec_ticker ON securities(ticker);
        CREATE INDEX idx_sec_sector ON securities(sector);

        CREATE TABLE daily_prices (
            id INTEGER PRIMARY KEY,
            security_id INTEGER NOT NULL REFERENCES securities(id),
            trade_date TEXT NOT NULL,        -- YYYY-MM-DD
            open INTEGER NOT NULL,
            high INTEGER NOT NULL,
            low INTEGER NOT NULL,
            close INTEGER NOT NULL,
            volume INTEGER NOT NULL
        );
        CREATE INDEX idx_price_sec_date ON daily_prices(security_id, trade_date);

        CREATE TABLE fund_nav (
            id INTEGER PRIMARY KEY,
            fund_code TEXT NOT NULL,         -- KR-FUND-xxx
            fund_name TEXT NOT NULL,
            nav_date TEXT NOT NULL,
            nav REAL NOT NULL,               -- 1좌당 기준가격
            aum INTEGER NOT NULL             -- 운용자산 (원)
        );
        CREATE INDEX idx_nav_fund_date ON fund_nav(fund_code, nav_date);

        CREATE TABLE portfolio_holdings (
            id INTEGER PRIMARY KEY,
            fund_code TEXT NOT NULL,
            security_id INTEGER NOT NULL REFERENCES securities(id),
            as_of_date TEXT NOT NULL,        -- 월말 스냅샷
            quantity INTEGER NOT NULL,
            market_value INTEGER NOT NULL,
            weight REAL NOT NULL             -- 0~1, 펀드 내 비중
        );
        CREATE INDEX idx_hold_fund_date ON portfolio_holdings(fund_code, as_of_date);
        """
    )

    db.executemany(
        "INSERT INTO securities(ticker, name, market, sector) VALUES (?,?,?,?)",
        [(t, n, m, s) for t, n, m, s, _ in SECURITIES],
    )

    # 일별 시세: 2026-06-01 ~ 2026-11-27 영업일, 지수 랜덤워크
    days = business_days(date(2026, 6, 1), date(2026, 11, 27))
    rows = []
    base_close: dict[str, int] = {}
    for sid, (ticker, _, _, _, base) in enumerate(SECURITIES, start=1):
        close = float(base)
        for d in days:
            o = close * (1 + random.uniform(-0.008, 0.008))
            c = o * (1 + random.uniform(-0.015, 0.015))
            hi = max(o, c) * (1 + random.uniform(0, 0.01))
            lo = min(o, c) * (1 - random.uniform(0, 0.01))
            vol = int(random.uniform(100_000, 800_000))
            if ticker == "000660" and d == date(2026, 9, 15):
                vol = 5_000_000  # 호재 뉴스 급증 거래일 (골든 케이스용)
            rows.append((sid, d.isoformat(), int(o), int(hi), int(lo), int(c), vol))
            close = c
        base_close[ticker] = int(close)
    db.executemany(
        "INSERT INTO daily_prices(security_id, trade_date, open, high, low, close, volume)"
        " VALUES (?,?,?,?,?,?,?)", rows,
    )

    # 종목명 → id
    sec_id = {t: i for i, (t, *_ ) in enumerate(SECURITIES, start=1)}
    close_of = {}  # (ticker, date) → close
    for sid, d, _o, _h, _l, c, _v in [(r[0], r[1], r[2], r[3], r[4], r[5], r[6]) for r in rows]:
        close_of[(SECURITIES[sid - 1][0], date.fromisoformat(d))] = c

    # 펀드 NAV: 기준가 1,000,000원에서 시작, 종목 평균 수익률 연동 랜덤워크
    month_end_targets = [date(2026, 8, 31), date(2026, 9, 30), date(2026, 10, 30)]
    month_ends = [max(d for d in days if d <= t) for t in month_end_targets]
    nav_rows, nav_at = [], {}
    for code, name in FUNDS:
        nav = 1_000_000.0
        for d in days:
            nav *= 1 + random.uniform(-0.012, 0.012)
            nav_rows.append((code, name, d.isoformat(), round(nav, 2), int(nav * 1_234_567_890)))
            if d in month_ends:
                nav_at[(code, d)] = round(nav, 2)
    db.executemany(
        "INSERT INTO fund_nav(fund_code, fund_name, nav_date, nav, aum) VALUES (?,?,?,?,?)",
        nav_rows,
    )

    # 포트폴리오 월말 스냅샷: 비중 = 시가값/펀드 합계
    hold_rows, weight_at = [], {}
    for code, name in FUNDS:
        tickers = FUND_HOLDINGS[code]
        # 펀드별 리더 종목 1개에 랜덤 초과비중 (골든 케이스 정답 확정용)
        raw = [random.uniform(0.8, 1.2) for _ in tickers]
        leader = random.randrange(len(tickers))
        raw[leader] *= 1.8
        total = sum(raw)
        shares = {t: round(10_000_000_000 * raw[i] / total / base_close[t]) for i, t in enumerate(tickers)}
        for d in month_ends:
            mv = {t: shares[t] * close_of[(t, d)] for t in tickers}
            tot = sum(mv.values())
            for t in tickers:
                hold_rows.append((code, sec_id[t], d.isoformat(), shares[t], mv[t], round(mv[t] / tot, 4)))
            weight_at[(code, d)] = {
                t: round(mv[t] / tot, 4) for t in tickers
            }
    db.executemany(
        "INSERT INTO portfolio_holdings(fund_code, security_id, as_of_date, quantity,"
        " market_value, weight) VALUES (?,?,?,?,?,?)", hold_rows,
    )

    db.commit()
    db.close()
    print(f"demo/finance.db 생성 완료: 종목 {len(SECURITIES)}, 시세 {len(rows)}행,"
          f" NAV {len(nav_rows)}행, 보유 {len(hold_rows)}행")


if __name__ == "__main__":
    seed_finance()
