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
    python3 tools/scripts/recompute_week_metrics.py --from 3 --to 9
    python3 tools/scripts/recompute_week_metrics.py --from 3 --to 9 --apply

**Без `--apply` — только отчёт.** Перезапись саммари — по явному флагу.

Путь к данным — из `COACH_APP_DATA` или `~/.local/share/coach-app`.
"""
from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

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
    parser.add_argument("--apply", action="store_true",
                        help="перезаписать саммари. Без этого флага — только "
                             "показать, что изменится")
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

        if not args.apply:
            continue
        week.summary.metrics = fresh
        week.summary.updated_at = now
        container.season_repo.put_week(week, container.storage.version())

    if not args.apply:
        print("\nсухой запуск: данные не менялись")
        print("Чтобы перезаписать — добавь --apply")
    else:
        print("\nперезаписано")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
