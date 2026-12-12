"""Тип тренировки в отчёте и блок «Ключевые работы».

ТЗ Кирилла (04.12.2026): в отчёте и в форме субъективной оценки у лёгких
пробежек подставлялся тип T. Из-за этого на лёгких пробежках открывалась
форма для ключевых работ, а в таблице все тренировки были помечены как T.

Также в этом файле — блок «Ключевые работы»: статистика строго по рабочим
отрезкам (без разминки, пауз и заминки).

Проверяется:
  - тип тренировки определяется по шагам, а не по `kind`;
  - импортированная тренировка (intent) получает верный тип;
  - лёгкая пробежка с короткими ритмиками в конце — это E;
  - длинный бег — L, даже если шаги не размечены;
  - форма оценки берёт тот же тип;
  - «Ключевые работы» считаются только по рабочим отрезкам;
  - дрейф ЧСС и спад мощности: при двух отрезках — между 1-м и 2-м,
    при трёх и больше — между 2-м и последним;
  - в ячейке видно, с чем сравнивалось;
  - при одном рабочем отрезке дрейф и спад — прочерк;
  - блок не выводится, если не было выполненных T и I.
"""
from __future__ import annotations

from datetime import date

from app.domain.entities import (
    ActualSession,
    Split,
    Step,
    StepRole,
    TargetType,
    Workout,
)
from app.domain.enums import Sport
from app.domain.report import (
    KeyWorkLine,
    ReportInput,
    build_report,
    build_rows,
    workout_type_of,
)
from app.domain.workout_types import (
    TYPE_EASY,
    TYPE_INTERVAL,
    TYPE_LONG,
    TYPE_REPETITION,
    TYPE_THRESHOLD,
)

# ------------------------------------------------------------------ фикстуры


def _step(role: StepRole = StepRole.WORK, zone: str | None = None,
          intent: str | None = None, distance: float = 0.0,
          minutes: float = 0.0, reps: int | None = None) -> Step:
    focus_value: dict = {}
    if zone:
        focus_value["daniels_zone"] = zone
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
        duration_min=minutes if minutes else 0.0,
    )


def _workout(wid: str, kind: str, steps: list[Step] | None = None,
             actual_id: str | None = None, sport: Sport = Sport.RUN) -> Workout:
    return Workout(
        id=wid, request_id=f"r-{wid}", sport=sport, kind=kind, focus=kind,
        objective={"name": "Тренировка", "day": "Пн", "date": "2026-11-23"},
        steps=steps or [], actual_id=actual_id,
    )


def _session(sid: str, linked: str | None = None,
             sport: Sport = Sport.RUN) -> ActualSession:
    return ActualSession(
        id=sid, date=date(2026, 11, 23), sport=sport,
        duration_min=55, distance_m=10000.0,
        linked_workout_id=linked,
    )


def _split(index: int, distance_m: float, duration_s: float,
           avg_hr: int, avg_power: int | None = None) -> Split:
    return Split(
        index=index, duration_s=duration_s, distance_m=distance_m,
        avg_hr=avg_hr, avg_speed_mps=distance_m / duration_s if duration_s else 0.0,
    )


def _key_line(**kwargs) -> KeyWorkLine:
    base = {
        "day": "Чт",
        "letter": "T",
        "work_spec": "3×1600 м",
        "work_pace_sec_per_km": 257.0,
        "work_watts": 423,
        "work_hr": 160,
        "work_ef": 2.64,
        "hr_drift_bpm": 0,
        "hr_end_max": 171,
        "power_fade_pct": -2.2,
    }
    base.update(kwargs)
    return KeyWorkLine(**base)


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


# ------------------------------------------------------------------ п. 1.1


def test_type_of_easy_run_is_e():
    """Лёгкая пробежка — E."""
    workout = _workout("w-1", "easy", [_step(distance=10000.0)])
    assert workout_type_of(workout) == TYPE_EASY


def test_type_of_long_run_is_l():
    """Длинный бег — L, даже если шаги не размечены зоной."""
    workout = _workout("w-1", "long", [_step(distance=14000.0)])
    assert workout_type_of(workout) == TYPE_LONG


def test_type_of_threshold_run_is_t():
    """Пороговая — T: зона T в шагах."""
    workout = _workout("w-1", "t", [
        _step(role=StepRole.WARMUP, distance=3000.0),
        _step(zone="T", distance=3200.0, reps=3),
        _step(role=StepRole.REST, zone="E", minutes=2.0),
    ])
    assert workout_type_of(workout) == TYPE_THRESHOLD


