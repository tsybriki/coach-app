"""Режимы импорта: что файл делает с открытой неделей.

ТЗ (13.12.2026): импорт недели умеет не только добавлять, но и заменять
— бег или всю неделю целиком.

Что проверяется:
  - режим читается из обёртки файла, а без режима импорт только
    добавляет (I75);
  - `replace_runs` убирает невыполненный бег и не трогает другие виды
    спорта (I76);
  - выполненные тренировки не уходят никогда: к ним привязан факт (I77);
  - замена происходит **до** добавления, иначе снесла бы и только что
    импортированные тренировки.
"""
from __future__ import annotations

from datetime import date

import pytest

from app.domain.entities import (
    ActualSession,
    Request,
    Week,
    Workout,
)
from app.domain.enums import ImportAction, Sport, WeekStatus, WorkoutStatus
from app.domain.workout_import import WorkoutImportError
from app.domain.workout_import_batch import parse_import_batch
from app.services.import_replace import week_without_replaced
from app.services.workout_import_service import apply_import

RUN = Sport.RUN
SWIM = Sport.SWIM
BIKE = Sport.BIKE


def _workout(
    workout_id: str,
    sport: Sport,
    *,
    actual_id: str | None = None,
    status: WorkoutStatus = WorkoutStatus.PLANNED,
) -> Workout:
    return Workout(
        id=workout_id,
        request_id=f"r-{workout_id}",
        sport=sport,
        kind="easy",
        focus="Тренировка",
        duration_min=0.0,
        status=status,
        actual_id=actual_id,
    )


def _week(*workouts: Workout) -> Week:
    """Неделя с тренировками — все висяки, размещения нет."""
    requests = [
        Request(id=w.request_id, sport=w.sport, kind="easy",
                focus="Тренировка", duration_min=0)
        for w in workouts
    ]
    return Week(
        id="W9",
        plan_id="p",
        season_week=9,
        start=date(2026, 11, 29),
        end=date(2026, 12, 5),
        status=WeekStatus.PROPOSED,
        focus="Набираем 60 км",
        load_target={},
        requests=requests,
        assignments=[],
        unplaced=list(requests),
        workouts=list(workouts),
    )


def _pair(workout_id: str, sport: Sport) -> tuple[Request, Workout]:
    """Тренировка импорта: запрос и сама тренировка."""
    request = Request(id=f"r-{workout_id}", sport=sport, kind="easy",
                      focus="Импорт", duration_min=0)
    workout = Workout(id=workout_id, request_id=request.id, sport=sport,
                      kind="easy", focus="Импорт", duration_min=0.0)
    return request, workout


def _ids(week: Week) -> set[str]:
    return {w.id for w in week.workouts}


def _import_payload(action: str | None = None) -> dict:
    payload: dict = {
        "workouts": [{
            "name": "Новый бег",
            "sport": "run",
            "steps": [{"role": "work", "target_type": "distance",
                       "target_value": 8000, "intent": "easy"}],
        }],
    }
    if action is not None:
        payload["action"] = action
    return payload


# ------------------------------------------------------------------ I75


def test_i75_mode_is_read_from_the_wrapper():
    """Режим импорта задан в обёртке файла."""
    parsed = parse_import_batch(_import_payload("replace_runs"))

    assert parsed.action is ImportAction.REPLACE_RUNS


def test_i75_without_mode_the_import_only_adds():
    """Без режима импорт только добавляет.

    Сносить собранное без явного указания нельзя: «заменить» и
    «добавить» — разные намерения.
    """
    assert parse_import_batch(_import_payload()).action is ImportAction.ADD


def test_i75_single_workout_and_array_have_no_mode():
    """Одна тренировка и массив режима не несут — там он всегда `add`."""
    single = {
        "name": "Лёгкий бег",
        "sport": "run",
        "steps": [{"role": "work", "target_type": "distance",
                   "target_value": 8000, "intent": "easy"}],
    }

    assert parse_import_batch(single).action is ImportAction.ADD
    assert parse_import_batch([single]).action is ImportAction.ADD


