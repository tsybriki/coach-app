"""Тип тренировки: E, L, T, I, R.

**Тип определяется по шагам, а не по `kind`.** Поле `kind` у разных
источников разное (`easy`, `long`, `long_Z2`, `quality`, `composed`, а у
программы Дэниэлса — `r`, `t`, `i`), и на него опираться нельзя:
импортированная тренировка с `kind` `composed` и интервалами внутри —
это I, а не «что-то ещё». Раньше неизвестный `kind` давал «T», и в
отчёте все тренировки помечались как пороговые (ТЗ Кирилла,
04.12.2026).

**Два признака в шагах:**

- `daniels_zone` — зона программы Дэниэлса (`E`, `M`, `T`, `I`, `R`);
  её ставит планировщик;
- `intent` — намерение из разбора текста и JSON-импорта (`easy`,
  `long`, `threshold`, `interval`, `repetition`); его ставит композитор.

**Правило «короткие ритмики».** Лёгкая пробежка с короткими быстрыми
отрезками в конце — это **E**, а не качественная работа: ритмики входят
в объём лёгкой пробежки, а не заменяют её. Отличаются от настоящей
работы в R тем, что **лёгкая часть тренировки длиннее самой работы**.

**Границы:**

- зона `R` — повторный темп, зона `T` — порог, зона `I` — интервалы;
- намерение `stride` — это ритмики (короткие отрезки), то есть R;
- намерение `vo2max` — интервалы (I);
- `tempo` и `fartlek` — порог (T);
- `marathon` и `steady` — марафонский темп, это не качественная работа
  программы: тип `E` с признаком «марафонский» не различаем, поэтому
  марафонский бег относится к лёгкой работе, если нет другого объёма.

**Приоритет при нескольких зонах:** самая «старшая» работа побеждает
(I > T > R), но лёгкая часть тренировки не отменяет тип, если
качественной работы нет.
"""
from __future__ import annotations

from dataclasses import dataclass

from app.domain.entities import Workout
from app.domain.enums import Sport

__all__ = [
    "TYPE_EASY",
    "TYPE_INTERVAL",
    "TYPE_LONG",
    "TYPE_REPETITION",
    "TYPE_THRESHOLD",
    "WorkoutType",
    "workout_type_of",
]


# Типы тренировок — буквы зон методики.
TYPE_EASY = "E"
TYPE_LONG = "L"
TYPE_THRESHOLD = "T"
TYPE_INTERVAL = "I"
TYPE_REPETITION = "R"

WorkoutType = str


# Зона Дэниэлса → тип. `E` и `M` — не качественная работа.
_ZONE_TYPES: dict[str, str] = {
    "T": TYPE_THRESHOLD,
    "I": TYPE_INTERVAL,
    "R": TYPE_REPETITION,
}

# Намерение → тип.
_INTENT_TYPES: dict[str, str] = {
    "threshold": TYPE_THRESHOLD,
    "tempo": TYPE_THRESHOLD,
    "fartlek": TYPE_THRESHOLD,
    "interval": TYPE_INTERVAL,
    "vo2max": TYPE_INTERVAL,
    "repetition": TYPE_REPETITION,
    "stride": TYPE_REPETITION,
    "long": TYPE_LONG,
    "easy": TYPE_EASY,
    "recovery": TYPE_EASY,
}

# Намерения лёгкой работы: марафонский темп — тоже лёгкая работа.
_INTENT_EASY = {"marathon", "steady"}

# «Старше» — сильнее: при нескольких зонах побеждает самая интенсивная.
_TYPE_RANK: dict[str, int] = {
    TYPE_EASY: 0,
    TYPE_LONG: 1,
    TYPE_REPETITION: 2,
    TYPE_THRESHOLD: 3,
    TYPE_INTERVAL: 4,
}


# Короткий отрезок с отдыхом — ритмики, а не работа.
#
# Граница 600 м — как в `app/domain/composition.py` (`SHORT_REPEAT_MAX_M`):
# до неё отрезок настолько короткий, что держится в темпе «на старт».
SHORT_REPEAT_MAX_M = 600.0


@dataclass(frozen=True)
class _Work:
    """Рабочий кусок тренировки: объём, зона, намерение."""

    zone: str | None
    intent: str | None
    distance_m: float
    minutes: float
    is_work: bool


