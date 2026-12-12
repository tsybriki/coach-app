"""Тесты метрик формы.

Метрики: объём в зонах пульса, темп в зоне, нагрузка (TSS), форма,
мощность, жёсткость ног, EF, каденция. Плюс недельный агрегат.

Имена тестов — по смыслу, не по номерам инвариантов: метрики новые,
инвариантов на них нет.
"""
from __future__ import annotations

from datetime import date

import pytest

from app.domain.entities import ActualSession, Split, WorkoutDetail
from app.domain.enums import FactSource, Sport
from app.domain.metrics import (
    average_lss,
    average_power,
    cadence_in_work,
    estimate_ftp,
    pace_in_zone,
    power_efficiency,
    tss_from_power,
    week_metrics,
    workout_metrics,
)


def make_detail(**kw) -> WorkoutDetail:
    """Разбор тренировки — с заданными величинами."""
    detail = WorkoutDetail(
        actual_id="a1",
        source=FactSource.GARMIN,
        duration_s=3600.0,
        elapsed_s=3600.0,
        distance_m=10000.0,
        avg_hr=140,
        avg_cadence=80,
    )
    for key, value in kw.items():
        setattr(detail, key, value)
    return detail


def make_session(**kw) -> ActualSession:
    """Факт тренировки — с заданными величинами."""
    base = ActualSession(
        id="a1",
        date=date(2026, 10, 15),
        sport=Sport.RUN,
        duration_min=60,
        distance_m=10000.0,
        hr_avg=140,
    )
    for key, value in kw.items():
        setattr(base, key, value)
    return base


# ------------------------------------------------------------------ зоны


def test_zone_minutes_are_read_from_detail():
    """Метрики 1–3: минуты в зонах пульса — из разбора."""
    detail = make_detail(hr_zone_minutes={
        "Z1": 10.0, "Z2": 30.0, "Z3": 12.0, "Z4": 5.0,
        "Z5": 3.0, "Z6": 1.0, "Z7": 2.0,
    })

    metrics = workout_metrics(detail=detail, session=make_session())

    assert metrics.z2_min == 30.0
    assert metrics.z3_min == 12.0
    assert metrics.z4_min == 5.0
    # Интенсивность — Z5–Z7 вместе.
    assert metrics.hi_min == 6.0


def test_metrics_without_detail_have_no_zones():
    """Без разбора метрик нет — а не нули."""
    metrics = workout_metrics(detail=None, session=make_session())

    assert metrics.z2_min is None
    assert metrics.z3_min is None
    assert metrics.hi_min is None
    assert metrics.workout_counted is False


def test_empty_zone_is_none_not_zero():
    """Зона, в которой тренировки не было, — `None`, а не ноль.

    Ноль означал бы «было 0 минут в зоне», а `None` — «не знаем».
    """
    detail = make_detail(hr_zone_minutes={"Z2": 30.0})

    metrics = workout_metrics(detail=detail, session=make_session())

    assert metrics.z2_min == 30.0
    assert metrics.z3_min is None


# ------------------------------------------------------------------ темп в зоне


def test_pace_in_zone_uses_only_running_seconds():
    """Метрика 5: темп в Z2 — по секундным рядам, без отдыха.

    Разминка (пульс 110) и работа (пульс 160) в ответ не входят:
    иначе «темп на пульсе до 135» отвечал бы на другой вопрос.
    """
    detail = make_detail(
        hr_zone_minutes={"Z1": 10.0, "Z2": 20.0, "Z3": 10.0},
        series_hr=[(0, 110), (60, 128), (120, 128), (180, 160)],
        series_distance=[(0, 0.0), (60, 200.0), (120, 400.0), (180, 450.0)],
        series_cadence=[(0, 78), (60, 82), (120, 82), (180, 84)],
    )

    pace = pace_in_zone(detail, "Z2", {"Z2": 20.0})

    # 200 м за 60 с в Z2 → 300 с/км
    assert pace == pytest.approx(300.0)


def test_pace_in_zone_excludes_rest():
    """Отдых внутри зоны не считается: человек стоял, а не бежал.

    Без отсева по каденции «темп в Z2» показывал бы темп трубки.
    """
    detail = make_detail(
        hr_zone_minutes={"Z2": 20.0},
        series_hr=[(0, 125), (60, 125), (120, 125)],
        series_distance=[(0, 0.0), (60, 5.0), (120, 205.0)],
        series_cadence=[(0, 80), (60, 40), (120, 80)],
    )

    pace = pace_in_zone(detail, "Z2", {"Z2": 20.0})

    # Первые 60 с — стоял (каденция 40), в счёт не идут.
    # Осталось 200 м за 60 с → 300 с/км
    assert pace == pytest.approx(300.0)


