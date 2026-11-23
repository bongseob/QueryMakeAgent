"""데모 DB 시드 — SQLite 2종 (karaoke: 노래방 곡목록 축소판 / shop: 매출 데이터)."""
from __future__ import annotations

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
random.seed(42)


def seed_karaoke() -> None:
    db = sqlite3.connect(HERE / "karaoke.db")
    db.executescript(
        """
        DROP TABLE IF EXISTS karaoke_songs;
        CREATE TABLE karaoke_songs (
            id INTEGER PRIMARY KEY,
            brand TEXT NOT NULL,            -- TJ / KY
            song_number TEXT NOT NULL,
            title TEXT NOT NULL,
            artist TEXT NOT NULL DEFAULT '',
            youtube_video_id TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX idx_brand_number ON karaoke_songs(brand, song_number);
        CREATE INDEX idx_title ON karaoke_songs(title);

        DROP TABLE IF EXISTS reservations;
        CREATE TABLE reservations (
            id INTEGER PRIMARY KEY,
            song_id INTEGER NOT NULL REFERENCES karaoke_songs(id),
            reserved_by TEXT NOT NULL,       -- 예약자 닉네임
            reserved_at TEXT DEFAULT CURRENT_TIMESTAMP,
            status TEXT DEFAULT 'waiting'    -- waiting / sung / cancelled
        );
        """
    )
    titles = [
        ("사랑은 늘 도망가", "임영웅"), ("헤어지자 말해요", "박재정"), ("칼라소바", "싸이"),
        ("봄날", "방탄소년단"), ("아로하", "조관우"), ("선물", "멜로망스"), ("좋니", "안녕하신가요"),
        ("비가 오는 날엔", "비스트"), ("첫 눈처럼 너에게 가겠다", "에일리"), ("그대라는 시", "태연"),
        ("바람이나 좀 쐐", "김필"), ("나에게로 떠나는 여행", "어반자카파"), ("판타지오", "10cm"),
        ("어떻게 이별까지 사랑하겠어", "AKMU"), ("노래방에서", "장범준"), ("사랑인가 봐", "멜로망스"),
        ("모든 날, 모든 순간", "폴킴"), ("시간을 달려서", "여자친구"), ("가을아침", "김광석"),
        ("화장을 하고", "김태연"),
    ]
    brands = ["TJ", "KY"]
    songs = []
    for i, (title, artist) in enumerate(titles * 6, 1):  # 120곡
        brand = brands[i % 2]
        songs.append((brand, str(1000 + i * 7), title, artist,
                      f"vid{i:011d}" if i % 3 else None))
    db.executemany("INSERT INTO karaoke_songs(brand, song_number, title, artist, youtube_video_id) VALUES (?,?,?,?,?)", songs)

    nicknames = ["봉", "정아", "민수", "수지", "강호", "유나", "태호", "지은"]
    statuses = ["waiting"] * 2 + ["sung"] * 6 + ["cancelled"]
    base = date(2026, 11, 1)
    for day in range(20):
        for _ in range(random.randint(3, 9)):
            song = random.randint(1, len(songs))
            db.execute(
                "INSERT INTO reservations(song_id, reserved_by, reserved_at, status) VALUES (?,?,?,?)",
                (song, random.choice(nicknames), (base + timedelta(days=day)).isoformat() + f" {random.randint(18,23):02d}:{random.randint(0,59):02d}:00",
                 random.choice(statuses)),
            )
    db.commit()
    db.close()


def seed_shop() -> None:
    db = sqlite3.connect(HERE / "shop.db")
    db.executescript(
        """
        DROP TABLE IF EXISTS customers;
        DROP TABLE IF EXISTS products;
        DROP TABLE IF EXISTS orders;
        DROP TABLE IF EXISTS order_items;

        CREATE TABLE customers (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, city TEXT, joined_at TEXT
        );
        CREATE TABLE products (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT, price INTEGER
        );
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL REFERENCES customers(id),
            ordered_at TEXT NOT NULL,
            channel TEXT DEFAULT 'web'        -- web / app / store
        );
        CREATE TABLE order_items (
            id INTEGER PRIMARY KEY,
            order_id INTEGER NOT NULL REFERENCES orders(id),
            product_id INTEGER NOT NULL REFERENCES products(id),
            quantity INTEGER NOT NULL DEFAULT 1
        );
        """
    )
    cities = ["서울", "부산", "대구", "인천", "광주", "대전", "순천", "울산"]
    customers = [(f"고객{i:03d}", cities[i % len(cities)], f"2025-{1 + i % 12:02d}-{1 + i % 28:02d}") for i in range(1, 61)]
    db.executemany("INSERT INTO customers(name, city, joined_at) VALUES (?,?,?)", customers)

    products = [
        ("기타 줄 (낱개)", "악세서리", 3000), ("카포", "악세서리", 15000), ("기타 스탠드", "악세서리", 28000),
        ("클래식 기타", "악기", 450000), ("전동 기타", "악기", 1200000), ("우쿨렐레", "악기", 90000),
        ("튜너", "악세서리", 12000), ("피크 세트", "악세서리", 5000), ("악보대", "가구", 18000),
        ("이어폰", "음향", 35000), ("스피커", "음향", 89000), ("오디오 인터페이스", "음향", 250000),
    ]
    db.executemany("INSERT INTO products(name, category, price) VALUES (?,?,?)", products)

    channels = ["web", "app", "store"]
    base = date(2026, 1, 1)
    order_id = 0
    for day in range(300):
        for _ in range(random.randint(0, 4)):
            order_id += 1
            db.execute(
                "INSERT INTO orders(customer_id, ordered_at, channel) VALUES (?,?,?)",
                (random.randint(1, 60), (base + timedelta(days=day)).isoformat(), random.choice(channels)),
            )
            for _ in range(random.randint(1, 4)):
                db.execute(
                    "INSERT INTO order_items(order_id, product_id, quantity) VALUES (?,?,?)",
                    (order_id, random.randint(1, len(products)), random.randint(1, 3)),
                )
    db.commit()
    db.close()


if __name__ == "__main__":
    seed_karaoke()
    seed_shop()
    print("demo/karaoke.db, demo/shop.db 생성 완료")