def _steps_of(workout: Workout) -> list[_Work]:
    """Рабочие куски тренировки — с зоной и намерением."""
    works: list[_Work] = []
    for step in workout.steps:
        focus_value = step.focus_value or {}
        zone = str(focus_value.get("daniels_zone") or "").upper() or None
        intent = str(focus_value.get("intent") or "").lower() or None
        distance = 0.0
        minutes = 0.0
        if step.target_type.value == "distance":
            distance = float(step.target_value)
        else:
            minutes = float(step.target_value)
        works.append(_Work(
            zone=zone, intent=intent,
            distance_m=distance, minutes=minutes,
            is_work=step.role.value == "work",
        ))
    return works


def _type_of_work(work: _Work) -> str | None:
    """Тип одного рабочего куска — по зоне, иначе по намерению."""
    if work.zone:
        return _ZONE_TYPES.get(work.zone)
    if work.intent:
        if work.intent in _INTENT_EASY:
            return TYPE_EASY
        return _INTENT_TYPES.get(work.intent)
    return None


def _is_short_repeat(work: _Work) -> bool:
    """Короткий повторный отрезок — ритмики, а не работа."""
    return (
        work.distance_m > 0
        and work.distance_m <= SHORT_REPEAT_MAX_M
    )


def workout_type_of(workout: Workout) -> str:
    """Тип тренировки: E, L, T, I, R.

    Пустая строка — вид не определён (велосипед, плавание, ОФП) либо
    данных нет: тогда и тип показывать нечем.
    """
    if workout.sport is not Sport.RUN:
        return ""

    works = [w for w in _steps_of(workout) if w.is_work]
    if not works:
        # Шагов нет — судим по `kind`: только как запасной признак.
        return _type_from_kind(workout.kind)

    # Лёгкая часть тренировки — для правила «короткие ритмики в конце».
    easy_distance = sum(
        w.distance_m for w in works
        if _type_of_work(w) is None or _type_of_work(w) == TYPE_EASY
    )

    candidates: list[tuple[str, float]] = []
    for work in works:
        work_type = _type_of_work(work)
        if work_type is None or work_type == TYPE_EASY:
            continue
        # Короткий повтор: работа, если она не «хвост» лёгкой пробежки.
        # Ритмики в конце лёгкой — часть лёгкой работы.
        if (work_type == TYPE_REPETITION and _is_short_repeat(work)
                and easy_distance > work.distance_m):
            continue
        candidates.append((work_type, work.distance_m or work.minutes))

    if not candidates:
        # Качественной работы нет. Но если вся тренировка — длинный бег
        # (одна длинная работа без зоны), это L, а не E.
        if _is_long_run(workout, works):
            return TYPE_LONG
        return TYPE_EASY

    # Длинная работа побеждает короткий интенсивный хвост: длинный бег
    # с интервалами в конце — это L, а не I. Иначе «12 км + 4×1000 м»
    # читался бы как интервальная тренировка (ТЗ Кирилла, 04.12.2026).
    best = max(candidates, key=lambda item: (_TYPE_RANK.get(item[0], 0),
                                             item[1]))
    long_volume = easy_distance
    if long_volume >= LONG_RUN_MIN_M and _TYPE_RANK.get(best[0], 0) > _TYPE_RANK.get(TYPE_LONG, 0):
        # Хвост короче половины длинной части — это хвост, а не работа.
        tail_volume = max((v for t, v in candidates if t == best[0]), default=0.0)
        if tail_volume < long_volume / 2:
            return TYPE_LONG
    return best[0]


def _is_long_run(workout: Workout, works: list[_Work]) -> bool:
    """Длинный бег — одна длинная работа без зоны и без повторов.

    Отличается от лёгкой пробежки длиной: 14 км одним куском — это L.
    """
    kind = (workout.kind or "").strip().lower()
    if kind.startswith("long") or kind == "l":
        return True
    if len(works) != 1:
        return False
    return works[0].distance_m >= LONG_RUN_MIN_M


# Длинный бег — от 12 км. Ниже — это лёгкая пробежка.
LONG_RUN_MIN_M = 12000.0


def _type_from_kind(kind: str | None) -> str:
    """Запасной признак: тип по `kind`, когда шагов нет.

    Только для тренировок без шагов: если шаги есть, тип читается из них.
    """
    value = (kind or "").strip().lower()
    if value.startswith("long"):
        return TYPE_LONG
    if value in ("r", "t", "i", "repetition", "threshold", "tempo",
                 "intervals", "vo2max"):
        return TYPE_THRESHOLD if value in ("t", "threshold", "tempo") else (
            TYPE_INTERVAL if value in ("i", "intervals", "vo2max")
            else TYPE_REPETITION
        )
    if value in ("easy", "recovery", "l"):
        return TYPE_EASY
    return ""