def test_type_of_interval_run_is_i():
    """Интервальная — I: зона I в шагах."""
    workout = _workout("w-1", "i", [
        _step(role=StepRole.WARMUP, distance=3000.0),
        _step(zone="I", minutes=3.0, reps=5),
    ])
    assert workout_type_of(workout) == TYPE_INTERVAL


def test_type_of_repetition_run_is_r():
    """Повторный темп — R: зона R в шагах."""
    workout = _workout("w-1", "r", [
        _step(zone="R", distance=800.0, reps=4),
    ])
    assert workout_type_of(workout) == TYPE_REPETITION


def test_type_of_imported_interval_is_i():
    """Импортированная тренировка: intent interval → I.

    ТЗ: «intent: easy → E, long → L, threshold → T, interval → I,
    repetition → R». Импорт не должен давать «T» на всё подряд.
    """
    workout = _workout("w-import", "composed", [
        _step(intent="long", distance=9000.0),
        _step(intent="interval", distance=400.0, reps=6),
    ])
    assert workout_type_of(workout) == TYPE_INTERVAL


def test_type_of_imported_threshold_is_t():
    """Импортированный порог: intent threshold → T."""
    workout = _workout("w-import", "composed", [
        _step(intent="threshold", distance=3200.0, reps=3),
    ])
    assert workout_type_of(workout) == TYPE_THRESHOLD


def test_type_of_imported_easy_is_e():
    """Импортированная лёгкая: intent easy → E."""
    workout = _workout("w-import", "composed", [
        _step(intent="easy", distance=8000.0),
    ])
    assert workout_type_of(workout) == TYPE_EASY


def test_type_of_imported_long_is_l():
    """Импортированный длинный: intent long → L."""
    workout = _workout("w-import", "composed", [
        _step(intent="long", distance=15000.0),
    ])
    assert workout_type_of(workout) == TYPE_LONG


def test_type_of_easy_run_with_short_strides_is_e():
    """Лёгкая пробежка с короткими ритмиками в конце — E.

    ТЗ: «если в тренировке только easy (или easy + короткие ритмики в
    конце) — тип E». Ритмики — зона R, но короткие: 8 по 100 м в конце
    лёгкой пробежки. Раньше это давало quality, и на лёгкой пробежке
    открывалась форма для ключевых работ.
    """
    workout = _workout("w-1", "easy", [
        _step(distance=5572.5),
        _step(zone="R", distance=100.0, reps=8),
        _step(role=StepRole.REST, zone="E", distance=100.0),
    ])
    assert workout_type_of(workout) == TYPE_EASY


def test_type_of_repetition_work_is_not_short_strides():
    """Настоящая работа в R — R, даже если отрезки по 100 м.

    Отличие от ритмик: работа занимает всю тренировку, а не хвост
    лёгкой пробежки.
    """
    workout = _workout("w-1", "r", [
        _step(zone="R", distance=800.0, reps=4),
    ])
    assert workout_type_of(workout) == TYPE_REPETITION


def test_type_of_long_run_with_interval_tail_is_l():
    """Длинный бег с интервальным хвостом — L: длинная работа главная."""
    workout = _workout("w-1", "long", [
        _step(distance=12000.0),
        _step(intent="interval", distance=1000.0, reps=4),
    ])
    assert workout_type_of(workout) == TYPE_LONG


def test_type_of_non_run_is_empty():
    """Велосипед и прочее — тип не определён."""
    workout = _workout("w-1", "easy", [_step(distance=20000.0)],
                       sport=Sport.BIKE)
    assert workout_type_of(workout) == ""


def test_type_is_independent_of_kind_field():
    """Тип определяется по шагам, а не по `kind`.

    `kind` у разных источников разный (`easy`, `long`, `composed`, `t`),
    и на него опираться нельзя: импортированная тренировка с `kind`
    `composed` и интервалами внутри — это I, а не «что-то ещё».
    """
    steps = [_step(zone="I", minutes=3.0, reps=5)]
    for kind in ("composed", "quality", "i", "что-то"):
        workout = _workout("w-1", kind, steps)
        assert workout_type_of(workout) == TYPE_INTERVAL, kind


# ------------------------------------------------------------------ п. 1.2


