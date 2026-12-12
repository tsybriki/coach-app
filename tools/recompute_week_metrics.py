#!/usr/bin/env python3
"""
recompute_week_metrics.py — пересчитать метрики закрытых недель из разборов FIT.

Зачем. В саммари закрытой недели лежит снимок метрик на момент закрытия.
Правила нагрузки поменялись (потолок TSS), и снимок устарел: приложение
нагрузку считает на лету из разборов и показывает свежие числа, а в
хранилище — старые. Чтобы данные не расходились с тем, что видит человек,
снимок перезаписывается тем же доменным расчётом, что и при закрытии
недели (`MetricsCollector.week`).

Запуск:
    python3 tools/recompute_week_metrics.py --from 3 --to 9
    python3 tools/recompute_week_metrics.py --from 3 --to 9 --dry-run

Путь к данным — из `COACH_APP_DATA` или `~/.local/share/coach-app`.
"""
from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.api.dependencies import build_container  # noqa: E402


def _fmt(value: object) -> str:
    """Величина для печати: без хвоста после запятой."""
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.1f}"
    return str(value)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="first", type=int, required=True,
                        help="первая неделя (номер сезона)")
    parser.add_argument("--to", dest="last", type=int, required=True,
                        help="последняя неделя (номер сезона)")
    parser.add_argument("--dry-run", action="store_true",
                        help="только показать, что изменится")
    args = parser.parse_args()

    container = build_container()
    now = datetime.now(UTC).isoformat(timespec="seconds")

    for season_week in range(args.first, args.last + 1):
        week = container.season_repo.week(season_week)
        if week is None:
            print(f"W{season_week}: недели нет — пропуск")
            continue
        if week.summary is None:
            print(f"W{season_week}: неделя не закрыта — саммари нет, пропуск")
            continue

        sessions = container.fact_repo.list_for_week(season_week)
        metrics = container.metrics.week(week, sessions)
        fresh = metrics.as_dict()
        stale = week.summary.metrics or {}
        old_tss = stale.get("tss")
        new_tss = fresh.get("tss")
        delta = (new_tss - old_tss) if (
            isinstance(new_tss, float) and isinstance(old_tss, float)) else None
        sign = f"{delta:+.1f}" if delta is not None else "—"
        print(f"W{season_week}: TSS {_fmt(old_tss)} → {_fmt(new_tss)} ({sign})"
              f" · тренировок {fresh.get('workouts_counted')}")

        if args.dry_run:
            continue
        week.summary.metrics = fresh
        week.summary.updated_at = now
        container.season_repo.put_week(week, container.storage.version())

    if args.dry_run:
        print("\nсухой запуск: данные не менялись")
    else:
        print("\nперезаписано")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
