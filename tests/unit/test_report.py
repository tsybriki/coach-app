"""Экспорт недели в Markdown: доменный отчёт.

ТЗ (26.11.2026): отчёт по неделе уходит в LLM для анализа и правки
плана. Значит, это контракт с моделью: форма фиксирована, отсутствие
данных — прочерк, порядок строк — календарный.

Что проверяется:
  - три блока: шапка, тренировки, план следующей недели;
  - прочерк вместо отсутствующих данных (не ноль, не пустая ячейка);
  - EF = watts / HR, а без мощности — прочерк;
  - формат величин: км, минуты, темп, EF, LSS;
  - субъективные оценки — по виду работы;
  - бег вне плана попадает в отчёт отдельной строкой;
  - не-беговые тренировки не попадают;
  - следующая неделя: если предложена — её план, если нет — прямо
    сказано, что плана нет.
"""
from __future__ import annotations

from datetime import date

from app.domain.entities import ActualSession, Step, StepRole, TargetType, Workout
from app.domain.enums import Sport
from app.domain.report import (
    DASH,
    ReportInput,
    build_report,
    build_rows,
    format_pace,
    workout_plan_label,
)


def _step(focus_value: dict | None = None, distance: float = 0.0,
          reps: int | None = None, block: int | None = None,
          blocks: int | None = None) -> Step:
    focus_value = dict(focus_value or {})
    if reps:
        focus_value["set_reps"] = reps
    if block:
        focus_value["set_block"] = block
    if blocks:
        focus_value["set_blocks"] = blocks
    return Step(
        id="s1", role=StepRole.WORK, sport=Sport.RUN,
        target_type=TargetType.DISTANCE, target_value=distance,
        focus_value=focus_value,
    )


def _workout(wid: str, kind: str, day: str, date_iso: str,
             actual_id: str | None = None, feedback: dict | None = None,
             steps: list[Step] | None = None, sport: Sport = Sport.RUN,
             name: str = "Тренировка") -> Workout:
    return Workout(
        id=wid, request_id=f"r-{wid}", sport=sport, kind=kind, focus=kind,
        objective={"name": name, "day": day, "date": date_iso},
        steps=steps or [],
        actual_id=actual_id,
        feedback=feedback or {},
    )


def _session(sid: str, day: date, distance_km: float = 10.0,
             minutes: int = 55, linked: str | None = None,
             unlinked: bool = False,
             sport: Sport = Sport.RUN) -> ActualSession:
    """Факт недели.

    По умолчанию факт привязан к одноимённой тренировке: без привязки он
    попадает в отчёт как «вне плана», и тесты про порядок строк
    проверяли бы не то. `unlinked=True` — факт вне плана.
    """
    return ActualSession(
        id=sid, date=day, sport=sport, duration_min=minutes,
        distance_m=distance_km * 1000.0,
        linked_workout_id=None if unlinked else (
            linked if linked is not None else f"w-{sid[2:]}"),
    )


def _metrics(actual_id: str, **kwargs) -> dict:
    data = {
        "actual_id": actual_id,
        "distance_m": 10000.0,
        "duration_min": 55.0,
        "tss": 58.0,
        "avg_hr": 136,
        "avg_watts": 310,
        "ef": 2.28,
        "avg_lss": 11.40,
    }
    data.update(kwargs)
    return data


def _input(**kwargs) -> ReportInput:
    base = {
        "season_week": 7,
        "week_start": date(2026, 11, 22),
        "week_end": date(2026, 11, 28),
        "phase_id": "run_build",
        "vdot": 49.0,
        "plan_run_km": 57.0,
    }
    base.update(kwargs)
    return ReportInput(**base)


# ------------------------------------------------------------------ формат


def test_pace_format():
    assert format_pace(335) == "5:35"
    assert format_pace(260) == "4:20"
    assert format_pace(None) == DASH
    assert format_pace(0) == DASH


