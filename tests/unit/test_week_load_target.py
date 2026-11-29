"""Недельная цель пересчитывается при правке тренировок.

ТЗ (29.11.2026): на этапе планирования, когда удаляешь непривязанные
тренировки, счётчики не обновляются — время, число сессий и километраж.

**Диагноз.** Прогресс недели («N из M») берёт план из `week.load_target`.
А `load_target` пересчитывался только при планировании
(`load_target_for_week`) — при добавлении и удалении тренировок в
`proposed`-неделе он оставался от макро. Неделя с 5 тренировками
показывала «из 9,4 ч · 11 сессий · 58 км».

**Правило.** Пока неделя не активна, её цель — это то, что в ней
лежит: часы, сессии и километраж считаются по собранным тренировкам.
Пересчёт происходит при каждом изменении состава тренировок.

Активная и закрытая недели не пересчитываются: активная уже
исполняется, закрытая не меняется вообще (I23).
"""
from __future__ import annotations

from datetime import date

import pytest

from app.domain.derivations import week_load_target
from app.domain.entities import Request, Step, Week, Workout
from app.domain.enums import Sport, StepRole, TargetType, WeekStatus
from app.services.week_lifecycle import recompute_load_target


def _step(target_value: float, target_type: TargetType = TargetType.DISTANCE,
          *, duration_min: float = 60.0,
          pace: str | None = None) -> Step:
    focus_value: dict[str, object] = {}
    if pace:
        focus_value["pace_min_per_km"] = pace
    return Step(
        id="s1", role=StepRole.WORK, sport=Sport.RUN,
        target_type=target_type, target_value=target_value,
        focus_value=focus_value, duration_min=duration_min,
    )


def _workout(workout_id: str, minutes: float, distance_m: float,
             sport: Sport = Sport.RUN) -> Workout:
    return Workout(
        id=workout_id, request_id=f"r-{workout_id}", sport=sport,
        kind="easy", focus="Лёгкий бег",
        objective={"name": "Лёгкий бег"},
        steps=[_step(distance_m)],
        duration_min=minutes,
    )


def _week(status: WeekStatus = WeekStatus.PROPOSED,
          workouts: list[Workout] | None = None) -> Week:
    workouts = workouts if workouts is not None else []
    # У каждой тренировки есть запрос (I20) — иначе неделя нарушает
    # инвариант и `validate()` её не пропустит.
    requests = [
        Request(id=f"r-{w.id}", sport=w.sport, kind=w.kind,
                focus=w.focus, duration_min=int(w.duration_min))
        for w in workouts
    ]
    return Week(
        id="W7", plan_id="p1", season_week=7,
        start=date(2026, 11, 22), end=date(2026, 11, 28),
        status=status,
        focus="Набираем 57 км",
        load_target={"hours": 9.42, "sessions": 11.0, "distance_m": 58000.0},
        requests=requests,
        unplaced=list(requests),
        workouts=workouts,
    )


# ------------------------------------------------------------------ пересчёт


def test_load_target_counts_hours():
    """Часы — по длительности тренировок."""
    week = _week(workouts=[
        _workout("w1", 60.0, 10000.0),
        _workout("w2", 30.0, 5000.0),
    ])

    target = week_load_target(week)

    assert target["hours"] == 1.5
    assert target["minutes"] == 90.0


def test_load_target_counts_sessions():
    """Сессии — по числу тренировок."""
    week = _week(workouts=[
        _workout("w1", 60.0, 10000.0),
        _workout("w2", 30.0, 5000.0),
    ])

    assert week_load_target(week)["sessions"] == 2.0


def test_load_target_counts_distance():
    """Километраж — по шагам тренировок."""
    week = _week(workouts=[
        _workout("w1", 60.0, 10000.0),
        _workout("w2", 30.0, 5000.0),
    ])

    assert week_load_target(week)["distance_m"] == 15000.0