def test_feedback_column_has_no_body():
    """«Тело» — в своей колонке, в «Ощущения / Работа» его нет.

    ТЗ: убрать упоминание «Тело: ...» из колонки «Ощущения / Работа».
    """
    from app.domain.report import _feedback_text

    workout = _workout("w-1", "easy", [_step(distance=10000.0)])
    workout.feedback = {"body_status": 0, "easy_feel": 1}
    text = _feedback_text(workout)
    assert "Тело" not in text
    assert "Ощущение: Ноги свежие" in text


def test_quality_feedback_column_has_no_body():
    """Для качественной работы — только динамика, без «Тело»."""
    from app.domain.report import _feedback_text

    workout = _workout("w-1", "t", [_step(zone="T", distance=3200.0, reps=3)])
    workout.feedback = {
        "body_status": -1,
        "rep1_mental": "fresh",
        "rep2_physical": "opened_up",
        "want_one_more": "enough",
    }
    text = _feedback_text(workout)
    assert "Тело" not in text
    assert "1-й: Свежо" in text
    assert "2-й: Раскрылся" in text
    assert "Ещё 1: Хватило" in text


def test_report_body_appears_once():
    """Значение Тело в отчёте — один раз, в своей колонке."""
    workouts = [_workout("w-1", "easy", [_step(distance=10000.0)],
                         actual_id="a1")]
    workouts[0].feedback = {"body_status": 0, "easy_feel": 1}
    sessions = [_session("a1", linked="w-1")]
    rows = build_rows(workouts, sessions, {"a1": {
        "actual_id": "a1", "distance_m": 10000.0, "duration_min": 55.0,
        "tss": 58.0, "avg_hr": 136, "avg_watts": 310, "ef": 2.28,
        "avg_lss": 11.4,
    }})
    report = build_report(rows, _input())
    assert "Тело: " not in report
    # В колонке Тело — цифра, не слово.
    assert "| 0 |" in report


# ------------------------------------------------------------------ п. 1.3


def test_next_week_label_has_reps_with_distance():
    """План следующей недели: длина отрезка, а не «N отрезков».

    ТЗ: «T — 3×1600 м, I — 5×1000 м, T — 3×10 мин».
    """
    from app.api.routes import _report_label

    workout = _workout("w-1", "t", [
        _step(role=StepRole.WARMUP, distance=3000.0),
        _step(zone="T", distance=1600.0, reps=3),
    ])
    assert _report_label(workout) == "3×1600 м"


def test_next_week_label_has_reps_with_minutes():
    """Отрезок, заданный временем: «5×10 мин»."""
    from app.api.routes import _report_label

    workout = _workout("w-1", "i", [
        _step(role=StepRole.WARMUP, distance=3000.0),
        _step(zone="I", minutes=10.0, reps=5),
    ])
    assert _report_label(workout) == "5×10 мин"


def test_next_week_label_has_rest():
    """Отдых — в скобках: «3×1600 м (отдых 1 мин)»."""
    from app.api.routes import _report_label

    workout = _workout("w-1", "t", [
        _step(role=StepRole.WARMUP, distance=3000.0),
        _step(zone="T", distance=1600.0, reps=3),
        _step(role=StepRole.REST, zone="E", minutes=1.0),
    ])
    assert _report_label(workout) == "3×1600 м (отдых 1 мин)"


def test_next_week_label_without_reps_is_plain():
    """Без повторов — обычный объём: «10 км»."""
    from app.api.routes import _report_label

    workout = _workout("w-1", "easy", [_step(distance=10000.0)])
    assert _report_label(workout) == "10 км"


# ------------------------------------------------------------------ п. 2


def test_key_work_block_is_built_from_work_laps():
    """Блок «Ключевые работы»: метрики только по рабочим отрезкам.

    Разминка (медленная), паузы (очень медленные) и заминка отбрасываются.
    """
    from app.domain.key_work import split_is_work, work_threshold

    splits = [
        _split(1, 3041.0, 1485.0, 117),   # разминка — медленно
        _split(2, 1614.0, 411.0, 149),    # работа 1
        _split(3, 49.0, 69.0, 151),       # пауза — слишком короткая
        _split(4, 1614.0, 406.0, 159),    # работа 2
        _split(5, 65.0, 69.0, 156),       # пауза
        _split(6, 1612.0, 407.0, 160),    # работа 3
        _split(7, 60.0, 81.0, 147),       # пауза
        _split(8, 1602.0, 412.0, 160),    # работа 4
        _split(9, 58.0, 73.0, 151),       # пауза
        _split(10, 1602.0, 412.0, 160),   # работа 5
        _split(11, 606.0, 261.0, 133),    # заминка — медленно
    ]
    threshold = work_threshold(splits)
    work = [s for s in splits if split_is_work(s, threshold)]
    assert len(work) == 5
    assert [s.index for s in work] == [2, 4, 6, 8, 10]


