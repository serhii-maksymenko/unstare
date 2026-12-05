"""Tests for local SQLite hourly StatsRepository."""

from __future__ import annotations

from pathlib import Path

from blink_more.storage.stats_db import StatsRepository


def test_record_query_and_prune_hourly_stats(tmp_path: Path) -> None:
    repo = StatsRepository(tmp_path / "stats.db")
    try:
        base_ts = 1_796_500_000.0
        repo.record_delta(base_ts, blinks=12, active_seconds=60, reminders_shown=1)
        repo.record_delta(
            base_ts + 30.0,
            blinks=8,
            active_seconds=60,
            reminders_blink_dismissed=1,
            breaks_completed=1,
        )
        # Old record 100 days ago.
        repo.record_delta(base_ts - 100 * 86400, blinks=50, active_seconds=300)

        recent = repo.get_recent_hours(base_ts + 60.0, hours=24)
        assert len(recent) == 1
        assert recent[0].blinks == 20
        assert recent[0].active_seconds == 120
        assert recent[0].reminders_shown == 1
        assert recent[0].reminders_blink_dismissed == 1
        assert recent[0].breaks_completed == 1

        daily = repo.get_daily_summaries(base_ts + 60.0, days=7)
        assert len(daily) == 1
        assert abs(daily[0].avg_blinks_per_min - 10.0) < 0.01

        pruned = repo.prune_older_than(base_ts + 60.0, retention_days=90)
        assert pruned == 1
    finally:
        repo.close()
