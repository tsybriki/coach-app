"""
import_replace.py — что импорт делает с тренировками, которые уже в неделе.

Режим импорта (`action`) — это указание, что происходит с открытой
неделей:

- `add` — ничего: импорт только добавляет;
- `replace_runs` — уходят невыполненные тренировки **бега**;
- `replace_week` — уходят все невыполненные тренировки.

**Выполненные не уходят никогда.** К выполненной тренировке привязан
факт, а факт — это сделанная работа: её нельзя ни удалить, ни изменить.
Ни `replace_runs`, ни `replace_week` на неё не покушаются.

**Факт ищется с обеих сторон связи (I44).** У тренировки может быть
`actual_id`, а может быть только обратная ссылка от факта — стороны
разъезжаются (так было в боевой неделе 7). Смотрим на обе.

**Удаление — через `remove_workout`.** Правила удаления живут там:
связь с фактом, статус недели, запросы и размещения. Здесь — только
выбор, какие тренировки подходят под режим.
"""
from __future__ import annotations

from app.domain.entities import ActualSession, Week, Workout
from app.domain.enums import ImportAction, Sport, WorkoutStatus
from app.services.week_lifecycle import remove_workout

__all__ = ["week_without_replaced"]


def week_without_replaced(
    week: Week,
    action: ImportAction,
    actuals: list[ActualSession] | None = None,
) -> Week:
    """Неделя без тренировок, которые заменяет импорт.

    Режим `add` ничего не убирает — неделя возвращается как была.
    """
    if action is ImportAction.ADD:
        return week

    replaced = [
        workout.id
        for workout in week.workouts
        if _in_scope(workout.sport, action) and not _is_done(workout, actuals)
    ]

    updated = week
    for workout_id in replaced:
        updated = remove_workout(updated, workout_id, actuals)
    return updated


def _in_scope(sport: Sport, action: ImportAction) -> bool:
    """Подходит ли вид спорта под режим замены.

    `replace_runs` — только бег. Плавание, велосипед и сила остаются на
    месте: сказать «замени бег» и снести бассейн — разные вещи.
    """
    if action is ImportAction.REPLACE_WEEK:
        return True
    return sport is Sport.RUN


def _is_done(
    workout: Workout,
    actuals: list[ActualSession] | None,
) -> bool:
    """Выполнена ли тренировка — по факту и по статусу.

    Факт — основной признак: выполненная тренировка помнит сделанную
    работу. Статус — страховка на рассинхрон: у тренировки может быть
    `DONE` без `actual_id`, если связь разъехалась.
    """
    if workout.actual_id:
        return True
    if any(
        session.linked_workout_id == workout.id
        for session in (actuals or [])
    ):
        return True
    return workout.status is WorkoutStatus.DONE