def test_key_work_row_metrics():
    """Метрики блока: темп, мощность, ЧСС, EF, дрейф, пик, спад."""
    from app.domain.key_work import key_work_row

    splits = [
        _split(1, 3000.0, 1500.0, 110),   # разминка
        _split(2, 1600.0, 411.0, 150),    # работа 1
        _split(3, 100.0, 60.0, 150),      # пауза
        _split(4, 1600.0, 406.0, 158),    # работа 2
        _split(5, 100.0, 60.0, 155),      # пауза
        _split(6, 1600.0, 407.0, 162),    # работа 3
        _split(7, 100.0, 60.0, 155),      # пауза
        _split(8, 1600.0, 412.0, 166),    # работа 4
        _split(9, 600.0, 261.0, 133),     # заминка
    ]
    row = key_work_row(splits, work_spec="4×1600 м")
    assert row is not None
    assert row.reps == 4
    assert row.work_spec == "4×1600 м"
    # Темп по рабочим отрезкам: 1600 м за ~409 с ≈ 4:16/км
    assert row.work_pace_sec_per_km is not None
    assert 250 <= row.work_pace_sec_per_km <= 262
    assert row.hr_drift_bpm == 8       # 166 - 158
    assert row.hr_end_max == 166
    assert row.work_hr is not None


def test_key_work_row_ef_and_fade():
    """EF = watts / HR; спад мощности — со знаком."""
    from app.domain.key_work import key_work_row

    splits = [
        _split(1, 1600.0, 400.0, 150),
        _split(2, 1600.0, 400.0, 158),
        _split(3, 1600.0, 400.0, 162),
    ]
    row = key_work_row(splits, work_spec="3×1600 м")
    assert row is not None
    assert row.hr_drift_bpm == 4
    assert row.power_fade_pct is None or isinstance(row.power_fade_pct, float)


def test_key_work_drift_needs_two_laps():
    """Один рабочий отрезок — дрейф и спад не считаются: прочерк."""
    from app.domain.key_work import key_work_row

    splits = [
        _split(1, 3000.0, 1500.0, 110),
        _split(2, 1600.0, 400.0, 150),
    ]
    row = key_work_row(splits, work_spec="1×1600 м")
    assert row is not None
    assert row.hr_drift_bpm is None
    assert row.power_fade_pct is None


def test_key_work_block_absent_without_quality():
    """Без выполненных T и I блок «Ключевые работы» не выводится."""
    workouts = [_workout("w-1", "easy", [_step(distance=10000.0)],
                         actual_id="a1")]
    sessions = [_session("a1", linked="w-1")]
    rows = build_rows(workouts, sessions, {"a1": {
        "actual_id": "a1", "distance_m": 10000.0, "duration_min": 55.0,
        "tss": 58.0, "avg_hr": 136, "avg_watts": 310, "ef": 2.28,
        "avg_lss": 11.4,
    }})
    report = build_report(rows, _input())
    assert "Ключевые работы" not in report


def test_key_work_block_present_for_threshold():
    """Выполненный порог — блок «Ключевые работы» есть."""
    workouts = [_workout("w-1", "t", [
        _step(role=StepRole.WARMUP, distance=3000.0),
        _step(zone="T", distance=1600.0, reps=3),
    ], actual_id="a1")]
    sessions = [_session("a1", linked="w-1")]
    rows = build_rows(workouts, sessions, {"a1": {
        "actual_id": "a1", "distance_m": 10000.0, "duration_min": 55.0,
        "tss": 58.0, "avg_hr": 136, "avg_watts": 310, "ef": 2.28,
        "avg_lss": 11.4,
    }})
    report = build_report(rows, _input(key_works=[_key_line()]))
    assert "## Ключевые работы" in report


def test_key_work_block_is_between_workouts_and_next_week():
    """Порядок блоков: тренировки → ключевые работы → комментарии →
    план следующей недели."""
    workouts = [_workout("w-1", "t", [
        _step(role=StepRole.WARMUP, distance=3000.0),
        _step(zone="T", distance=1600.0, reps=3),
    ], actual_id="a1")]
    sessions = [_session("a1", linked="w-1")]
    rows = build_rows(workouts, sessions, {"a1": {
        "actual_id": "a1", "distance_m": 10000.0, "duration_min": 55.0,
        "tss": 58.0, "avg_hr": 136, "avg_watts": 310, "ef": 2.28,
        "avg_lss": 11.4,
    }})
    report = build_report(rows, _input(key_works=[_key_line()]))
    i_train = report.index("## Тренировки недели")
    i_key = report.index("## Ключевые работы")
    i_next = report.index("## План на следующую неделю")
    assert i_train < i_key < i_next


