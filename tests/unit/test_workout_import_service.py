"""Импорт тренировок: доменный сервис — правила доступности и висяков.

ТЗ (29.11.2026): импорт доступен, пока неделя не активна. Тренировки
появляются в плане недели как непривязанные.
"""
from __future__ import annotations

from datetime import date

import pytest

from app.domain.composition import WorkoutIntent
from app.domain.entities import Week
from app.domain.enums import Sport, StepRole, TargetType, WeekStatus
from app.services.week_lifecycle import TransitionError
from app.services.workout_import_service import (
    check_import_allowed,
    import_allowed,
    week_with_imported,
    workouts_from_intents,
)


def _week(status: WeekStatus = WeekStatus.PROPOSED) -> Week:
    return Week(
        id="W7",
        plan_id="p",
        season_week=7,
        start=date(2026, 11, 22),
        end=date(2026, 11, 28),
        status=status,
        focus="Набираем 57 км",
        load_target={"hours": 8.0, "sessions": 6, "distance_m": 57000},
        requests=[],
        assignments=[],
        unplaced=[],
        workouts=[],
    )


def _intent() -> WorkoutIntent:
    return WorkoutIntent(
        role=StepRole.WORK,
        sport=Sport.RUN,
        target_type=TargetType.DISTANCE,
        target_value=8000.0,
        intent="easy",
        label="Лёгкий бег",
    )


def _pair(index: int = 0) -> tuple:
    request, workout = workouts_from_intents(
        name="Лёгкий бег",
        sport=Sport.RUN,
        intents=[_intent()],
        composition_steps=[],
        duration_min=60.0,
        distance_m=8000.0,
        assumptions=[],
        source_text="",
        workout_id=f"w-import-{index}",
        request_id=f"r-import-{index}",
    )
    return request, workout


# ------------------------------------------------------------------ доступность


def test_import_allowed_for_proposed_week():
    """Предложенная неделя — план ещё можно переделать."""
    assert import_allowed(_week(WeekStatus.PROPOSED)) is True


def test_import_allowed_when_week_missing():
    """Недели ещё нет — импорт создаст её с тренировками."""
    assert import_allowed(None) is True


def test_import_not_allowed_for_active_week():
    """Активная неделя исполняется — импорта в ней нет."""
    assert import_allowed(_week(WeekStatus.ACTIVE)) is False


def test_import_not_allowed_for_closed_week():
    """Закрытая неделя не меняется (I23)."""
    assert import_allowed(_week(WeekStatus.CLOSED)) is False


def test_check_import_allowed_raises_for_active_week():
    with pytest.raises(TransitionError) as error:
        check_import_allowed(_week(WeekStatus.ACTIVE))
    assert "активной неделе" in str(error.value)


def test_check_import_allowed_raises_for_closed_week():
    with pytest.raises(TransitionError) as error:
        check_import_allowed(_week(WeekStatus.CLOSED))
    assert "закрытой неделе" in str(error.value)


def test_check_import_allowed_passes_for_proposed_week():
    check_import_allowed(_week(WeekStatus.PROPOSED))


def test_check_import_allowed_passes_when_week_missing():
    check_import_allowed(None)


# ------------------------------------------------------------------ висяки


def test_imported_workout_becomes_unplaced():
    """Импортированная тренировка — непривязанная (висяк).

    Время и окно выбирает пользователь: система ничего за него не
    решает.
    """
    week = _week()
    updated = week_with_imported(week, [_pair(0)])

    assert len(updated.unplaced) == 1
    assert len(updated.workouts) == 1
    assert updated.unplaced[0].id == "r-import-0"
    assert updated.workouts[0].id == "w-import-0"


def test_imported_workout_is_not_assigned_to_any_slot():
    """Размещения у импортированной тренировки нет — она висяк."""
    week = _week()
    updated = week_with_imported(week, [_pair(0)])
    assert updated.assignments == []


def test_imported_workout_has_no_day():
    """Дня у непривязанной тренировки нет — иначе она выглядела бы
    поставленной."""
    week = _week()
    updated = week_with_imported(week, [_pair(0)])
    objective = updated.workouts[0].objective or {}
    assert "day" not in objective


def test_imported_workout_keeps_name_and_assumptions():
    """Название и «что я додумал» — в объектив тренировки."""
    request, workout = workouts_from_intents(
        name="Интервальная тренировка",
        sport=Sport.RUN,
        intents=[_intent()],
        composition_steps=[],
        duration_min=40.0,
        distance_m=4800.0,
        assumptions=["объём разминки — 3 км"],
        source_text="8 по 400",
        workout_id="w-import-1",
        request_id="r-import-1",
    )
    objective = workout.objective or {}
    assert objective["name"] == "Интервальная тренировка"
    assert objective["assumptions"] == ["объём разминки — 3 км"]
    assert objective["source_text"] == "8 по 400"
    assert request.focus == "Интервальная тренировка"


def test_import_keeps_existing_workouts():
    """Импорт не трогает то, что уже в неделе."""
    week = _week()
    week = week.copy_with(
        requests=[],
        unplaced=[],
        workouts=[],
    )
    first = week_with_imported(week, [_pair(0)])
    second = week_with_imported(first, [_pair(1)])

    assert len(second.workouts) == 2
    assert len(second.unplaced) == 2
    assert [w.id for w in second.workouts] == ["w-import-0", "w-import-1"]


def test_import_refuses_duplicate_ids():
    """Задвоенный id отвергается, а не молча переименовывается.

    Две одинаковые записи ломают неделю: по id не найти ни тренировку,
    ни запрос, и удаление одной сносит обе. Молчаливое переименование
    спрятало бы проблему — лучше отказ.
    """
    week = _week()
    with pytest.raises(TransitionError) as error:
        week_with_imported(week, [_pair(0), _pair(0)])
    assert "уже есть" in str(error.value)


def test_import_requires_existing_week():
    """Недели нет — её создаёт вызывающий, а не сервис.

    Сервис работает с готовой неделей: создание недели — это уже другое
    решение (объём недели, макро-план).
    """
    with pytest.raises(ValueError):
        week_with_imported(None, [_pair(0)])