def test_pace_in_zone_is_none_when_zone_absent():
    """Зоны не было — темпа нет."""
    detail = make_detail(series_hr=[(0, 128), (60, 128)],
                         series_distance=[(0, 0.0), (60, 200.0)])

    assert pace_in_zone(detail, "Z2", {"Z1": 10.0}) is None


def test_pace_in_zone_is_none_without_series():
    """Без рядов темп не посчитать."""
    assert pace_in_zone(make_detail(), "Z2", {"Z2": 10.0}) is None


# ------------------------------------------------------------------ TSS


def test_tss_follows_training_peaks_formula():
    """Метрика 8: TSS = (часы × NP × IF) / FTP × 100.

    Час при NP = FTP даёт TSS 100 — это определение.
    """
    tss = tss_from_power(elapsed_s=3600.0, normalized_power_w=250.0, ftp_w=250.0)

    assert tss == pytest.approx(100.0)


def test_tss_scales_with_intensity():
    """Половинная интенсивность — половина нагрузки."""
    easy = tss_from_power(elapsed_s=3600.0, normalized_power_w=200.0, ftp_w=250.0)
    hard = tss_from_power(elapsed_s=3600.0, normalized_power_w=250.0, ftp_w=250.0)

    assert easy == pytest.approx(64.0)
    assert hard == pytest.approx(100.0)


def test_tss_scales_with_duration():
    """Два часа дают вдвое больше нагрузки, чем час."""
    one_hour = tss_from_power(elapsed_s=3600.0, normalized_power_w=250.0, ftp_w=250.0)
    two_hours = tss_from_power(elapsed_s=7200.0, normalized_power_w=250.0, ftp_w=250.0)

    assert two_hours == pytest.approx(2 * one_hour)


def test_tss_without_ftp_is_none():
    """Без FTP нагрузку не посчитать — метрика не появляется.

    Подставлять выдуманный порог нельзя: получится правдоподобная
    цифра, которой никто не мерил.
    """
    assert tss_from_power(3600.0, 250.0, None) is None
    assert tss_from_power(3600.0, 250.0, 0) is None


def test_metrics_have_no_tss_without_ftp():
    """Тренировка без FTP в профиле — без нагрузки."""
    detail = make_detail(hr_zone_minutes={"Z2": 30.0},
                          normalized_power_w=250.0)

    metrics = workout_metrics(detail=detail, session=make_session(), ftp_w=None)

    assert metrics.tss is None
    assert metrics.intensity_factor is None


def test_metrics_have_tss_with_ftp():
    """С FTP нагрузка считается."""
    detail = make_detail(hr_zone_minutes={"Z2": 30.0},
                          normalized_power_w=250.0)

    metrics = workout_metrics(detail=detail, session=make_session(), ftp_w=250.0)

    assert metrics.tss == pytest.approx(100.0)
    assert metrics.intensity_factor == pytest.approx(1.0)


# ------------------------------------------------------------------ форма


def test_vo2max_comes_from_fact():
    """Метрика 11: форма — из факта Garmin."""
    metrics = workout_metrics(
        detail=make_detail(), session=make_session(vo2max=51.0))

    assert metrics.vo2max == 51.0


def test_ef_is_power_over_heart_rate():
    """EF: ватт на уд/мин.

    Все величины отчёта считаются в разборе тренировки. Раньше в домене
    была «эффективность формы» (темп по форме ÷ фактический темп) —
    другая величина, и она удалена: две «эффективности» в одном отчёте
    разъезжались бы.
    """
    detail = make_detail(avg_hr=136, series_power=[(0, 300), (15, 320)])

    metrics = workout_metrics(detail=detail, session=make_session())

    assert metrics.avg_watts == 310
    assert metrics.ef == pytest.approx(310 / 136, abs=0.01)


def test_ef_is_none_without_power():
    """Без мощности EF не считается: это отношение."""
    detail = make_detail(avg_hr=136, series_power=[])

    metrics = workout_metrics(detail=detail, session=make_session())

    assert metrics.ef is None
    assert metrics.avg_watts is None


def test_ef_is_none_without_heart_rate():
    """Без пульса EF не считается: делить на пустое — значит выдумать.

    Пульс берётся из разбора, а если там его нет — из факта Garmin.
    Если нет и там, EF не считается.
    """
    detail = make_detail(avg_hr=None, series_power=[(0, 310)])

    metrics = workout_metrics(
        detail=detail, session=make_session(hr_avg=None))

    assert metrics.ef is None