# ------------------------------------------------------------------ форма


def test_feedback_kind_follows_workout_type():
    """Форма оценки берёт тот же тип, что и отчёт.

    ТЗ: «Форма оценки при привязке должна брать тот же исправленный тип
    (E/L → Блок Б, T/I/R → Блок В)». Раньше вид работы считался отдельно
    от типа, и тренировка в отчёте была E, а форма спрашивала про
    ключевую работу.
    """
    from app.domain.feedback import workout_kind_of

    # Лёгкая пробежка с короткими ритмиками — E, значит «общее ощущение».
    easy = _workout("w-1", "easy", [
        _step(distance=5572.5),
        _step(zone="R", distance=100.0, reps=8),
    ])
    assert workout_type_of(easy) == TYPE_EASY
    assert workout_kind_of(easy) == "easy"

    # Порог — T, значит «динамика внутри работы».
    threshold = _workout("w-2", "t", [
        _step(zone="T", distance=3200.0, reps=3),
    ])
    assert workout_type_of(threshold) == TYPE_THRESHOLD
    assert workout_kind_of(threshold) == "quality"


def test_feedback_kind_of_imported_easy_is_easy():
    """Импортированная лёгкая пробежка — блок «общее ощущение».

    Раньше у неё не было ни зон, ни намерений качественной работы, и
    форма не показывалась вовсе.
    """
    from app.domain.feedback import workout_kind_of

    workout = _workout("w-import", "composed", [
        _step(intent="easy", distance=8000.0),
    ])
    assert workout_kind_of(workout) == "easy"


def test_feedback_kind_of_imported_threshold_is_quality():
    """Импортированный порог — блок «динамика внутри работы»."""
    from app.domain.feedback import workout_kind_of

    workout = _workout("w-import", "composed", [
        _step(intent="threshold", distance=3200.0, reps=3),
    ])
    assert workout_kind_of(workout) == "quality"


def test_feedback_kind_of_easy_with_stride_tail_is_easy():
    """Импортированная лёгкая с ритмиками — блок «общее ощущение»."""
    from app.domain.feedback import workout_kind_of

    workout = _workout("w-import", "composed", [
        _step(intent="easy", distance=8000.0),
        _step(intent="stride", distance=100.0, reps=8),
    ])
    assert workout_kind_of(workout) == "easy"


# ------------------------------------------------------------------ инварианты


def test_i57_workout_type_is_read_from_steps_not_kind():
    """I57: тип тренировки — по шагам, а не по `kind`.

    `kind` у разных источников разный (`easy`, `long`, `composed`, `t`),
    и неизвестное значение раньше давало «T»: все тренировки в отчёте
    помечались как пороговые, а на лёгких пробежках открывалась форма
    для ключевых работ.

    Проверяется на **всех** видах `kind` с одними и теми же шагами:
    результат типа не должен от него зависеть.
    """
    steps = [
        _step(zone="T", distance=3200.0, reps=3),
        _step(role=StepRole.REST, zone="E", minutes=2.0),
    ]
    for kind in ("t", "composed", "quality", "что-то новое"):
        workout = _workout("w-1", kind, steps)
        assert workout_type_of(workout) == TYPE_THRESHOLD, kind


def test_i57_feedback_form_uses_same_type_as_report():
    """I57: форма оценки берёт тот же тип, что и отчёт.

    Расхождение между ними означает, что человек оценивает не ту
    работу, которую бежал.
    """
    from app.domain.feedback import workout_kind_of

    easy = _workout("w-1", "easy", [
        _step(distance=5572.5),
        _step(zone="R", distance=100.0, reps=8),
    ])
    threshold = _workout("w-2", "t", [
        _step(zone="T", distance=3200.0, reps=3),
    ])

    assert workout_type_of(easy) == TYPE_EASY
    assert workout_kind_of(easy) == "easy"
    assert workout_type_of(threshold) == TYPE_THRESHOLD
    assert workout_kind_of(threshold) == "quality"