def test_missing_data_is_dash_not_zero():
    """Отсутствие данных — прочерк.

    Ноль означал бы «измерили — ноль», а пустая ячейка в
    Markdown-таблице неотличима от сдвига разметки.
    """
    rows = build_rows(
        [_workout("w-1", "easy", "Пн", "2026-11-23", actual_id="a1")],
        [_session("a1", date(2026, 11, 23))],
        {"a1": _metrics("a1", distance_m=0.0, duration_min=0.0, tss=None,
                        avg_hr=None, avg_watts=None, ef=None, avg_lss=None)},
    )
    report = build_report(rows, _input(), week_tss=None,
                          fact_run_km=0.0, fact_run_min=0.0)
    assert f"| {DASH} |" in report
    # Ноль в колонке TSS означал бы «измерили — ноль».
    assert "| 0 | 58 |" not in report


# ------------------------------------------------------------------ блоки


def test_report_has_three_blocks():
    """Три обязательных блока: шапка, тренировки, план следующей недели."""
    workouts = [_workout("w-1", "easy", "Пн", "2026-11-23", actual_id="a1")]
    sessions = [_session("a1", date(2026, 11, 23))]
    rows = build_rows(workouts, sessions, {"a1": _metrics("a1")})
    report = build_report(rows, _input(), week_tss=412.0,
                          fact_run_km=57.4, fact_run_min=312.0)

    assert "# Отчёт за неделю: Неделя 7 / Фаза 2 · Порог" in report
    assert "- VDOT: 49" in report
    assert "- Объём: 57.4 / 57.0 км (5:12 ч)" in report
    assert "- Суммарный TSS: 412" in report
    assert "## Тренировки недели" in report
    assert "## План на следующую неделю" in report


def test_table_has_all_columns():
    """Колонки — по контракту ТЗ."""
    workouts = [_workout("w-1", "easy", "Пн", "2026-11-23", actual_id="a1")]
    sessions = [_session("a1", date(2026, 11, 23))]
    rows = build_rows(workouts, sessions, {"a1": _metrics("a1")})
    report = build_report(rows, _input())

    for column in ("День", "Тип (План)", "Статус", "Км", "Мин", "TSS",
                   "Темп", "Вт", "ЧСС", "EF", "LSS", "Тело",
                   "Ощущения / Работа"):
        assert column in report, f"нет колонки {column}"


def test_completed_workout_row():
    """Выполненная тренировка — с метриками из разбора."""
    workouts = [_workout("w-1", "easy", "Пн", "2026-11-23", actual_id="a1",
                         steps=[_step(distance=10000.0)])]
    sessions = [_session("a1", date(2026, 11, 23), linked="w-1")]
    rows = build_rows(workouts, sessions, {"a1": _metrics("a1")})
    report = build_report(rows, _input())

    expected = ("| Пн | E (10 км) | Выполнено | 10.0 | 55 | 58 | 5:30 "
                "| 310 | 136 | 2.28 | 11.40 |")
    assert expected in report


def test_ef_equals_watts_over_hr():
    """EF — мощность на единицу пульса.

    В домене была «эффективность формы» (темп по форме ÷ факт) —
    другая величина. Она удалена: все величины отчёта считаются в
    разборе тренировки.
    """
    workouts = [_workout("w-1", "easy", "Пн", "2026-11-23", actual_id="a1")]
    sessions = [_session("a1", date(2026, 11, 23))]
    rows = build_rows(workouts, sessions, {"a1": _metrics("a1")})
    report = build_report(rows, _input())
    assert "| 2.28 |" in report


def test_no_efficiency_column():
    """Доменной «эффективности» в отчёте нет — только EF."""
    workouts = [_workout("w-1", "easy", "Пн", "2026-11-23", actual_id="a1")]
    sessions = [_session("a1", date(2026, 11, 23))]
    rows = build_rows(workouts, sessions, {"a1": _metrics("a1")})
    report = build_report(rows, _input())
    assert "Эффективность" not in report


# ------------------------------------------------------------------ оценки


def test_easy_feedback_in_row():
    """У лёгкой работы — общее ощущение."""
    workouts = [_workout("w-1", "easy", "Пн", "2026-11-23", actual_id="a1",
                         feedback={"body_status": 0, "easy_feel": 1})]
    sessions = [_session("a1", date(2026, 11, 23))]
    rows = build_rows(workouts, sessions, {"a1": _metrics("a1")})
    report = build_report(rows, _input())
    assert "Ощущение: Ноги свежие" in report


