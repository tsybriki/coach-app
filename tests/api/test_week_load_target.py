"""Счётчики недели обновляются при правке тренировок.

ТЗ Кирилла (29.11.2026): на этапе планирования, когда удаляешь
непривязанные тренировки, счётчики не обновляются — время, число
сессий и километраж.

Здесь проверяется целиком, через настоящий HTTP-маршрут: команда
`remove_workout` убирает тренировку, а прогресс недели показывает
новые числа.

Диагноз был такой: прогресс недели берёт план из `week.load_target`,
а `load_target` пересчитывался только при планировании. При правке
тренировок он оставался от макро — и неделя с 5 тренировками
показывала «из 9,4 ч · 11 сессий · 58 км».
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from app.adapters.storage.files import FileStorage
from app.domain.entities import (
    Goal,
    MacroWeek,
    Phase,
    Plan,
    Request,
    Season,
    Slot,
    Step,
    Week,
    Workout,
)
from app.domain.enums import PlanStatus, Sport, StepRole, TargetType, WeekStatus


def _step(distance_m: float, duration_min: float) -> Step:
    return Step(
        id="s1", role=StepRole.WORK, sport=Sport.RUN,
        target_type=TargetType.DISTANCE, target_value=distance_m,
        focus_value={"zone": "Z2", "pace_min_per_km": "5:35"},
        duration_min=duration_min,
    )


def _seed(root: Path) -> int:
    """Неделя 8: предложена, три тренировки, цель от макро (9,42 ч)."""
    storage = FileStorage(root)
    goal = Goal(id="g1", discipline="run_10k", race_date=date(2027, 4, 18),
                metric_type="time_sec", metric_target=2400.0,
                target_friendly="40:00", venue="S25 Berlin 10K")
    plan = Plan(
        id="g1", status=PlanStatus.ACTIVE, goal=goal,
        period_start=date(2026, 10, 11), period_end=date(2027, 9, 12),
        phases=[Phase(id="run_base", objective="Поднимаем базовый объём",
                      load_range=(4.96, 9.74), volume_range=(27.0, 50.0))],
        macro_weeks=[
            MacroWeek(season_week=8, phase_id="run_base",
                      focus="progression", goal_text="Развиваем базу",
                      run_km=58.0, total_h=9.42, sessions_target=11,
                      minutes_by_sport={"run": 565.0},
                      long_min=81, quality_min=120, easy_min=261,
                      easy_runs=3, sessions_by_sport={}),
        ],
    )
    storage.save(
        Season(id="S1", horizon_start=date(2026, 10, 11),
               horizon_end=date(2027, 9, 12), season_week_count=49,
               plans=[plan],
               slots=[Slot(id="win-ВС-1", day=0, start="11:00", end="13:00",
                           capacity_min=120)]),
        expected_version=0,
    )

    specs = [
        ("w-easy-1", "r-easy-1", 60.0, 10000.0),
        ("w-easy-2", "r-easy-2", 45.0, 8000.0),
        ("w-t", "r-t", 63.0, 12000.0),
    ]
    requests = [
        Request(id=rid, sport=Sport.RUN, kind="easy", focus="Лёгкий бег",
                duration_min=int(minutes))
        for _, rid, minutes, _ in specs
    ]
    workouts = [
        Workout(id=wid, request_id=rid, sport=Sport.RUN, kind="easy",
                focus="Лёгкий бег",
                objective={"name": "Лёгкий бег"},
                steps=[_step(distance, minutes)],
                duration_min=minutes)
        for wid, rid, minutes, distance in specs
    ]
    week = Week(
        id="W8", plan_id="g1", season_week=8,
        start=date(2026, 11, 29), end=date(2026, 12, 5),
        status=WeekStatus.PROPOSED,
        focus="Набираем 58 км",
        # Цель от макро — как её оставляет планирование.
        load_target={"hours": 9.42, "sessions": 11.0, "distance_m": 58000.0},
        requests=requests,
        unplaced=list(requests),
        workouts=workouts,
    )
    return storage.put_week(week, expected_version=1)


def _progress(client: TestClient) -> dict:
    response = client.get("/api/v1/week/8")
    assert response.status_code == 200
    return response.json()["data"]["progress"]


def _remove(client: TestClient, version: int, workout_id: str,
            cid: str = "rm-1"):
    return client.post("/api/v1/commands", json={
        "id": cid, "type": "remove_workout",
        "args": {"season_week": 8, "workout_id": workout_id},
        "reason": "убрать тренировку",
        "expected_version": version,
    })


# ------------------------------------------------------------------ удаление


def test_removing_workout_updates_sessions(client: TestClient,
                                           data_root: Path):
    """Число сессий уменьшается на одну."""
    version = _seed(data_root)
    assert _progress(client)["sessions"]["planned"] == 11

    _remove(client, version, "w-easy-1")

    assert _progress(client)["sessions"]["planned"] == 2


def test_removing_workout_updates_hours(client: TestClient,
                                         data_root: Path):
    """Часы пересчитываются по оставшимся тренировкам."""
    version = _seed(data_root)

    _remove(client, version, "w-easy-1")

    # Остались 45 мин и 63 мин: 108 минут — 1,8 часа.
    assert _progress(client)["hours"]["planned"] == 108.0 / 60.0


def test_removing_workout_updates_distance(client: TestClient,
                                            data_root: Path):
    """Километраж пересчитывается по оставшимся тренировкам."""
    version = _seed(data_root)

    _remove(client, version, "w-easy-1")

    # Остались 8 км и 12 км.
    assert _progress(client)["distance_m"]["planned"] == 20000.0


def test_removing_two_workouts_updates_counters(client: TestClient,
                                                data_root: Path):
    """Два удаления — дважды пересчитанные счётчики."""
    version = _seed(data_root)

    response = _remove(client, version, "w-easy-1")
    assert response.status_code == 200, response.json()
    version = response.json()["version"]

    _remove(client, version, "w-easy-2", cid="rm-2")

    progress = _progress(client)
    assert progress["sessions"]["planned"] == 1
    assert progress["distance_m"]["planned"] == 12000.0
    assert progress["hours"]["planned"] == 63.0 / 60.0


def test_load_target_itself_is_updated(client: TestClient, data_root: Path):
    """Сама цель недели пересчитана, а не только прогресс."""
    version = _seed(data_root)

    _remove(client, version, "w-easy-1")

    week = client.get("/api/v1/week/8").json()["data"]
    target = week["load_target"]
    assert target["sessions"] == 2.0
    assert target["distance_m"] == 20000.0


def test_week_focus_is_not_touched(client: TestClient, data_root: Path):
    """Описание недели не меняется.

    Оно принадлежит неделе, а не её тренировкам: пересчитываются
    счётчики, а не смысл недели.
    """
    version = _seed(data_root)

    _remove(client, version, "w-easy-1")

    week = client.get("/api/v1/week/8").json()["data"]
    assert week["focus"] == "Набираем 58 км"


def test_active_week_counters_are_not_recomputed(client: TestClient,
                                                  data_root: Path):
    """Активная неделя не пересчитывается: её план уже исполняется."""
    version = _seed(data_root)
    storage = FileStorage(data_root)
    week = storage.week(8)
    assert week is not None
    storage.put_week(week.copy_with(status=WeekStatus.ACTIVE),
                     expected_version=version)

    # Удаление в активной неделе отклоняется — но и цель не трогается.
    _remove(client, version + 1, "w-easy-1")

    assert _progress(client)["sessions"]["planned"] == 11


# ------------------------------------------------------------------ импорт


def _import_cmd(client: TestClient, version: int, cid: str = "imp-1"):
    """Команда импорта одной тренировки."""
    payload = {
        "name": "Импортированная",
        "sport": "run",
        "steps": [{"role": "work", "target_type": "distance",
                   "target_value": 9000, "intent": "easy"}],
    }
    return client.post("/api/v1/commands", json={
        "id": cid, "type": "bulk_import_workouts",
        "args": {"season_week": 8, "payload": payload},
        "reason": "импорт тренировок",
        "expected_version": version,
    })


def test_import_updates_week_counters(client: TestClient, data_root: Path):
    """Импорт увеличивает счётчики недели.

    Импортированная тренировка стала частью плана — значит, план
    показывает её объём.

    Сравниваем с числом тренировок, а не с прежним значением счётчика:
    прежнее было от макро («11 сессий») и само по себе расходилось с
    неделей. Правильное состояние — «сколько тренировок в неделе».
    """
    version = _seed(data_root)

    response = _import_cmd(client, version)
    assert response.status_code == 200, response.json()

    week = client.get("/api/v1/week/8").json()["data"]
    target = week["load_target"]
    # Три тренировки из фикстуры плюс импортированная.
    assert target["sessions"] == 4.0
    assert len(week["workouts"]) == 4

    progress = week["progress"]
    assert progress["sessions"]["planned"] == 4.0
    assert progress["distance_m"]["planned"] == target["distance_m"]


def test_removing_imported_workout_updates_counters(client: TestClient,
                                                    data_root: Path):
    """Удаление импортированной тренировки уменьшает счётчики."""
    version = _seed(data_root)
    response = _import_cmd(client, version)
    assert response.status_code == 200, response.json()
    version = response.json()["version"]

    week = client.get("/api/v1/week/8").json()["data"]
    imported = next(
        w["id"] for w in week["workouts"]
        if w["id"].startswith("w-import-")
    )
    before = week["load_target"]

    response = client.post("/api/v1/commands", json={
        "id": "rm-imported", "type": "remove_workout",
        "args": {"season_week": 8, "workout_id": imported},
        "reason": "убрать импортированную тренировку",
        "expected_version": version,
    })
    assert response.status_code == 200, response.json()

    after = client.get("/api/v1/week/8").json()["data"]["load_target"]
    assert after["sessions"] == before["sessions"] - 1
    assert after["distance_m"] < before["distance_m"]
