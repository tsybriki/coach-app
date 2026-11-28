"""Экспорт недели в Markdown: маршрут API.

Отчёт собирается на сервере: клиент только копирует текст в буфер.
Значит, маршрут — чтение (ничего не меняет), и отчёт приходит целиком.

Что проверяется:
  - отчёт отдаётся Markdown-текстом;
  - в отчёте есть все три блока;
  - метрики берутся из разбора тренировки;
  - следующая неделя: предложена — её план, нет — прямо сказано;
  - неделя без факта не ломает генерацию;
  - отчёт — чтение: состояние не меняется.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from app.adapters.storage.files import FileStorage
from app.domain.entities import (
    ActualSession,
    Assignment,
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
from app.domain.enums import (
    FactSource,
    PlanStatus,
    Sport,
    StepRole,
    TargetType,
    WeekStatus,
)


def _step(zone: str = "E", distance: float = 10000.0) -> Step:
    return Step(
        id="s1", role=StepRole.WORK, sport=Sport.RUN,
        target_type=TargetType.DISTANCE, target_value=distance,
        focus_value={"daniels_zone": zone}, duration_min=55.0,
    )


def _seed(root: Path, with_next: bool = True) -> int:
    """Неделя 7 с одной выполненной тренировкой; неделя 8 — предложена."""
    storage = FileStorage(root)
    goal = Goal(id="g1", discipline="run_10k", race_date=date(2027, 4, 18),
                metric_type="time_sec", metric_target=2400.0,
                target_friendly="40:00", venue="S25 Berlin 10K")
    macro_weeks = [
        MacroWeek(season_week=7, phase_id="run_build", focus="tempo",
                  goal_text="Набираем 57 км", run_km=57.0, total_h=8.34,
                  sessions_target=8,
                  minutes_by_sport={"run": 340.8}, long_min=78,
                  easy_min=196, quality_min=67, easy_runs=2,
                  sessions_by_sport={}),
        MacroWeek(season_week=8, phase_id="run_build", focus="time_trial",
                  goal_text="Набираем 58 км", run_km=58.0, total_h=9.47,
                  sessions_target=8,
                  minutes_by_sport={"run": 348.0}, long_min=78,
                  easy_min=218, quality_min=52, easy_runs=1,
                  sessions_by_sport={}),
    ]
    plan = Plan(
        id="g1", status=PlanStatus.ACTIVE, goal=goal,
        period_start=date(2026, 10, 11), period_end=date(2027, 9, 12),
        phases=[Phase(id="run_base", objective="База",
                      load_range=(4.96, 9.74), volume_range=(27.0, 50.0)),
                Phase(id="run_build", objective="Порог",
                      load_range=(6.0, 11.0), volume_range=(40.0, 70.0))],
        macro_weeks=macro_weeks,
    )
    storage.save(
        Season(id="S1", horizon_start=date(2026, 10, 11),
               horizon_end=date(2027, 9, 12), season_week_count=49,
               plans=[plan],
               slots=[Slot(id="win-ПН-1", day=1, start="18:45", end="20:15",
                           capacity_min=90),
                      Slot(id="win-ЧТ-1", day=4, start="18:30", end="19:45",
                           capacity_min=75)]),
        expected_version=0,
    )

    request = Request(id="r-easy", sport=Sport.RUN, kind="easy",
                      focus="Лёгкий бег", duration_min=55)
    workout = Workout(
        id="w-easy", request_id="r-easy", sport=Sport.RUN, kind="easy",
        focus="Лёгкий бег",
        objective={"name": "Лёгкий бег", "day": "ПН",
                   "date": "2026-11-23", "slot_id": "win-ПН-1"},
        steps=[_step("E", 10000.0)], duration_min=55.0, time="18:45",
        actual_id="a1",
    )
    week = Week(
        id="W7", plan_id="p1", season_week=7,
        start=date(2026, 11, 22), end=date(2026, 11, 28),
        status=WeekStatus.ACTIVE,
        requests=[request],
        assignments=[Assignment(request_id="r-easy", slot_id="win-ПН-1",
                                start="18:45", duration_min=55)],
        workouts=[workout],
        load_target={"hours": 8.34, "sessions": 8, "distance_m": 57000.0},
    )
    version = storage.put_week(week, expected_version=1)

    if with_next:
        next_request = Request(id="r-next", sport=Sport.RUN, kind="easy",
                               focus="Лёгкий бег", duration_min=50)
        next_workout = Workout(
            id="w-next", request_id="r-next", sport=Sport.RUN, kind="easy",
            focus="Лёгкий бег",
            objective={"name": "Лёгкий бег", "day": "ПН",
                       "date": "2026-11-30", "slot_id": "win-ПН-1"},
            steps=[_step("E", 8000.0)], duration_min=50.0, time="18:45",
        )
        next_week = Week(
            id="W8", plan_id="p1", season_week=8,
            start=date(2026, 11, 29), end=date(2026, 12, 5),
            status=WeekStatus.PROPOSED,
            requests=[next_request],
            assignments=[Assignment(request_id="r-next", slot_id="win-ПН-1",
                                    start="18:45", duration_min=50)],
            workouts=[next_workout],
            load_target={"hours": 9.47, "sessions": 8, "distance_m": 58000.0},
        )
        version = storage.put_week(next_week, expected_version=version)

    storage.upsert(ActualSession(
        id="a1", date=date(2026, 11, 23), sport=Sport.RUN,
        source=FactSource.GARMIN, duration_min=54, distance_m=10200.0,
        hr_avg=136, external_id="ext-1", linked_workout_id="w-easy",
    ))
    return version


def _report(client: TestClient, season_week: int = 7):
    response = client.get(f"/api/v1/report/{season_week}")
    assert response.status_code == 200, response.text
    return response.json()["data"]["markdown"]


# ------------------------------------------------------------------ маршрут


def test_report_returns_markdown(client: TestClient, data_root: Path):
    """Отчёт — текст в поле `markdown`."""
    _seed(data_root)
    response = client.get("/api/v1/report/7")
    assert response.status_code == 200
    data = response.json()["data"]
    assert "markdown" in data
    assert data["markdown"].startswith("# Отчёт за неделю")


def test_report_has_three_blocks(client: TestClient, data_root: Path):
    """Три блока: шапка, тренировки, план следующей недели."""
    _seed(data_root)
    text = _report(client)
    assert "# Отчёт за неделю: Неделя 7" in text
    assert "## Тренировки недели" in text
    assert "## План на следующую неделю" in text


def test_report_header_has_vdot_and_volume(client: TestClient, data_root: Path):
    """Шапка — контекст: форма, объём, нагрузка."""
    _seed(data_root)
    text = _report(client)
    assert "- VDOT:" in text
    assert "- Объём:" in text
    assert "- Суммарный TSS:" in text


def test_report_lists_planned_workout(client: TestClient, data_root: Path):
    """Выполненная тренировка — строкой в таблице."""
    _seed(data_root)
    text = _report(client)
    assert "| ПН | E (10 км) | Выполнено |" in text


def test_report_includes_next_week_plan(client: TestClient, data_root: Path):
    """Предложенная следующая неделя — её план."""
    _seed(data_root, with_next=True)
    text = _report(client)
    assert "## План на следующую неделю (Неделя 8" in text
    assert "- ПН: E — 8 км" in text


def test_report_states_when_next_week_is_missing(client: TestClient,
                                                 data_root: Path):
    """Следующей недели нет — сказано прямо."""
    _seed(data_root, with_next=False)
    text = _report(client)
    assert "Плана на следующую неделю пока нет." in text


def test_report_without_fact_does_not_break(client: TestClient,
                                            data_root: Path):
    """Неделя без факта — отчёт всё равно строится."""
    _seed(data_root)
    storage = FileStorage(data_root)
    week = storage.week(7)
    assert week is not None
    for workout in week.workouts:
        workout.actual_id = None
    storage.put_week(week, expected_version=storage.version())

    text = _report(client)
    assert "# Отчёт за неделю: Неделя 7" in text
    assert "## Тренировки недели" in text


def test_report_is_read_only(client: TestClient, data_root: Path):
    """Отчёт — чтение: состояние не меняется."""
    _seed(data_root)
    storage = FileStorage(data_root)
    before = storage.version()
    _report(client)
    assert storage.version() == before


def test_report_for_missing_week(client: TestClient, data_root: Path):
    """Нет недели — понятный отказ, не 500."""
    _seed(data_root)
    response = client.get("/api/v1/report/99")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"