def test_quality_feedback_in_row():
    """У качественной работы — динамика внутри работы."""
    workouts = [_workout("w-1", "t", "Чт", "2026-11-26", actual_id="a1",
                         feedback={"body_status": -1, "rep1_mental": "fresh",
                                   "rep2_physical": "opened_up",
                                   "want_one_more": "enough"},
                         steps=[_step({"daniels_zone": "T"}, distance=1600.0,
                                      reps=5, block=1, blocks=2)])]
    sessions = [_session("a1", date(2026, 11, 26))]
    rows = build_rows(workouts, sessions, {"a1": _metrics("a1")})
    report = build_report(rows, _input())
    assert "1-й: Свежо" in report
    assert "2-й: Раскрылся" in report
    assert "Ещё 1: Хватило" in report
    # «Тело» — в своей колонке таблицы, в «Ощущения / Работа» его нет:
    # показывать одно и то же дважды не надо (ТЗ Кирилла, 04.12.2026).
    assert "Тело: Тянет" not in report
    assert "| -1 |" in report


def test_feedback_absent_is_not_zero():
    """Непроставленная оценка — не «фон»."""
    workouts = [_workout("w-1", "easy", "Пн", "2026-11-23", actual_id="a1",
                         feedback={"easy_feel": 1})]
    sessions = [_session("a1", date(2026, 11, 23))]
    rows = build_rows(workouts, sessions, {"a1": _metrics("a1")})
    report = build_report(rows, _input())
    # Тело не отмечено — прочерк, а не 0.
    assert "| 11.40 | " + DASH + " |" in report


def test_comment_in_separate_block():
    """Комментарий — отдельным списком: в колонке таблицы ему не место."""
    workouts = [_workout("w-1", "t", "Чт", "2026-11-26", actual_id="a1",
                         feedback={"comment": "После 4-го отрезка снизил темп"},
                         steps=[_step({"daniels_zone": "T"}, distance=1600.0)])]
    sessions = [_session("a1", date(2026, 11, 26))]
    rows = build_rows(workouts, sessions, {"a1": _metrics("a1")})
    report = build_report(rows, _input())
    assert "### Комментарии к тренировкам" in report
    assert "- Чт (T): После 4-го отрезка снизил темп" in report


# ------------------------------------------------------------------ статусы


def test_extra_run_outside_plan():
    """Бег вне плана — своей строкой."""
    workouts = [_workout("w-1", "easy", "Пн", "2026-11-23", actual_id="a1")]
    sessions = [
        _session("a1", date(2026, 11, 23), linked="w-1"),
        _session("a2", date(2026, 11, 24), distance_km=5.0, minutes=30,
                 unlinked=True),
    ]
    rows = build_rows(workouts, sessions, {"a1": _metrics("a1")})
    report = build_report(rows, _input())
    assert "Вне плана" in report


def test_non_run_sports_are_not_in_report():
    """Велосипед, плавание и ОФП в анализе бега не участвуют."""
    workouts = [
        _workout("w-1", "easy", "Пн", "2026-11-23", actual_id="a1"),
        _workout("w-bike", "bike", "Вт", "2026-11-24", actual_id="a2",
                 sport=Sport.BIKE, name="Велосипед"),
    ]
    sessions = [
        _session("a1", date(2026, 11, 23), linked="w-1"),
        _session("a2", date(2026, 11, 24), sport=Sport.BIKE),
    ]
    rows = build_rows(workouts, sessions, {"a1": _metrics("a1")})
    report = build_report(rows, _input())
    assert "Велосипед" not in report
    assert report.count("Выполнено") == 1


def test_rows_are_in_calendar_order():
    """Строки — по дате: неделя читается как календарь."""
    workouts = [
        _workout("w-3", "easy", "Ср", "2026-11-25", actual_id="a3"),
        _workout("w-1", "easy", "Пн", "2026-11-23", actual_id="a1"),
        _workout("w-2", "easy", "Вт", "2026-11-24", actual_id="a2"),
    ]
    sessions = [
        _session("a1", date(2026, 11, 23), linked="w-1"),
        _session("a2", date(2026, 11, 24), linked="w-2"),
        _session("a3", date(2026, 11, 25), linked="w-3"),
    ]
    metrics = {sid: _metrics(sid) for sid in ("a1", "a2", "a3")}
    rows = build_rows(workouts, sessions, metrics)
    assert [row.day for row in rows] == ["Пн", "Вт", "Ср"]