def test_i75_unknown_mode_is_refused():
    """Непонятный режим — отказ, а не «добавить».

    Молча превратить «заменить неделю» в «добавить» — значит сделать не
    то, что написали.
    """
    with pytest.raises(WorkoutImportError) as error:
        parse_import_batch(_import_payload("replace_everything"))

    assert "режим" in str(error.value).lower()


def test_i75_add_mode_keeps_the_week_as_it_is():
    """Режим `add` ничего не убирает."""
    week = _week(_workout("w-old", RUN))

    updated = apply_import(week, [_pair("w-new", RUN)], ImportAction.ADD)

    assert _ids(updated) == {"w-old", "w-new"}


def test_i75_add_mode_removes_nothing():
    """Сама замена в режиме `add` — пустое дело."""
    week = _week(_workout("w-old", RUN), _workout("w-old-swim", SWIM))

    updated = week_without_replaced(week, ImportAction.ADD)

    assert _ids(updated) == {"w-old", "w-old-swim"}


def test_i75_replace_runs_removes_unfinished_runs():
    """`replace_runs` убирает невыполненный бег."""
    week = _week(_workout("w-old-run", RUN), _workout("w-old-swim", SWIM))

    updated = week_without_replaced(week, ImportAction.REPLACE_RUNS)

    assert _ids(updated) == {"w-old-swim"}


def test_i75_replace_week_removes_all_unfinished():
    """`replace_week` убирает все невыполненные тренировки."""
    week = _week(
        _workout("w-old-run", RUN),
        _workout("w-old-swim", SWIM),
        _workout("w-old-bike", BIKE),
    )

    updated = week_without_replaced(week, ImportAction.REPLACE_WEEK)

    assert _ids(updated) == set()


def test_i75_replacement_happens_before_the_add():
    """Замена — до добавления, иначе снесла бы импортированное.

    Импортированный бег — тоже бег и тоже невыполненный: если сначала
    добавить, а потом заменить, замена унесёт и его.
    """
    week = _week(_workout("w-old", RUN))

    updated = apply_import(
        week, [_pair("w-new", RUN)], ImportAction.REPLACE_RUNS
    )

    assert _ids(updated) == {"w-new"}


# ------------------------------------------------------------------ I76


def test_i76_replace_runs_keeps_other_sports():
    """`replace_runs` не трогает плавание, велосипед и силу.

    Сказать «замени бег» и снести плейсхолдер бассейна — разные вещи.
    """
    week = _week(
        _workout("w-run", RUN),
        _workout("w-swim", SWIM),
        _workout("w-bike", BIKE),
    )

    updated = week_without_replaced(week, ImportAction.REPLACE_RUNS)

    assert _ids(updated) == {"w-swim", "w-bike"}


# ------------------------------------------------------------------ I77


def test_i77_completed_run_survives_replace_runs():
    """Выполненный бег не уходит: к нему привязан факт."""
    week = _week(_workout("w-done", RUN, actual_id="a1"))

    updated = week_without_replaced(week, ImportAction.REPLACE_RUNS)

    assert _ids(updated) == {"w-done"}


def test_i77_completed_run_survives_replace_week():
    """Даже `replace_week` не трогает выполненное."""
    week = _week(
        _workout("w-done", RUN, actual_id="a1"),
        _workout("w-planned", SWIM),
    )

    updated = week_without_replaced(week, ImportAction.REPLACE_WEEK)

    assert _ids(updated) == {"w-done"}


def test_i77_fact_seen_from_the_fact_side_also_saves_the_workout():
    """Факт ищется с обеих сторон связи (I44).

    У тренировки может быть пустой `actual_id`, а факт — помнить её: так
    связь разъезжается. Если смотреть только на тренировку, выполненное
    уйдёт вместе с планом.
    """
    week = _week(_workout("w-done", RUN))
    actuals = [ActualSession(
        id="a1", date=date(2026, 12, 1), sport=RUN, duration_min=60,
        linked_workout_id="w-done",
    )]

    updated = week_without_replaced(week, ImportAction.REPLACE_WEEK, actuals)

    assert _ids(updated) == {"w-done"}
