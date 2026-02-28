import aiosqlite
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from .config import settings


@dataclass
class Monitor:
    id: int
    user_id: int
    url: str
    label: str
    active: bool
    created_at: str


async def init_db() -> None:
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS monitors (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                url TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS seen_ads (
                monitor_id INTEGER NOT NULL,
                ad_id TEXT NOT NULL,
                first_seen TEXT NOT NULL,
                PRIMARY KEY (monitor_id, ad_id),
                FOREIGN KEY (monitor_id) REFERENCES monitors(id) ON DELETE CASCADE
            )
        """)
        await db.execute("PRAGMA foreign_keys = ON")
        await db.commit()


async def add_monitor(user_id: int, url: str, label: str) -> int:
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute("PRAGMA foreign_keys = ON")
        cursor = await db.execute(
            "INSERT INTO monitors (user_id, url, label, active, created_at) VALUES (?, ?, ?, 1, ?)",
            (user_id, url, label, datetime.now().isoformat()),
        )
        await db.commit()
        return cursor.lastrowid


async def get_monitors(user_id: int) -> list[Monitor]:
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM monitors WHERE user_id = ? ORDER BY id", (user_id,)
        ) as cursor:
            rows = await cursor.fetchall()
    return [Monitor(**dict(row)) for row in rows]


async def get_all_active_monitors() -> list[Monitor]:
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM monitors WHERE active = 1"
        ) as cursor:
            rows = await cursor.fetchall()
    return [Monitor(**dict(row)) for row in rows]


async def get_monitor(monitor_id: int, user_id: int) -> Optional[Monitor]:
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM monitors WHERE id = ? AND user_id = ?", (monitor_id, user_id)
        ) as cursor:
            row = await cursor.fetchone()
    return Monitor(**dict(row)) if row else None


async def remove_monitor(monitor_id: int, user_id: int) -> bool:
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute("PRAGMA foreign_keys = ON")
        cursor = await db.execute(
            "DELETE FROM monitors WHERE id = ? AND user_id = ?", (monitor_id, user_id)
        )
        await db.commit()
        return cursor.rowcount > 0


async def set_monitor_active(monitor_id: int, user_id: int, active: bool) -> bool:
    async with aiosqlite.connect(settings.db_path) as db:
        cursor = await db.execute(
            "UPDATE monitors SET active = ? WHERE id = ? AND user_id = ?",
            (1 if active else 0, monitor_id, user_id),
        )
        await db.commit()
        return cursor.rowcount > 0


async def get_seen_ids(monitor_id: int) -> set[str]:
    async with aiosqlite.connect(settings.db_path) as db:
        async with db.execute(
            "SELECT ad_id FROM seen_ads WHERE monitor_id = ?", (monitor_id,)
        ) as cursor:
            rows = await cursor.fetchall()
    return {row[0] for row in rows}


async def mark_seen(monitor_id: int, ad_ids: list[str]) -> None:
    if not ad_ids:
        return
    now = datetime.now().isoformat()
    async with aiosqlite.connect(settings.db_path) as db:
        await db.executemany(
            "INSERT OR IGNORE INTO seen_ads (monitor_id, ad_id, first_seen) VALUES (?, ?, ?)",
            [(monitor_id, ad_id, now) for ad_id in ad_ids],
        )
        await db.commit()