# ------------------------------------------------------------------ план недели


def test_plan_label_of_easy_workout():
    """Тип и задание — из плана тренировки."""
    workout = _workout("w-1", "easy", "Пн", "2026-11-23",
                       steps=[_step(distance=10000.0)])
    assert workout_plan_label(workout) == "E (10 км)"


def test_plan_label_of_long_workout():
    workout = _workout("w-1", "long", "Вс", "2026-11-22",
                       steps=[_step(distance=14000.0)])
    assert workout_plan_label(workout) == "L (14 км)"


def test_plan_label_of_quality_with_reps():
    """Задание повторами — «R (4×200)»."""
    workout = _workout("w-1", "r", "Пн", "2026-11-23", steps=[
        _step({"daniels_zone": "R"}, distance=200.0, reps=4, block=1, blocks=6),
    ])
    assert workout_plan_label(workout).startswith("R (")


# ------------------------------------------------------------------ след. неделя


def test_next_week_plan_is_listed():
    """Предложенная следующая неделя — её тренировки."""
    workouts = [_workout("w-1", "easy", "Пн", "2026-11-23", actual_id="a1")]
    sessions = [_session("a1", date(2026, 11, 23))]
    rows = build_rows(workouts, sessions, {"a1": _metrics("a1")})
    report = build_report(rows, _input(
        next_week_exists=True,
        next_week_number=8,
        next_phase_id="run_build",
        next_week=[
            {"day": "Пн", "letter": "E", "label": "8 км"},
            {"day": "Чт", "letter": "T", "label": "3×1600 м"},
        ],
    ))
    assert "## План на следующую неделю (Неделя 8 / Фаза 2 · Порог)" in report
    assert "- Пн: E — 8 км" in report
    assert "- Чт: T — 3×1600 м" in report


def test_missing_next_week_is_stated_explicitly():
    """Нет следующей недели — пишем прямо, а не молча."""
    workouts = [_workout("w-1", "easy", "Пн", "2026-11-23", actual_id="a1")]
    sessions = [_session("a1", date(2026, 11, 23))]
    rows = build_rows(workouts, sessions, {"a1": _metrics("a1")})
    report = build_report(rows, _input(next_week_exists=False))
    assert "## План на следующую неделю" in report
    assert "Плана на следующую неделю пока нет." in report
    assert "- Пн: E —" not in report


def test_empty_next_week_list_is_stated_explicitly():
    """Предложенная, но пустая неделя — тоже «плана нет».

    Иначе пустой блок читался бы как «неделя пустая», а это другое.
    """
    workouts = [_workout("w-1", "easy", "Пн", "2026-11-23", actual_id="a1")]
    sessions = [_session("a1", date(2026, 11, 23))]
    rows = build_rows(workouts, sessions, {"a1": _metrics("a1")})
    report = build_report(rows, _input(next_week_exists=True, next_week=[]))
    assert "Плана на следующую неделю пока нет." in report


def test_i54_report_is_derived_not_stored():
    """I54: отчёт — производное, а не источник правды.

    Он ничего не хранит и ничего не меняет: нет сущности отчёта, нет
    команды, нет поля в неделе. Всё, что он знает, — в неделе, факте,
    разборах и макро-плане.
    """
    from app.domain import entities, report

    # Отдельной сущности отчёта в модели нет.
    assert not hasattr(entities, "Report")
    assert not hasattr(entities, "WeekReport")

    # У тренировки и недели нет поля с отчётом: отчёт не хранится.
    assert "report" not in entities.Workout.__dataclass_fields__
    assert "report" not in entities.Week.__dataclass_fields__

    # Генератор — чистая функция: тот же вход — тот же выход.
    workouts = [_workout("w-1", "easy", "Пн", "2026-11-23", actual_id="a1",
                         steps=[_step(distance=10000.0)])]
    sessions = [_session("a1", date(2026, 11, 23), linked="w-1")]
    metrics = {"a1": _metrics("a1")}
    first = report.build_report(report.build_rows(workouts, sessions, metrics),
                                _input())
    second = report.build_report(report.build_rows(workouts, sessions, metrics),
                                 _input())
    assert first == second