def test_load_target_of_empty_week_is_zero():
    """Пустая неделя — нули, а не прошлая цель."""
    target = week_load_target(_week(workouts=[]))

    assert target["hours"] == 0.0
    assert target["sessions"] == 0.0
    assert target["distance_m"] == 0.0


def test_load_target_keeps_extra_keys():
    """Прочие ключи цели не теряются.

    У цели есть и `minutes` — им пользуются другие расчёты.
    """
    week = _week(workouts=[_workout("w1", 60.0, 10000.0)])

    target = week_load_target(week)

    assert target["minutes"] == 60.0


def test_load_target_time_step_converts_to_distance():
    """Шаг, заданный временем, даёт километры по темпу зоны."""
    week = _week(workouts=[
        Workout(
            id="w1", request_id="r-w1", sport=Sport.RUN, kind="t",
            focus="Порог", objective={"name": "Порог"},
            steps=[_step(40.0, TargetType.TIME, duration_min=40.0,
                         pace="4:20")],
            duration_min=40.0,
        ),
    ])

    target = week_load_target(week)

    # 40 минут в темпе 4:20/км — это 40 / (260/60) ≈ 9,2 км.
    assert target["distance_m"] == pytest.approx(
        40.0 * 60.0 / 260.0 * 1000.0, rel=1e-6)


# ------------------------------------------------------------------ когда пересчитывать


def test_target_is_recomputed_for_proposed_week():
    """Предложенная неделя — её цель пересчитывается."""
    from app.services.week_lifecycle import recompute_load_target

    week = _week(workouts=[_workout("w1", 60.0, 10000.0)])

    updated = recompute_load_target(week)

    assert updated.load_target["hours"] == 1.0
    assert updated.load_target["sessions"] == 1.0
    assert updated.load_target["distance_m"] == 10000.0


def test_target_is_not_recomputed_for_active_week():
    """Активная неделя исполняется — её цель не пересчитывается.

    План активной недели уже начали делать: менять его задним числом
    нельзя.
    """
    from app.services.week_lifecycle import recompute_load_target

    week = _week(WeekStatus.ACTIVE, workouts=[
        _workout("w1", 60.0, 10000.0),
    ])

    updated = recompute_load_target(week)

    assert updated.load_target["hours"] == 9.42
    assert updated.load_target["sessions"] == 11.0


def test_target_is_not_recomputed_for_closed_week():
    """Закрытая неделя не меняется вообще (I23)."""
    from app.services.week_lifecycle import recompute_load_target

    week = _week(WeekStatus.CLOSED, workouts=[
        _workout("w1", 60.0, 10000.0),
    ])

    updated = recompute_load_target(week)

    assert updated.load_target["hours"] == 9.42


# ------------------------------------------------------------------ инвариант


def test_i55_week_target_follows_workouts():
    """I55: цель недели пересчитывается при правке тренировок.

    Пока неделя предложена, её можно переделать — значит, счётчики
    показывают то, что в неделе. Активная и закрытая недели не
    пересчитываются: активная уже исполняется, закрытая не меняется
    (I23).
    """
    from app.services.week_lifecycle import remove_workout

    workouts = [
        _workout("w1", 60.0, 10000.0),
        _workout("w2", 30.0, 5000.0),
    ]
    week = _week(workouts=workouts)

    # Пока неделя предложена, удаление меняет цель.
    updated = remove_workout(week, "w1")
    assert updated.load_target["sessions"] == 1.0
    assert updated.load_target["hours"] == 0.5
    assert updated.load_target["distance_m"] == 5000.0

    # Активная неделя не пересчитывается.
    active = _week(WeekStatus.ACTIVE, workouts=workouts)
    assert recompute_load_target(active).load_target["hours"] == 9.42

    # Закрытая неделя не пересчитывается (I23).
    closed = _week(WeekStatus.CLOSED, workouts=workouts)
    assert recompute_load_target(closed).load_target["hours"] == 9.42
