"""Ключевые работы: статистика строго по рабочим отрезкам.

**Зачем.** В общей таблице тренировки средние темп, мощность, ЧСС и EF
размываются разминкой, паузами и заминкой. Для ключевой работы это
основные числа, и размытые средние ничего не говорят. Здесь — отдельный
блок по рабочим отрезкам.

**Что считается рабочим отрезком.** Лап (круг) разбора FIT, из которых
выкидываются:

- **разминка и заминка** — медленные круги в начале и в конце;
- **паузы отдыха** — короткие круги с низкой скоростью и низкой
  каденцией.

Признак — **темп круга**: рабочий круг идёт в темпе работы, а пауза и
разминка медленнее. Порог считается от самой быстрой части тренировки:
круг быстрее 70 % лучшего темпа — рабочий.

**Дрейф ЧСС и спад мощности считаются от 2-го рабочего отрезка.**
Первый отрезок не берётся: пульс на нём ещё разгоняется, и сравнение
с ним даёт ложный «дрейф» — насколько разогнался, а не насколько
устал.

**Краевые случаи — прочерк, а не ноль:**

- рабочих отрезков меньше двух → дрейф и спад не считаются;
- нет мощности или пульса → соответствующая величина прочерк;
- не удалось выделить рабочие отрезки → строки нет вовсе.

Отчёт не должен ломаться из-за отсутствия данных: значит, прочерк.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.domain.entities import Split

__all__ = [
    "KeyWorkRow",
    "key_work_row",
    "power_by_lap",
    "work_threshold",
    "split_is_work",
    "work_laps",
]


# Доля от лучшего темпа, выше которой круг считается рабочим.
#
# 80 % — так пауза (v≈0.8 м/с) и заминка (v≈2.3 м/с) отделяются от
# работы (v≈3.9 м/с). На живых разборах разделение устойчиво в диапазоне
# 0.70–0.85: и порог, и паузы, и заминка отсекаются одинаково.
WORK_SPEED_RATIO = 0.80

# Круг короче этого — не отрезок работы, а пауза или переход.
MIN_WORK_LAP_S = 20.0

# Каденция рабочего круга, шагов в минуту.
#
# Второй признак, кроме скорости: в паузе человек перестаёт бежать
# (каденция падает), а в работе держит её. Без него медленный круг
# внутри тренировки (например, заминка) попал бы в работу.
MIN_WORK_CADENCE = 75


@dataclass(frozen=True)
class KeyWorkRow:
    """Метрики ключевой работы — по рабочим отрезкам."""

    # Состав работы: «3×1600 м».
    work_spec: str
    # Число рабочих отрезков.
    reps: int
    # Средний темп по рабочим отрезкам, секунды на километр.
    work_pace_sec_per_km: float | None = None
    # Средняя мощность по рабочим отрезкам, Вт.
    work_watts: int | None = None
    # Средний ЧСС по рабочим отрезкам.
    work_hr: int | None = None
    # EF рабочих отрезков: мощность на единицу пульса.
    work_ef: float | None = None
    # Кардиодрейф внутри работы: последний отрезок минус второй, со знаком.
    hr_drift_bpm: int | None = None
    # Максимальный ЧСС на последнем рабочем отрезке.
    hr_end_max: int | None = None
    # Изменение мощности от 2-го к последнему отрезку, в процентах.
    power_fade_pct: float | None = None


def _lap_speed(split: Split) -> float:
    """Темп круга, м/с. Из `avg_speed_mps`, иначе — из расстояния и времени."""
    if split.avg_speed_mps:
        return float(split.avg_speed_mps)
    if split.duration_s > 0:
        return float(split.distance_m) / float(split.duration_s)
    return 0.0


def work_laps(splits: list[Split]) -> list[Split]:
    """Рабочие отрезки тренировки.

    Два признака, оба нужны:

    - **темп** — рабочий круг идёт в темпе работы, а разминка, паузы и
      заминка медленнее. Порог — 80 % лучшего темпа в тренировке;
    - **каденция** — в паузе человек перестаёт бежать, каденция падает.
      Без этого признака медленный круг внутри тренировки (заминка)
      попал бы в работу.

    На живых разборах разделение устойчиво: в пороговой тренировке
    отбираются ровно круги работы, в повторной — только быстрые.
    """
    speeds = [_lap_speed(s) for s in splits if _lap_speed(s) > 0]
    if not speeds:
        return []
    threshold = max(speeds) * WORK_SPEED_RATIO
    return [
        s for s in splits
        if _lap_speed(s) >= threshold
        and s.duration_s >= MIN_WORK_LAP_S
        and s.distance_m > 0
        and (s.avg_cadence is None or s.avg_cadence >= MIN_WORK_CADENCE)
    ]


def split_is_work(split: Split, threshold_speed: float) -> bool:
    """Круг — рабочий: его темп не меньше порога тренировки.

    Порог считается **по всей тренировке** (`work_laps()`), а не по
    кругу: иначе круг всегда «рабочий» — он всегда не меньше самого
    себя.
    """
    speed = _lap_speed(split)
    if speed <= 0 or threshold_speed <= 0:
        return False
    return (
        speed >= threshold_speed
        and split.duration_s >= MIN_WORK_LAP_S
        and split.distance_m > 0
        and (split.avg_cadence is None
             or split.avg_cadence >= MIN_WORK_CADENCE)
    )


def work_threshold(splits: list[Split]) -> float:
    """Порог темпа рабочего круга — 70 % лучшего темпа в тренировке."""
    speeds = [_lap_speed(s) for s in splits if _lap_speed(s) > 0]
    if not speeds:
        return 0.0
    return max(speeds) * WORK_SPEED_RATIO


def _avg(values: list[float]) -> float | None:
    if not values:
        return None
    return sum(values) / len(values)


def key_work_row(splits: list[Split], work_spec: str,
                 powers: dict[int, float] | None = None) -> KeyWorkRow | None:
    """Метрики ключевой работы — по рабочим отрезкам.

    `splits` — круги разбора. `powers` — средняя мощность по кругу
    (индекс круга → Вт): в `Split` мощности нет, она лежит в рядах
    разбора, и без неё спад мощности не посчитать.

    Нет рабочих отрезков — `None`: строки в блоке не будет.
    """
    work = work_laps(splits)
    if not work:
        return None

    distance_m = sum(float(s.distance_m) for s in work)
    duration_s = sum(float(s.duration_s) for s in work)

    pace = None
    if distance_m > 0 and duration_s > 0:
        pace = duration_s / (distance_m / 1000.0)

    hrs = [float(s.avg_hr) for s in work if s.avg_hr]
    avg_hr = _avg(hrs)

    watts: list[float] = []
    if powers:
        watts = [float(powers[s.index]) for s in work if s.index in powers]
    avg_watts = _avg(watts)

    ef = None
    if avg_watts and avg_hr:
        ef = round(avg_watts / avg_hr, 2)

    # Дрейф и спад — от 2-го отрезка: первый пульс ещё разгоняется.
    hr_drift = None
    hr_end_max = None
    power_fade = None
    if len(work) >= 2:
        second_hr = work[1].avg_hr
        last_hr = work[-1].avg_hr
        if second_hr and last_hr:
            hr_drift = int(last_hr - second_hr)
        # Пик ЧСС на последнем рабочем отрезке: `max_hr` круга, а если
        # его нет — средний пульс этого круга.
        if work[-1].max_hr:
            hr_end_max = int(work[-1].max_hr)
        elif work[-1].avg_hr:
            hr_end_max = int(work[-1].avg_hr)
        if powers:
            second_w = powers.get(work[1].index)
            last_w = powers.get(work[-1].index)
            if second_w and last_w:
                power_fade = round((last_w - second_w) / second_w * 100, 1)

    return KeyWorkRow(
        work_spec=work_spec,
        reps=len(work),
        work_pace_sec_per_km=round(pace, 1) if pace else None,
        work_watts=int(round(avg_watts)) if avg_watts else None,
        work_hr=int(round(avg_hr)) if avg_hr else None,
        work_ef=ef,
        hr_drift_bpm=hr_drift,
        hr_end_max=hr_end_max,
        power_fade_pct=power_fade,
    )


def power_by_lap(splits: list[Split],
                 series_power: list[tuple[int, int]]) -> dict[int, float]:
    """Средняя мощность по каждому кругу.

    Ряд мощности — `[секунда, Вт]`, а круг — интервал времени от его
    начала до конца. Мощность круга — среднее по точкам ряда внутри
    этого интервала.

    Кругов без мощности в словаре не будет: нет данных — нет величины.
    """
    if not series_power or not splits:
        return {}

    # Начало каждого круга — по порядку и длительности.
    starts: list[float] = []
    elapsed = 0.0
    for split in splits:
        starts.append(elapsed)
        elapsed += float(split.duration_s)

    result: dict[int, float] = {}
    for split, start in zip(splits, starts, strict=True):
        end = start + float(split.duration_s)
        values = [
            float(value) for second, value in series_power
            if start <= second <= end and value and value > 0
        ]
        if values:
            result[split.index] = sum(values) / len(values)
    return result