def _time_step(role: StepRole, minutes: float = 0.0, distance: float = 0.0,
               pace: str | None = None, intent: str | None = None,
               reps: int | None = None) -> Step:
    """Шаг, заданный временем или расстоянием."""
    focus_value: dict = {}
    if pace:
        focus_value["pace_min_per_km"] = pace
    if intent:
        focus_value["intent"] = intent
    if reps:
        focus_value["set_reps"] = reps
    target_type = (TargetType.DISTANCE if distance
                   else TargetType.TIME)
    return Step(
        id="s1", role=role, sport=Sport.RUN,
        target_type=target_type,
        target_value=distance or minutes,
        focus_value=focus_value,
    )


def test_i60_plan_distance_counts_time_steps():
    """I60: плановый объём — по всем шагам, включая шаги со временем.

    Тренировка «4 км разминка + 5×3 мин в интервальном темпе + 2 км
    заминка» показывалась как «I (6 км)»: считались только шаги с
    расстоянием, а работа и отдых заданы временем и молча терялись.
    """
    steps = [_time_step(StepRole.WARMUP, distance=4000.0)]
    for _ in range(5):
        steps.append(_time_step(StepRole.WORK, minutes=3.0, pace="3:59",
                                intent="interval", reps=5))
        steps.append(_time_step(StepRole.REST, minutes=3.0, pace="5:35",
                                reps=5))
    steps.append(_time_step(StepRole.COOLDOWN, distance=2000.0))

    workout = _workout("w-1", "intervals", "Чт", "2026-11-26", steps=steps)
    # 4 км + 5×(3 мин в 3:59/км) + 5×(3 мин в 5:35/км) + 2 км ≈ 12.4 км.
    assert workout_plan_label(workout) == "I (12 км)"


def test_i60_plan_distance_of_distance_only_workout_unchanged():
    """I60: тренировка, заданная расстоянием, считается как раньше."""
    workout = _workout("w-1", "easy", "Пн", "2026-11-23",
                       steps=[_time_step(StepRole.WORK, distance=10000.0)])
    assert workout_plan_label(workout) == "E (10 км)"


def test_i64_work_spec_of_time_work_is_time_not_distance():
    """I64: работа, заданная временем, остаётся временем.

    «40 мин П-темпа» — это сорок минут работы. Раньше подпись считала
    километры всех шагов подряд и выходило «4 км»: три километра
    разминки плюс километр заминки, а сама работа пропала.
    """
    from app.domain.report import work_spec_of

    workout = _workout("w-1", "t", "Пн", "2026-11-23", steps=[
        Step(id="s1", role=StepRole.WARMUP, sport=Sport.RUN,
             target_type=TargetType.DISTANCE, target_value=3000.0,
             focus_value={}),
        Step(id="s2", role=StepRole.WORK, sport=Sport.RUN,
             target_type=TargetType.TIME, target_value=40.0,
             focus_value={"daniels_zone": "T"}),
        Step(id="s3", role=StepRole.COOLDOWN, sport=Sport.RUN,
             target_type=TargetType.DISTANCE, target_value=1000.0,
             focus_value={}),
    ])
    assert work_spec_of(workout) == "40 мин"


def test_i64_work_spec_of_composite_series_is_whole():
    """I64: составная серия показывается целиком.

    «2 × (200 м Пв + 200 м Пв + 800 м Пв)», а не «2 × 200 м»: по первому
    отрезку видно только начало серии, а делать надо всю.
    """
    from app.domain.report import work_spec_of

    def _work(rounds: int, value: float, zone: str) -> Step:
        return Step(id=f"w{rounds}", role=StepRole.WORK, sport=Sport.RUN,
                    target_type=TargetType.DISTANCE, target_value=value,
                    focus_value={"daniels_zone": zone, "set_reps": 2},
                    group="4×(200м Пв + 200м Л + 200м Пв + 400м Л + 800м Пв + 400м Л)",
                    round=rounds)

    workout = _workout("w-1", "r", "Пн", "2026-11-23", steps=[
        _work(1, 200.0, "R"),
        _work(1, 200.0, "R"),
        _work(1, 800.0, "R"),
        _work(2, 200.0, "R"),
        _work(2, 200.0, "R"),
        _work(2, 800.0, "R"),
    ])
    assert work_spec_of(workout) == "2×(200 м Пв + 200 м Пв + 800 м Пв)"
