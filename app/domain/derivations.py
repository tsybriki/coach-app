"""Производные значения домена.

Не хранятся — считаются. Каждое значение здесь выводится из состояния, поэтому
не может разойтись с ним.

Номера инвариантов — из `specs/domain/DOMAIN-SPEC.md`.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.domain.entities import (
    ActualSession,
    Assignment,
    LoadModel,
    Slot,
    SlotOverride,
    Step,
    Week,
    Workout,
)
from app.domain.enums import FactSource, Sport, TargetType
from app.domain.methodology import PAUSE_JOG, PAUSE_REST, jog_distance_m


def steps_distance_km(steps: list[Any]) -> float:
    """Километраж по шагам тренировки — в километрах.

    Шаг с расстоянием даёт километры прямо. Шаг со временем (2 мин в
    интервальном темпе) переводится в километры по темпу своей зоны —
    иначе недельный объём считается неполным, а неделя выглядит короче,
    чем она есть.

    У паузы свой счёт: трусца — бег на месте, её метры берутся из
    стадионной таблицы, а отдых без бега метров не даёт вовсе.
    """
    total = 0.0
    for step in steps:
        if step.target_type == TargetType.DISTANCE:
            total += float(step.target_value)
            continue
        if step.target_type != TargetType.TIME:
            continue
        focus = step.focus_value or {}
        pause = focus.get("pause")
        if pause == PAUSE_REST:
            continue
        if pause == PAUSE_JOG:
            total += jog_distance_m(float(step.target_value))
            continue
        pace = _pace_sec_from_focus(focus)
        if not pace:
            continue
        # Минуты → секунды → километры → метры.
        total += float(step.target_value) * 60.0 / pace * 1000.0
    return total / 1000.0


def workout_distance_km(workout: Workout | None) -> float:
    """Километраж тренировки — по шагам, в километрах.

    Километраж нужен, чтобы сравнивать план с фактом и с макро: «55 мин»
    ничего не говорит о том, длинная это тренировка или нет.
    """
    if workout is None:
        return 0.0
    return steps_distance_km(workout.steps)


def _pace_sec_from_focus(focus: dict[str, Any]) -> float | None:
    """Темп шага из его focus_value — «4:24» → 264 секунды на км."""
    raw = focus.get("pace_min_per_km")
    if not raw or ":" not in str(raw):
        return None
    minutes, _, seconds = str(raw).partition(":")
    try:
        return float(minutes) * 60.0 + float(seconds)
    except ValueError:
        return None


def workout_distance_m(workout: Workout | None) -> float:
    """Километраж тренировки — по шагам, в метрах.

    Плану нужна длина тренировки в километрах, а не только в минутах:
    «55 мин» ничего не говорит о том, длинная это тренировка или нет.

    Считаются **все** шаги с дистанцией, включая отдых: отдых на бегу
    — это тоже пройденные метры, и итог должен совпадать с фактом.

    Шаг, заданный **временем** (40 мин в пороговом темпе), переводится в
    метры по темпу своей зоны. Без этого карточка показывала 0 км у
    тренировки, которая идёт 40 минут: «40 мин в П-темпе» — это 9,6 км,
    а не ноль.

    Ноль означает «дистанция не задана», а не «тренировка нулевая»:
    показывать ноль в километрах бессмысленно.
    """
    if workout is None:
        return 0.0
    return steps_distance_km(workout.steps) * 1000.0


def merged_slots(
    season_slots: list[Slot],
    phase_overrides: list[SlotOverride],
    week_overrides: list[SlotOverride],
) -> list[Slot]:
    """I2: слот = Season ← Phase ← Week. Каждый уровень перекрывает предыдущий.

    Patch хранит только отличие от уровня выше: `remove` убирает слот,
    `set_time`/`set_capacity` меняют его, `add` добавляет новый.
    """
    slots: dict[str, Slot] = {s.id: s for s in season_slots}

    for overrides in (phase_overrides, week_overrides):
        for patch in overrides:
            for operation in patch.ops:
                op = operation.get("op", "")
                if op == "remove":
                    slots.pop(patch.slot_id, None)
                elif op == "set_time":
                    current = slots.get(patch.slot_id)
                    if current is not None:
                        slots[patch.slot_id] = _with_time(current, operation)
                elif op == "set_capacity":
                    current = slots.get(patch.slot_id)
                    if current is not None:
                        slots[patch.slot_id] = _with_capacity(current, operation)
                elif op == "add":
                    slots[patch.slot_id] = _added_slot(patch.slot_id, operation)

    return list(slots.values())


def _with_time(slot: Slot, operation: dict[str, Any]) -> Slot:
    return Slot(
        id=slot.id,
        day=slot.day,
        start=str(operation.get("start", slot.start)),
        end=str(operation.get("end", slot.end)),
        capacity_min=slot.capacity_min,
        equipment_ids=slot.equipment_ids,
        max_intensity=slot.max_intensity,
        forbidden_sports=slot.forbidden_sports,
        note=slot.note,
        priority_hint=slot.priority_hint,
    )


def _with_capacity(slot: Slot, operation: dict[str, Any]) -> Slot:
    return Slot(
        id=slot.id,
        day=slot.day,
        start=slot.start,
        end=slot.end,
        capacity_min=int(operation.get("capacity_min", slot.capacity_min)),
        equipment_ids=slot.equipment_ids,
        max_intensity=slot.max_intensity,
        forbidden_sports=slot.forbidden_sports,
        note=slot.note,
        priority_hint=slot.priority_hint,
    )


def _added_slot(slot_id: str, operation: dict[str, Any]) -> Slot:
    return Slot(
        id=slot_id,
        day=int(operation.get("day", 0)),
        start=str(operation.get("start", "00:00")),
        end=str(operation.get("end", "23:59")),
        capacity_min=int(operation.get("capacity_min", 60)),
    )


def week_load_target(week: Week) -> dict[str, float]:
    """Недельная цель по собранным тренировкам: часы, сессии, километраж.

    **Это то, что в неделе, а не то, что задумано.** Пока неделя
    предложена, её план можно переделать: удалить тренировку, добавить
    импортом, переставить. Значит, и цель недели должна показывать то,
    что получилось, — иначе счётчики «N из M» врали бы (ТЗ Кирилла,
    29.11.2026: при удалении непривязанных тренировок счётчики не
    обновлялись).

    Число сессий — по фактическим тренировкам, а не по числу целей:
    одна цель может дать несколько тренировок (качество, длинный,
    лёгкий остаток), а висяк — ноль.

    Километраж — **по собранным шагам**, а не из макро: форма фазы
    задаёт свой недельный объём, и макро-план с ним разойдётся. Шаг,
    заданный временем, переводится в метры по темпу своей зоны.

    Километраж — **только бег**. Плавание и велосипед не идут в беговой
    объём: факт недели считает беговые километры по сессиям со спортом
    `run`, и план должен считаться так же, иначе «N из M» сравнивает
    бег с суммой по всем видам спорта.

    Ключи те же, что у импорта из пайплайна (`hours`, `sessions`,
    `distance_m`): от них зависят и прогресс недели «N из M», и клиент.
    """
    minutes = float(sum(w.duration_min for w in week.workouts))
    return {
        "hours": minutes / 60.0,
        "minutes": minutes,
        "sessions": float(len(week.workouts)),
        "distance_m": sum(
            steps_distance_km(workout.steps) * 1000.0
            for workout in week.workouts
            if workout.sport is Sport.RUN
        ),
    }


def workout_load_min(workout: Workout, load_model: LoadModel) -> float:
    """Нагрузка тренировки = Σ (минуты шага × intensity_factor × adaptation_rate).

    Минуты — из шагов, фактор зоны — из LoadModel, коэффициент вида спорта — тоже.
    """
    factor_by_zone = load_model.intensity_factor
    rate = load_model.adaptation_rate.get(workout.sport.value, 1.0)
    total = 0.0
    for step in workout.steps:
        factor = factor_by_zone.get(step_zone(step), 1.0)
        total += step.duration_min * factor * rate
    return total


def step_zone(step: Step) -> str:
    """Зона шага.

    Фокус — это вид интенсивности (`hr`, `pace`, …), а зона — конкретный
    диапазон (`Z2`, `Z5`). Фактор нагрузки берётся по зоне; если зоны нет —
    нейтральный фактор 1.0.
    """
    zone = step.focus_value.get("zone")
    if zone:
        return str(zone)
    return step.focus.value


def week_load_min(week: Week, load_model: LoadModel) -> float:
    """Нагрузка недели = Σ по тренировкам."""
    return sum(workout_load_min(w, load_model) for w in week.workouts)


def planned_intensity_min(week: Week, load_model: LoadModel) -> dict[str, int]:
    """Плановые intensity minutes: расчёт по шагам через зоны атлета.

    Возвращает moderate/vigorous по зонам: Z1–Z3 — moderate, Z4+ — vigorous.
    """
    moderate = 0.0
    vigorous = 0.0
    for workout in week.workouts:
        rate = load_model.adaptation_rate.get(workout.sport.value, 1.0)
        for step in workout.steps:
            minutes = step.duration_min * rate
            if step.focus.value in ("hr", "pace", "power"):
                zone = str(step.focus_value.get("zone", "Z2"))
                if zone in ("Z4", "Z5", "Z6", "Z7"):
                    vigorous += minutes
                else:
                    moderate += minutes
            else:
                moderate += minutes
    return {"moderate": int(moderate), "vigorous": int(vigorous)}


def actual_intensity_min(sessions: list[ActualSession]) -> dict[str, int]:
    """I27/I28/I29: интенсивность — только из тренировок, по тренировкам.

    Недельные агрегаты Garmin (пн→вс) не используются — считаем сами по
    тренировкам. Если источник не делит интенсивность — всё идёт в moderate.

    Правило деления — `_intensity_split`, то же, что и в вкладах недели:
    иначе итог и сумма вкладов разойдутся (I16).
    """
    moderate = 0
    vigorous = 0
    for session in sessions:
        session_moderate, session_vigorous = _intensity_split(session)
        moderate += session_moderate
        vigorous += session_vigorous
    return {"moderate": moderate, "vigorous": vigorous}


def facts_in_week_range(week: Week, sessions: list[ActualSession]) -> list[ActualSession]:
    """I17: вклад в неделю принимается только из факта с датой в её диапазоне."""
    return [s for s in sessions if week.start <= s.date <= week.end]


def week_contributions(
    week: Week, sessions: list[ActualSession]
) -> list[dict[str, int | str]]:
    """I18: один факт — один вклад в неделю.

    Вклад считается по тому же правилу, что и итог: источник не разделил
    интенсивность — всё идёт в moderate. Иначе вклады не сойдутся с
    `actual_moderate`, и I16 будет нарушен на живых данных.
    """
    contributions: list[dict[str, int | str]] = []
    seen: set[str] = set()
    for session in facts_in_week_range(week, sessions):
        if session.id in seen:
            continue
        seen.add(session.id)
        moderate, vigorous = _intensity_split(session)
        contributions.append(
            {
                "actual_id": session.id,
                "moderate_min": moderate,
                "vigorous_min": vigorous,
            }
        )
    return contributions


def _intensity_split(session: ActualSession) -> tuple[int, int]:
    """Интенсивность факта: (moderate, vigorous).

    Источник не делит — всё в moderate (I29). То же правило, что и в
    `actual_intensity_min`: иначе итог и вклады считаются по-разному.
    """
    if session.source is FactSource.GARMIN and session.moderate_min == 0 \
            and session.vigorous_min == 0:
        return (session.duration_min, 0)
    return (session.moderate_min, session.vigorous_min)


def plan_week_totals(week: Week) -> dict[str, float]:
    """I26: висяки учитываются в плане недели.

    План недели = размещённые тренировки + висяки. Висяк без дня, но он часть
    плана: иначе план занижен.
    """
    placed_min = sum(a.duration_min for a in week.assignments)
    unplaced_min = sum(r.duration_min for r in week.unplaced)
    sessions = len(week.assignments) + len(week.unplaced)
    return {
        "minutes": float(placed_min + unplaced_min),
        "placed_min": float(placed_min),
        "unplaced_min": float(unplaced_min),
        "sessions": float(sessions),
    }


def empty_week_totals() -> dict[str, float]:
    """I30: неделя без факта показывается с нулями."""
    return {"minutes": 0.0, "distance_m": 0.0, "load_min": 0.0, "sessions": 0.0}


def actual_week_totals(sessions: list[ActualSession]) -> dict[str, float]:
    """Фактические цифры недели по факту."""
    return {
        "minutes": float(sum(s.duration_min for s in sessions)),
        "distance_m": float(sum(s.distance_m for s in sessions)),
        "sessions": float(len(sessions)),
    }




def preserve_fact_links(
    existing: list[ActualSession],
    incoming: list[ActualSession],
) -> list[ActualSession]:
    """Факт из внешнего источника не теряет связь, поставленную пользователем.

    Выкачка Garmin приходит без `linked_workout_id`: связь ставит человек,
    а не источник. Если при перезаписи факта её терять, то после любой
    выкачки все привязки исчезают, а факты снова предлагаются к связыванию.

    Разрыв связи — осознанное действие пользователя, поэтому он делается
    только через `link(actual_id, None)`.
    """
    linked = {
        session.id: session.linked_workout_id
        for session in existing
        if session.linked_workout_id
    }
    for session in incoming:
        if session.id in linked:
            session.linked_workout_id = linked[session.id]
    return incoming

def week_progress(week: Week, sessions: list[ActualSession]) -> dict[str, Any]:
    """Факт недели против плана: «N из M».

    План — из `load_target` макро-недели (часы, сессии, километраж бега).
    Факт — из сессий недели. Считается по всем активностям недели, а не по
    связанным: выполненная тренировка вкладывается в объём независимо от
    того, связал её пользователь или нет.

    `distance_m` плана — это бег (макро считает `run_km`). Факт бега —
    сумма сессий со спортом `run`. Километраж велосипеда и плавания в беговый
    объём не идёт.
    """
    target = week.load_target or {}
    planned_hours = float(target.get("hours") or 0.0)
    planned_sessions = int(target.get("sessions") or 0)
    planned_distance_m = float(target.get("distance_m") or 0.0)

    in_week = facts_in_week_range(week, sessions)
    actual_minutes = sum(s.duration_min for s in in_week)
    actual_distance_m = sum(s.distance_m for s in in_week if s.sport is Sport.RUN)

    return {
        "hours": {
            "planned": planned_hours,
            "actual": actual_minutes / 60.0,
        },
        "sessions": {
            "planned": planned_sessions,
            "actual": len(in_week),
        },
        "distance_m": {
            "planned": planned_distance_m,
            "actual": actual_distance_m,
        },
    }

def season_load_summary(
    weeks: dict[int, list[dict[str, Any]]],
    recent_weeks: int = 4,
    closed_weeks: set[int] | None = None,
) -> dict[str, Any]:
    """Нагрузка сезона: сумма TSS, средняя, динамика по неделям.

    `weeks` — метрики тренировок по номеру недели сезона. Каждая
    метрика — словарь из `WeekMetrics.as_dict()`: `tss`, `vo2max`,
    `distance_m`.

    Что это отвечает на вопрос «как я набираю форму»: суммарная
    нагрузка за сезон, средняя в неделю и средняя за последние недели.
    Без средней за месяц сумма сама по себе ничего не говорит — рост
    или спад видно только по динамике.

    Правила:

    - **неделя без нагрузки не считается неделей с нулевой
      нагрузкой.** Нет FTP или нет мощности — нагрузки не из чего
      считать. Такая неделя не входит в среднюю и не портит её;
    - средняя делится на число недель **с нагрузкой**, а не на все
      недели сезона: план на 49 недель, а факт — за месяц, и деление
      на все недели показало бы несуществующую цифру;
    - форма — последний известный VO₂max;
    - **незакрытая неделя не тянет средние вниз.** В ней нагрузка ещё
      не вся: 96 TSS вместо ~400. Рядом с закрытыми неделями это
      читается как «нагрузка рухнула», хотя ничего не рухнуло. Сумма
      при этом включает всё сделанное — сделанное не обнуляется тем,
      что неделя ещё не закрыта.

    `closed_weeks` — номера закрытых недель. Если он не передан, закрытыми
    считаются все: статус недели может быть неизвестен, и выдумывать
    его нельзя.

    Пустой вход — пустой результат: `tss_total` 0, а средних нет.
    Ноль средней означал бы «посчитали — ноль», а нагрузки просто не
    было.
    """
    weekly: list[dict[str, Any]] = []
    # Форма — последнее измерение VO₂max, а не первое попавшееся.
    # Дат нет — порядок как есть: измерение без даты просто есть.
    vo2max_samples: list[tuple[str, float]] = []
    distance_m = 0.0

    for season_week in sorted(weeks):
        metrics = weeks[season_week]
        week_tss = 0.0
        week_counted = 0
        for item in metrics:
            tss = item.get("tss")
            if tss is not None:
                week_tss += float(tss)
                week_counted += 1
            value = item.get("vo2max")
            if value is not None:
                vo2max_samples.append(
                    (str(item.get("date") or ""), float(value)))
            km = item.get("distance_m")
            if km is not None:
                distance_m += float(km)
        if not week_counted:
            continue
        complete = closed_weeks is None or season_week in closed_weeks
        weekly.append({
            "season_week": season_week,
            "tss": week_tss,
            "complete": complete,
        })

    vo2max = max(vo2max_samples, key=lambda pair: pair[0])[1] \
        if vo2max_samples else None

    total = sum(row["tss"] for row in weekly)

    # Средние — по закрытым неделям. Незакрытая неделя в процессе и
    # тянула бы среднее вниз; если закрытых нет, берём все.
    closed_rows = [row for row in weekly if row["complete"]]
    basis = closed_rows if closed_rows else weekly
    counted = len(basis)

    recent = basis[-recent_weeks:] if recent_weeks > 0 else []
    recent_avg = (
        sum(row["tss"] for row in recent) / len(recent) if recent else None
    )

    return {
        "tss_total": total,
        "tss_avg_week": (
            sum(row["tss"] for row in basis) / counted if counted else None
        ),
        "tss_avg_recent": recent_avg,
        "recent_weeks": len(recent),
        "weeks_counted": counted,
        "weeks_closed": len(closed_rows),
        "vo2max": vo2max,
        "distance_km": distance_m / 1000.0,
        "weekly": weekly,
    }


def race_week_of(plan_id: str, goal_race_date: date, plan_period: tuple[date, date]) -> int | None:
    """I33: неделя гонки принадлежит плану.

    Возвращает номер недели гонки внутри плана, если дата попадает в период.
    """
    start, end = plan_period
    if not (start <= goal_race_date <= end):
        return None
    return ((goal_race_date - start).days // 7) + 1


def plans_overlap(a: tuple[date, date], b: tuple[date, date]) -> bool:
    """I34: планы не перекрываются."""
    return a[0] <= b[1] and b[0] <= a[1]


def round_duration_to_minutes(minutes: float) -> int:
    """I35: для силовой и ОФП — общая длительность тренировки, округлённая до минут."""
    return round(minutes)


def step_is_strength_or_ofp(step: Step) -> bool:
    """Силовая и ОФП: длительность — общая, не по шагам."""
    return step.sport in (Sport.STRENGTH, Sport.OFP)


def unplaced_without_fact_is_missed(week: Week, sessions: list[ActualSession]) -> list[str]:
    """I38: висящая тренировка без факта ⇒ пропущена."""
    linked = {s.linked_workout_id for s in sessions if s.linked_workout_id}
    missed: list[str] = []
    for request in week.unplaced:
        workouts = [w for w in week.workouts if w.request_id == request.id]
        if workouts and not any(w.id in linked for w in workouts):
            missed.append(request.id)
    return missed


def is_today(target: date, today: date) -> bool:
    """I39: «сегодня» определяется по календарной дате."""
    return target == today


def phase_goal_is_distinct(plan_goal_id: str, phase_objective: str) -> bool:
    """I36: Plan.goal и Phase.objective — разные вещи."""
    return bool(phase_objective) and phase_objective != plan_goal_id


def has_status_field(obj: object) -> bool:
    """I37: у Request и Assignment нет статуса — состояние выводится.

    Функция-проверка для теста: у этих сущностей не должно быть поля статуса.
    """
    return "status" in getattr(obj, "__dataclass_fields__", {})


def assignments_by_request(week: Week) -> dict[str, Assignment]:
    """Размещения по запросу — состояние выводится из наличия Assignment."""
    return {a.request_id: a for a in week.assignments}


def request_is_placed(week: Week, request_id: str) -> bool:
    """I37: размещён (есть Assignment) или висит (в unplaced[])."""
    return request_id in assignments_by_request(week)


def unique_external_ids(sessions: list[ActualSession]) -> bool:
    """I42: external_id уникален."""
    ids = [s.external_id for s in sessions if s.external_id]
    return len(ids) == len(set(ids))


def only_garmin_sources(sessions: list[ActualSession]) -> bool:
    """I14: активности берутся только из Garmin.

    Ручной факт (`source: manual`) допустим — он создан человеком, а не получен
    из внешнего источника активностей. Garmin-сессии — всегда Garmin.
    """
    return all(s.source is not FactSource.GARMIN or s.external_id for s in sessions)


__all__ = [
    "actual_intensity_min",
    "actual_week_totals",
    "assignments_by_request",
    "empty_week_totals",
    "facts_in_week_range",
    "has_status_field",
    "is_today",
    "merged_slots",
    "only_garmin_sources",
    "phase_goal_is_distinct",
    "plan_week_totals",
    "planned_intensity_min",
    "plans_overlap",
    "race_week_of",
    "request_is_placed",
    "round_duration_to_minutes",
    "unplaced_without_fact_is_missed",
    "unique_external_ids",
    "week_contributions",
    "week_load_min",
    "workout_load_min",
]