def test_ef_uses_heart_rate_from_fact():
    """Пульс из факта Garmin — тоже пульс.

    Разбор может не отдать средний пульс, а факт его знает: пульс нужен
    для EF, и выбрасывать его из-за разбора незачем.
    """
    detail = make_detail(avg_hr=None, series_power=[(0, 310)])

    metrics = workout_metrics(
        detail=detail, session=make_session(hr_avg=140))

    assert metrics.ef == pytest.approx(310 / 140, abs=0.01)


def test_power_efficiency_helper_directly():
    """Проверка самого правила."""
    assert power_efficiency(310, 136) == pytest.approx(310 / 136)
    assert power_efficiency(None, 136) is None
    assert power_efficiency(310, None) is None
    assert power_efficiency(0, 136) is None


def test_average_power_ignores_zeros():
    """Нули — не данные: на остановках датчик пишет ноль.

    Среднее по нулям было бы ниже настоящего: остановка не значит,
    что человек не работал.
    """
    detail = make_detail(series_power=[(0, 0), (15, 300), (30, 320)])

    assert average_power(detail) == 310


def test_average_power_is_none_without_series():
    """Без ряда мощности средней нет."""
    assert average_power(make_detail(series_power=[])) is None


def test_average_lss_from_series():
    """Жёсткость ног — средняя по ряду датчика."""
    detail = make_detail(series_lss=[(0, 11.0), (15, 12.0)])

    assert average_lss(detail) == 11.5


def test_average_lss_is_none_without_series():
    """Без ряда жёсткости средней нет."""
    assert average_lss(make_detail(series_lss=[])) is None


# ------------------------------------------------------------------ каденция


def test_cadence_in_work_excludes_warmup():
    """Метрика 14: каденция в рабочей части — без разминки.

    Сплит с пульсом 100 — разминка, в счёт не идёт.
    """
    detail = make_detail(splits=[
        Split(index=1, duration_s=600.0, distance_m=2500.0, avg_hr=100,
              avg_cadence=60),
        Split(index=2, duration_s=600.0, distance_m=2500.0, avg_hr=150,
              avg_cadence=82),
        Split(index=3, duration_s=600.0, distance_m=2500.0, avg_hr=155,
              avg_cadence=86),
    ])

    assert cadence_in_work(detail) == 84


def test_cadence_work_is_none_without_splits():
    """Без сплитов каденции в работе нет."""
    assert cadence_in_work(make_detail()) is None


def test_cadence_avg_comes_from_detail():
    """Средняя каденция — из разбора."""
    metrics = workout_metrics(detail=make_detail(avg_cadence=79),
                              session=make_session())

    assert metrics.cadence_avg == 79


# ------------------------------------------------------------------ неделя


def test_week_metrics_sum_zones_and_tss():
    """Метрики недели — сумма по тренировкам."""
    first = workout_metrics(
        detail=make_detail(hr_zone_minutes={"Z2": 30.0, "Z3": 10.0},
                           normalized_power_w=250.0),
        session=make_session(id="a1"), ftp_w=250.0)
    second = workout_metrics(
        detail=make_detail(hr_zone_minutes={"Z2": 20.0, "Z3": 5.0},
                           normalized_power_w=200.0),
        session=make_session(id="a2"), ftp_w=250.0)

    week = week_metrics("W1", [first, second], vo2max_values=[51.0, 50.0])

    assert week.z2_min == 50.0
    assert week.z3_min == 15.0
    assert week.tss == pytest.approx(100.0 + 64.0)
    assert week.vo2max == pytest.approx(50.5)
    assert week.workouts_counted == 2


def test_week_metrics_are_empty_without_details():
    """Неделя без разборов — нули, а не выдумки."""
    week = week_metrics("W1", [])

    assert week.z2_min == 0.0
    assert week.tss == 0.0
    assert week.pace_z2_sec_per_km is None
    assert week.workouts_counted == 0


def test_workout_metrics_carry_session_date():
    """Дата факта едет в метрики — по ней строка «воскресенье 13 км»."""
    metrics = workout_metrics(
        detail=make_detail(),
        session=make_session(date=date(2026, 11, 8)),
    )

    assert metrics.date == "2026-11-08"
    assert metrics.as_dict()["date"] == "2026-11-08"


