#!/usr/bin/env bash
# Query Agent evalset 실행 스크립트.
#
# golden_v1 evalset은 데모 DB(demo/karaoke.db + demo/shop.db, SQLite) 기준으로
# 작성되어 있다(reservations 테이블 등). DB_KARAOKE 를 빈 값으로 두면 db.py가
# .env 로딩을 건너뛰고 데모 SQLite 로 폴백하므로, 실서비스 MySQL(tj_karaoke)이
# 등록되어 있어도 eval은 항상 데모 DB 기준으로 돈다.
#
# 사용: bash eval/run_eval.sh [evalset 파일 또는 eval_set_id] (기본: eval/golden_v1.eval.json)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"
cd "$ROOT"
source venv/bin/activate
export DB_KARAOKE=""   # 데모 karaoke SQLite 강제 (실서비스 MySQL 가림)
export DB_SHOP="${DB_SHOP:-}"
adk eval query_agent "${1:-eval/golden_v1.eval.json}" --config_file_path eval/eval_config.json
