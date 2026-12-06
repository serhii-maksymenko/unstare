"""Lightweight SQLite hourly aggregate repository (privacy-first: counters only)."""

from __future__ import annotations

import os
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from unstare.domain.models import DailySummary, HourlyStat


def default_stats_db_path() -> Path:
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base / "unstare" / "stats.db"


def floor_to_hour_epoch(unix_timestamp: float) -> int:
    return (int(unix_timestamp) // 3600) * 3600


class StatsRepository:
    """Stores hourly aggregate counters in a local SQLite database."""

    SCHEMA_VERSION = 1

    def __init__(self, path: Path | str | None = None) -> None:
        if path == ":memory:":
            self._path: Path | None = None
            self._conn = sqlite3.connect(":memory:", check_same_thread=False)
        else:
            resolved = Path(path) if path is not None else default_stats_db_path()
            resolved.parent.mkdir(parents=True, exist_ok=True)
            self._path = resolved
            self._conn = sqlite3.connect(str(resolved), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA wal_autocheckpoint=100;")
        self._conn.execute("PRAGMA synchronous=NORMAL;")
        self._init_schema()

    def _init_schema(self) -> None:
        cur = self._conn.cursor()
        cur.execute("PRAGMA user_version;")
        version = int(cur.fetchone()[0])
        if version < 1:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS hourly_stats (
                    hour_epoch INTEGER PRIMARY KEY,
                    blinks INTEGER NOT NULL DEFAULT 0,
                    active_seconds INTEGER NOT NULL DEFAULT 0,
                    reminders_shown INTEGER NOT NULL DEFAULT 0,
                    reminders_blink_dismissed INTEGER NOT NULL DEFAULT 0,
                    breaks_completed INTEGER NOT NULL DEFAULT 0,
                    breaks_skipped INTEGER NOT NULL DEFAULT 0
                );
                """
            )
            cur.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION};")
            self._conn.commit()

    def close(self) -> None:
        if self._path is not None:
            self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        self._conn.close()

    def record_delta(
        self,
        unix_timestamp: float,
        *,
        blinks: int = 0,
        active_seconds: int = 0,
        reminders_shown: int = 0,
        reminders_blink_dismissed: int = 0,
        breaks_completed: int = 0,
        breaks_skipped: int = 0,
    ) -> None:
        if (
            blinks == 0
            and active_seconds == 0
            and reminders_shown == 0
            and reminders_blink_dismissed == 0
            and breaks_completed == 0
            and breaks_skipped == 0
        ):
            return
        hour_epoch = floor_to_hour_epoch(unix_timestamp)
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO hourly_stats (
                    hour_epoch,
                    blinks,
                    active_seconds,
                    reminders_shown,
                    reminders_blink_dismissed,
                    breaks_completed,
                    breaks_skipped
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(hour_epoch) DO UPDATE SET
                    blinks = blinks + excluded.blinks,
                    active_seconds = active_seconds + excluded.active_seconds,
                    reminders_shown = reminders_shown + excluded.reminders_shown,
                    reminders_blink_dismissed =
                        reminders_blink_dismissed + excluded.reminders_blink_dismissed,
                    breaks_completed = breaks_completed + excluded.breaks_completed,
                    breaks_skipped = breaks_skipped + excluded.breaks_skipped;
                """,
                (
                    hour_epoch,
                    blinks,
                    active_seconds,
                    reminders_shown,
                    reminders_blink_dismissed,
                    breaks_completed,
                    breaks_skipped,
                ),
            )

    def get_recent_hours(self, now_unix: float, hours: int = 24) -> list[HourlyStat]:
        cutoff = floor_to_hour_epoch(now_unix) - max(1, hours - 1) * 3600
        rows = self._conn.execute(
            """
            SELECT
                hour_epoch,
                blinks,
                active_seconds,
                reminders_shown,
                reminders_blink_dismissed,
                breaks_completed,
                breaks_skipped
            FROM hourly_stats
            WHERE hour_epoch >= ?
            ORDER BY hour_epoch ASC;
            """,
            (cutoff,),
        ).fetchall()
        return [HourlyStat(*row) for row in rows]

    def get_daily_summaries(self, now_unix: float, days: int = 7) -> list[DailySummary]:
        cutoff = floor_to_hour_epoch(now_unix) - max(1, days) * 86400
        rows = self._conn.execute(
            """
            SELECT
                hour_epoch,
                blinks,
                active_seconds,
                reminders_shown,
                reminders_blink_dismissed,
                breaks_completed,
                breaks_skipped
            FROM hourly_stats
            WHERE hour_epoch >= ?
            ORDER BY hour_epoch ASC;
            """,
            (cutoff,),
        ).fetchall()

        buckets: dict[str, list[int]] = {}
        for row in rows:
            day_str = datetime.fromtimestamp(int(row[0]), tz=UTC).astimezone().strftime("%Y-%m-%d")
            acc = buckets.setdefault(day_str, [0, 0, 0, 0, 0, 0])
            for idx in range(6):
                acc[idx] += int(row[idx + 1])

        return [
            DailySummary(
                day=day,
                blinks=vals[0],
                active_seconds=vals[1],
                reminders_shown=vals[2],
                reminders_blink_dismissed=vals[3],
                breaks_completed=vals[4],
                breaks_skipped=vals[5],
            )
            for day, vals in sorted(buckets.items(), reverse=True)
        ]

    def prune_older_than(self, now_unix: float, retention_days: int) -> int:
        cutoff = floor_to_hour_epoch(now_unix) - max(1, retention_days) * 86400
        with self._conn:
            cur = self._conn.execute(
                "DELETE FROM hourly_stats WHERE hour_epoch < ?;",
                (cutoff,),
            )
            return cur.rowcount