def test_week_metrics_sort_workouts_by_date():
    """Тренировки недели — от самой старой к самой новой.

    Порядок задаёт сервер: клиент своей арифметикой календарь не знает.
    """
    later = workout_metrics(
        detail=make_detail(),
        session=make_session(id="a2", date=date(2026, 11, 10)),
    )
    earlier = workout_metrics(
        detail=make_detail(),
        session=make_session(id="a1", date=date(2026, 11, 8)),
    )

    week = week_metrics("W1", [later, earlier])

    dates = [item["date"] for item in week.per_workout]
    assert dates == ["2026-11-08", "2026-11-10"]


def test_week_metrics_keep_workouts_without_date_at_the_end():
    """Без даты тренировка идёт в конец — но не теряется."""
    dated = workout_metrics(
        detail=make_detail(),
        session=make_session(id="a2", date=date(2026, 11, 8)),
    )
    undated = workout_metrics(detail=make_detail(), session=None)

    week = week_metrics("W1", [undated, dated])

    dates = [item["date"] for item in week.per_workout]
    assert dates == ["2026-11-08", None]


def test_week_pace_in_z2_is_weighted_by_distance():
    """Темп недели в Z2 — средневзвешенный по расстоянию.

    «65 км лёгких» и «65 км в пороге» — разные недели, и сумма минут
    в Z2 этого различия не показывает. Показывает темп.
    """
    first = workout_metrics(
        detail=make_detail(hr_zone_minutes={"Z2": 30.0},
                           distance_m=10000.0),
        session=make_session(id="a1"))
    first.pace_z2_sec_per_km = 300.0
    second = workout_metrics(
        detail=make_detail(hr_zone_minutes={"Z2": 10.0},
                           distance_m=1000.0),
        session=make_session(id="a2"))
    second.pace_z2_sec_per_km = 240.0

    week = week_metrics("W1", [first, second])

    # (300×10 + 240×1) / 11
    assert week.pace_z2_sec_per_km == pytest.approx((3000.0 + 240.0) / 11.0)


def test_week_metrics_average_power_and_ef():
    """Мощность, жёсткость и EF недели — средние по тренировкам."""
    first = workout_metrics(
        detail=make_detail(avg_hr=136,
                           series_power=[(0, 310)],
                           series_lss=[(0, 11.4)]),
        session=make_session(id="a1"))
    second = workout_metrics(
        detail=make_detail(avg_hr=140,
                           series_power=[(0, 330)],
                           series_lss=[(0, 11.6)]),
        session=make_session(id="a2"))

    week = week_metrics("W1", [first, second])

    assert week.avg_watts == pytest.approx(320.0)
    assert week.avg_lss == pytest.approx(11.5)
    assert week.ef == pytest.approx((310 / 136 + 330 / 140) / 2)


def test_week_metrics_expose_form_pace_and_gap():
    """Темп по форме и отставание от него — читаемое представление
    эффективности: «форма 4:22, факт 5:52»."""
    metr = workout_metrics(detail=make_detail(duration_s=2600.0,
                                              distance_m=5200.0),
                            session=make_session(),
                            vdot_pace_sec_per_km=262.0)

    assert metr.form_pace_sec_per_km == 262.0
    assert metr.pace_gap_sec_per_km is not None
    assert metr.pace_gap_sec_per_km > 0, 'факт медленнее формы — разница положительна'

    data = metr.as_dict()
    assert data['form_pace'] == '4:22 на км'
    assert data['pace_gap_sec_per_km'] is not None


def test_week_metrics_average_form_pace():
    """Темп по форме на уровне недели — средний по тренировкам."""
    first = workout_metrics(detail=make_detail(duration_s=2600.0,
                                              distance_m=5200.0),
                            session=make_session(),
                            vdot_pace_sec_per_km=262.0)
    second = workout_metrics(detail=make_detail(duration_s=2600.0,
                                               distance_m=5200.0),
                             session=make_session(),
                             vdot_pace_sec_per_km=272.0)

    week = week_metrics(week_id='W4', per_workout=[first, second])

    assert week.form_pace_sec_per_km == 267.0
    assert week.as_dict()['form_pace'] == '4:27 на км'


def test_week_metrics_dict_has_all_fields():
    """В ответе API — все метрики, даже пустые."""
    week = week_metrics("W1", [])

    data = week.as_dict()

    for key in ("z2_min", "z3_min", "z4_min", "hi_min", "tss",
                "pace_z2_sec_per_km", "pace_z2", "vo2max", "avg_watts",
                "avg_lss", "ef", "cadence_avg", "cadence_work",
                "workouts_counted"):
        assert key in data, f"нет метрики {key}"


