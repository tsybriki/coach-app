"""Блок «Ключевые работы» и типы тренировок — через маршрут отчёта.

ТЗ Кирилла (04.12.2026):
  - в отчёте и в форме оценки лёгким пробежкам подставлялся тип T;
  - в блоке «План на следующую неделю» не было длины отрезков;
  - нужен блок «Ключевые работы» — статистика по рабочим отрезкам.

Проверяется:
  - лёгкая пробежка в отчёте помечена E, а не T;
  - длинный бег — L;
  - блок «Ключевые работы» есть для выполненной пороговой тренировки;
  - в блоке — метрики по рабочим отрезкам, а не по всей тренировке;
  - без ключевых работ блока нет;
  - план следующей недели — с длиной отрезка.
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
    Split,
    Step,
    Week,
    Workout,
    WorkoutDetail,
)
from app.domain.enums import (
    FactSource,
    PlanStatus,
    Sport,
    StepRole,
    TargetType,
    WeekStatus,
)


def _step(role: StepRole = StepRole.WORK, zone: str | None = None,
          distance: float = 0.0, minutes: float = 0.0,
          reps: int | None = None) -> Step:
    focus_value: dict = {}
    if zone:
        focus_value["daniels_zone"] = zone
    if reps:
        focus_value["set_reps"] = reps
    return Step(
        id="s1", role=role, sport=Sport.RUN,
        target_type=(TargetType.DISTANCE if distance else TargetType.TIME),
        target_value=distance or minutes,
        focus_value=focus_value, duration_min=minutes or 0.0,
    )


def _seed(root: Path, kind: str = "t", letter_steps: list[Step] | None = None,
          with_detail: bool = True) -> int:
    """Неделя 7 с одной выполненной тренировкой."""
    storage = FileStorage(root)
    goal = Goal(id="g1", discipline="run_10k", race_date=date(2027, 4, 18),
                metric_type="time_sec", metric_target=2400.0,
                target_friendly="40:00", venue="S25 Berlin 10K")
    macro = MacroWeek(season_week=7, phase_id="run_build", focus="tempo",
                      goal_text="Набираем 57 км", run_km=57.0, total_h=8.34,
                      sessions_target=8, minutes_by_sport={"run": 340.8},
                      long_min=78, easy_min=196, quality_min=67, easy_runs=2,
                      sessions_by_sport={})
    plan = Plan(
        id="g1", status=PlanStatus.ACTIVE, goal=goal,
        period_start=date(2026, 10, 11), period_end=date(2027, 9, 12),
        phases=[Phase(id="run_build", objective="Порог",
                      load_range=(6.0, 11.0), volume_range=(40.0, 70.0))],
        macro_weeks=[macro],
    )
    storage.save(
        Season(id="S1", horizon_start=date(2026, 10, 11),
               horizon_end=date(2027, 9, 12), season_week_count=49,
               plans=[plan],
               slots=[Slot(id="win-ЧТ-1", day=4, start="18:30", end="19:45",
                           capacity_min=75)]),
        expected_version=0,
    )

    steps = letter_steps if letter_steps is not None else [
        _step(StepRole.WARMUP, distance=3000.0),
        _step(zone="T", distance=1600.0, reps=3),
        _step(StepRole.REST, zone="E", minutes=1.0),
    ]
    request = Request(id="r-1", sport=Sport.RUN, kind=kind,
                      focus="Работа", duration_min=55)
    workout = Workout(
        id="w-1", request_id="r-1", sport=Sport.RUN, kind=kind,
        focus="Работа",
        objective={"name": "Работа в пороговом темпе", "day": "Чт",
                   "date": "2026-11-26", "slot_id": "win-ЧТ-1"},
        steps=steps, duration_min=55.0, time="18:30", actual_id="a1",
    )
    week = Week(
        id="W7", plan_id="p1", season_week=7,
        start=date(2026, 11, 22), end=date(2026, 11, 28),
        status=WeekStatus.ACTIVE,
        requests=[request],
        assignments=[Assignment(request_id="r-1", slot_id="win-ЧТ-1",
                                start="18:30", duration_min=55)],
        workouts=[workout],
        load_target={"hours": 8.34, "sessions": 8, "distance_m": 57000.0},
    )
    version = storage.put_week(week, expected_version=1)

    storage.upsert(ActualSession(
        id="a1", date=date(2026, 11, 26), sport=Sport.RUN,
        source=FactSource.GARMIN, duration_min=54, distance_m=10200.0,
        hr_avg=136, external_id="ext-1", linked_workout_id="w-1",
    ))

    if with_detail:
        # Разбор: разминка, три рабочих круга с паузами, заминка.
        # Значения — как в живом разборе: разминка @5:35 (2.98 м/с),
        # работа @4:00 (4.0 м/с), паузы стоят, заминка @5:40.
        splits = [
            Split(index=1, duration_s=1000.0, distance_m=3000.0, avg_hr=120,
                  max_hr=135, avg_cadence=78, avg_speed_mps=3.0),
            Split(index=2, duration_s=400.0, distance_m=1600.0, avg_hr=150,
                  max_hr=165, avg_cadence=86, avg_speed_mps=4.0),
            Split(index=3, duration_s=60.0, distance_m=100.0, avg_hr=150,
                  avg_cadence=28, avg_speed_mps=1.67),
            Split(index=4, duration_s=400.0, distance_m=1600.0, avg_hr=158,
                  max_hr=168, avg_cadence=89, avg_speed_mps=4.0),
            Split(index=5, duration_s=60.0, distance_m=100.0, avg_hr=155,
                  avg_cadence=35, avg_speed_mps=1.67),
            Split(index=6, duration_s=400.0, distance_m=1600.0, avg_hr=162,
                  max_hr=170, avg_cadence=88, avg_speed_mps=4.0),
            Split(index=7, duration_s=60.0, distance_m=100.0, avg_hr=155,
                  avg_cadence=30, avg_speed_mps=1.67),
            Split(index=8, duration_s=400.0, distance_m=1600.0, avg_hr=166,
                  max_hr=171, avg_cadence=87, avg_speed_mps=4.0),
            Split(index=9, duration_s=500.0, distance_m=1200.0, avg_hr=140,
                  max_hr=150, avg_cadence=74, avg_speed_mps=2.4),
        ]
        storage.put_detail(WorkoutDetail(
            actual_id="a1", duration_s=3480.0, elapsed_s=3480.0,
            distance_m=11400.0, avg_hr=150, max_hr=171,
            splits=splits,
            series_power=[(t, 420 + (t % 7) * 5)
                          for t in range(0, 3480, 15)],
        ))
    return version


def _report(client: TestClient, season_week: int = 7) -> str:
    response = client.get(f"/api/v1/report/{season_week}")
    assert response.status_code == 200, response.text
    return response.json()["data"]["markdown"]


# ------------------------------------------------------------------ п. 1.1


def test_easy_run_is_marked_e_not_t(client: TestClient, data_root: Path):
    """Лёгкая пробежка — E, а не T.

    Раньше `_letter_for` отдавала «T» для любого неизвестного `kind`, и
    в таблице все тренировки помечались как пороговые.
    """
    _seed(data_root, kind="easy", letter_steps=[
        _step(StepRole.WARMUP, distance=3000.0),
        _step(distance=7000.0),
    ], with_detail=False)
    text = _report(client)
    assert "| E (" in text
    assert "| T (" not in text


def test_long_run_is_marked_l(client: TestClient, data_root: Path):
    """Длинный бег — L."""
    _seed(data_root, kind="long", letter_steps=[
        _step(distance=14000.0),
    ], with_detail=False)
    text = _report(client)
    assert "| L (" in text


def test_imported_interval_is_marked_i(client: TestClient, data_root: Path):
    """Импортированная интервальная — I, а не T.

    Импорт даёт `kind` `composed`; тип читается по шагам (intent).
    """
    steps = [
        Step(id="s1", role=StepRole.WORK, sport=Sport.RUN,
             target_type=TargetType.DISTANCE, target_value=1000.0,
             focus_value={"intent": "interval", "set_reps": 5}),
        Step(id="s2", role=StepRole.REST, sport=Sport.RUN,
             target_type=TargetType.TIME, target_value=2.0,
             focus_value={}),
    ]
    _seed(data_root, kind="composed", letter_steps=steps, with_detail=False)
    text = _report(client)
    assert "| I (" in text
    assert "| T (" not in text


# ------------------------------------------------------------------ п. 2


def test_key_work_block_present_for_threshold(client: TestClient,
                                               data_root: Path):
    """Выполненная пороговая — блок «Ключевые работы» есть."""
    _seed(data_root)
    text = _report(client)
    assert "## Ключевые работы (только рабочие отрезки)" in text


def test_key_work_block_absent_for_easy(client: TestClient, data_root: Path):
    """Без ключевых работ блока нет."""
    _seed(data_root, kind="easy", letter_steps=[
        _step(distance=10000.0),
    ], with_detail=False)
    text = _report(client)
    assert "Ключевые работы" not in text


def test_key_work_block_counts_work_laps_only(client: TestClient,
                                               data_root: Path):
    """В блоке — метрики по рабочим отрезкам, а не по всей тренировке.

    Рабочих кругов четыре (разминка, три паузы и заминка отброшены),
    средний пульс по ним 159, а не 150 по всей тренировке.
    """
    _seed(data_root)
    text = _report(client)
    # Строка из блока «Ключевые работы», а не из общей таблицы.
    block = text.split("## Ключевые работы")[1].split("##")[0]
    row = [line for line in block.splitlines()
           if line.startswith("| Чт |")]
    assert row, block
    cells = [c.strip() for c in row[0].strip("|").split("|")]
    # День · тип · темп · Вт · ЧСС · EF · дрейф · пик · спад
    assert cells[1].startswith("T (")
    assert cells[2] == "4:10"          # 1600 м за 400 с
    assert cells[4] == "159"           # средний пульс по четырём кругам
    assert cells[6] == "+8 (2→4)"      # 166 - 158: второй и последний
    assert cells[7] == "171"           # пик на последнем круге


def test_key_work_block_has_spec_with_reps(client: TestClient,
                                           data_root: Path):
    """Состав работы — с числом отрезков и их длиной."""
    _seed(data_root)
    text = _report(client)
    assert "T (3×1600 м)" in text


# ------------------------------------------------------------------ п. 1.3


def test_next_week_plan_shows_reps_length(client: TestClient,
                                           data_root: Path):
    """План следующей недели — длина отрезка, а не «N отрезков»."""
    _seed(data_root)
    # Следующая неделя — предложена.
    storage = FileStorage(data_root)
    request = Request(id="r-next", sport=Sport.RUN, kind="t",
                      focus="Работа", duration_min=50)
    workout = Workout(
        id="w-next", request_id="r-next", sport=Sport.RUN, kind="t",
        focus="Работа",
        objective={"name": "Порог", "day": "Чт", "date": "2026-12-03"},
        steps=[
            _step(StepRole.WARMUP, distance=3000.0),
            _step(zone="T", distance=1600.0, reps=3),
            _step(StepRole.REST, zone="E", minutes=1.0),
        ],
    )
    week = Week(
        id="W8", plan_id="p1", season_week=8,
        start=date(2026, 11, 29), end=date(2026, 12, 5),
        status=WeekStatus.PROPOSED,
        requests=[request],
        assignments=[Assignment(request_id="r-next", slot_id="win-ЧТ-1",
                                start="18:30", duration_min=50)],
        workouts=[workout],
        load_target={"hours": 9.0, "sessions": 8, "distance_m": 58000.0},
    )
    storage.put_week(week, expected_version=storage.version())

    text = _report(client)
    assert "3×1600 м" in text
    assert "отрезков" not in text