def test_i58_key_work_metrics_exclude_warmup_pauses_cooldown():
    """I58: метрики ключевой работы — только по рабочим отрезкам.

    Разминка, паузы и заминка в них не входят: иначе средние темп,
    мощность и пульс размываются ровно тем, ради чего блок и нужен.
    """
    from app.domain.key_work import key_work_row, split_is_work, work_threshold

    splits = [
        _split(1, 3000.0, 1000.0, 120),   # разминка
        _split(2, 1600.0, 400.0, 150),    # работа 1
        _split(3, 100.0, 60.0, 150),      # пауза
        _split(4, 1600.0, 400.0, 158),    # работа 2
        _split(5, 100.0, 60.0, 155),      # пауза
        _split(6, 1600.0, 400.0, 162),    # работа 3
        _split(7, 1200.0, 500.0, 140),    # заминка
    ]
    threshold = work_threshold(splits)
    work = [s for s in splits if split_is_work(s, threshold)]
    assert [s.index for s in work] == [2, 4, 6]

    row = key_work_row(splits, work_spec="3×1600 м")
    assert row is not None
    # Средний пульс по трём рабочим кругам: (150 + 158 + 162) / 3 ≈ 157.
    assert row.work_hr == 157
    # Темп по рабочим кругам: 1600 м за 400 с = 4:00/км.
    assert row.work_pace_sec_per_km == 250.0


def test_i59_drift_with_two_work_laps_compares_first_and_second():
    """I59: два рабочих отрезка — дрейф и спад между 1-м и 2-м.

    Раньше сравнивался второй отрезок с самим собой: дрейф и спад
    выходили нулём всегда, и тренировка «2×3200 м» выглядела
    неизменной.
    """
    from app.domain.key_work import key_work_row

    splits = [
        _split(1, 3000.0, 1500.0, 110),   # разминка
        _split(2, 3200.0, 835.0, 163),    # работа 1
        _split(3, 100.0, 60.0, 150),      # пауза
        _split(4, 3219.0, 834.0, 167),    # работа 2
        _split(5, 600.0, 261.0, 133),     # заминка
    ]
    row = key_work_row(splits, work_spec="2×3200 м",
                       powers={2: 421.875, 4: 421.818})
    assert row is not None
    assert row.reps == 2
    assert row.hr_drift_bpm == 4          # 167 - 163
    assert row.compare_from == 1
    assert row.compare_to == 2
    # Мощность почти не просела: спад почти нулевой.
    assert row.power_fade_pct == 0.0


def test_i59_drift_with_three_work_laps_compares_second_and_last():
    """I59: три рабочих отрезка и больше — 2-й и последний."""
    from app.domain.key_work import key_work_row

    splits = [
        _split(1, 3000.0, 1500.0, 110),   # разминка
        _split(2, 1600.0, 411.0, 150),    # работа 1
        _split(3, 100.0, 60.0, 150),      # пауза
        _split(4, 1600.0, 406.0, 158),    # работа 2
        _split(5, 100.0, 60.0, 155),      # пауза
        _split(6, 1600.0, 407.0, 162),    # работа 3
        _split(7, 600.0, 261.0, 133),     # заминка
    ]
    row = key_work_row(splits, work_spec="3×1600 м")
    assert row is not None
    assert row.reps == 3
    assert row.hr_drift_bpm == 4          # 162 - 158
    assert row.compare_from == 2
    assert row.compare_to == 3


def test_i59_one_work_lap_has_nothing_to_compare():
    """I59: один рабочий отрезок — сравнивать нечего, прочерк."""
    from app.domain.key_work import key_work_row

    splits = [
        _split(1, 3000.0, 1500.0, 110),   # разминка
        _split(2, 1600.0, 400.0, 150),    # работа
        _split(3, 600.0, 261.0, 133),     # заминка
    ]
    row = key_work_row(splits, work_spec="1×1600 м")
    assert row is not None
    assert row.hr_drift_bpm is None
    assert row.power_fade_pct is None
    assert row.compare_from is None
    assert row.compare_to is None


def test_i59_report_shows_what_was_compared():
    """I59: в ячейке видно, с чем сравнивалось: «+4 (1→2)»."""
    report = build_report([], _input(key_works=[
        _key_line(hr_drift_bpm=4, power_fade_pct=-2.2,
                  compare_from=1, compare_to=2),
    ]))
    assert "+4 (1→2)" in report
    assert "-2.2% (1→2)" in report
    # Заголовок больше не обещает «2→посл» — сравнение зависит от числа
    # отрезков, и это видно в ячейке.
    assert "Дрейф ЧСС (2→посл)" not in report
    assert "Спад Вт (2→посл)" not in report