def test_workout_metrics_dict_has_all_fields():
    """Метрики тренировки — те же поля."""
    metrics = workout_metrics(detail=make_detail(), session=make_session())

    data = metrics.as_dict()

    for key in ("actual_id", "date", "z2_min", "z3_min", "z4_min", "hi_min",
                "pace_z2_sec_per_km", "pace_z2", "tss", "intensity_factor",
                "normalized_power_w", "vo2max", "avg_watts",
                "avg_lss", "ef", "cadence_avg", "cadence_work", "zones"):
        assert key in data, f"нет метрики {key}"


# ------------------------------------------------------------------ инварианты


def test_i46_metrics_need_fit_detail():
    """I46: метрики формы — только из разбора FIT.

    Без разбора метрик нет: пустое значение честнее выдуманного.
    """
    metrics = workout_metrics(detail=None, session=make_session())

    assert metrics.workout_counted is False
    assert metrics.z2_min is None
    assert metrics.pace_z2_sec_per_km is None
    assert metrics.tss is None


def test_i47_tss_needs_ftp():
    """I47: нагрузка — только при заданном FTP."""
    detail = make_detail(normalized_power_w=300.0)

    without = workout_metrics(detail=detail, session=make_session(), ftp_w=None)
    with_ftp = workout_metrics(detail=detail, session=make_session(),
                              ftp_w=411.0)

    assert without.tss is None
    assert with_ftp.tss is not None
    assert with_ftp.tss > 0


def test_i48_pace_in_zone_excludes_rest():
    """I48: темп в зоне — без отдыха."""
    detail = make_detail(
        hr_zone_minutes={"Z2": 20.0},
        series_hr=[(0, 125), (60, 125), (120, 125)],
        series_distance=[(0, 0.0), (60, 5.0), (120, 205.0)],
        series_cadence=[(0, 80), (60, 40), (120, 80)],
    )

    # 60 с стоял (каденция 40) — в счёт не идут. Осталось 200 м за 60 с.
    assert pace_in_zone(detail, "Z2", {"Z2": 20.0}) == pytest.approx(300.0)


def test_ftp_estimate_is_p95_of_power():
    """Оценка FTP — 95-й перцентиль мощности.

    Максимум занижен пиками, среднее занижено тем, что в тренировке
    много лёгкого.
    """
    detail = make_detail(series_power=[(i, 200) for i in range(0, 200)]
                         + [(200 + i, 400) for i in range(0, 20)])

    estimate = estimate_ftp([detail])

    assert estimate == 400.0


def test_ftp_estimate_without_power_is_none():
    """Без мощности порог не оценить."""
    assert estimate_ftp([make_detail()]) is None


def test_i61_tss_over_ceiling_is_recomputed_by_actual_duration():
    """I61: нагрузка выше физического потолка — пересчёт по факту.

    Лёгкая пробежка 39 минут с паузой внутри получила TSS 121: в
    elapsed от старта до финиша попала пауза без данных, и нагрузка
    посчиталась за 110 минут. Значение выше 1.8 TSS на минуту
    пересчитывается по фактической длительности тренировки.
    """
    detail = make_detail(
        duration_s=2323.0,     # 38.7 минуты реального бега
        elapsed_s=6584.0,      # 109.7 минуты от старта до финиша
        series_power=[(i * 15, 331) for i in range(155)],
    )
    metrics = workout_metrics(detail, ftp_w=411.0)
    assert metrics.tss is not None
    assert metrics.tss < 1.8 * (2323.0 / 60.0)
    assert 40.0 <= metrics.tss <= 50.0


def test_i61_normal_workout_keeps_its_load():
    """I61: обычная тренировка — нагрузка не трогается."""
    detail = make_detail(
        duration_s=3600.0,
        elapsed_s=3600.0,
        series_power=[(i * 15, 331) for i in range(240)],
    )
    metrics = workout_metrics(detail, ftp_w=411.0)
    assert metrics.tss is not None
    # Час при NP 331 и FTP 411: IF 0.81 → TSS ≈ 65.
    assert 60.0 <= metrics.tss <= 70.0


def test_i61_heavy_workout_keeps_its_load():
    """I61: тяжёлая тренировка — нагрузка не уменьшается.

    Пересчёт по длительности имеет смысл, только если в elapsed была
    пауза. Если пересчёт ничего не дал, тренировка действительно
    тяжёлая, и значение остаётся как есть.
    """
    detail = make_detail(
        duration_s=3600.0,
        elapsed_s=3600.0,
        series_power=[(i * 15, 430) for i in range(240)],
    )
    metrics = workout_metrics(detail, ftp_w=411.0)
    assert metrics.tss is not None
    assert metrics.tss > 100.0
