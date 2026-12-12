"""
report.py — экспорт недели в Markdown.

Отчёт уходит в LLM: по нему модель смотрит, что получилось, и
предлагает правки плану на следующую неделю. Значит, это **контракт
с моделью**, а не текст для человека: форма фиксирована, величины
однозначны, отсутствие данных — прочерк, а не догадка.

**Отчёт — производное, а не источник правды.** Он ничего не хранит и
не меняет состояние: строится из недели, факта, разборов и макро-плана
каждый раз по запросу. Поэтому это чистая функция, а не сущность и не
команда.

**Три блока, как в ТЗ (26.11.2026):**

1. шапка недели — контекст: номер, фаза, форма, объём, нагрузка;
2. тренировки недели — день за днём, с метриками и оценками;
3. план на следующую неделю — чтобы правки предлагались сразу.

**Что в отчёт попадает:** только бег. Велосипед, плавание и ОФП в
анализе плана бега не участвуют, и строки о них только шумят.

**Пропущенных тренировок в отчёте нет:** у пропущенной тренировки нет
ни дня, ни объёма — строка «Пропущено» с прочерками ничего не скажет
аналитику. Отчёт показывает то, что человек сделал, и то, что
запланировано на следующую неделю.

**Статусы строк:** «Выполнено» (есть факт) и «Вне плана» (бег без
привязки к плановой тренировке). Третьего нет: тренировка либо
выполнена, либо её нет.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.domain.derivations import steps_distance_km
from app.domain.entities import ActualSession, Step, Workout
from app.domain.enums import Sport, StepRole, TargetType
from app.domain.feedback import (
    BODY_STATUS_VALUES,
    EASY_FEEL_VALUES,
    REP1_MENTAL_VALUES,
    REP2_PHYSICAL_VALUES,
    WANT_ONE_MORE_VALUES,
    workout_kind_of,
)
from app.domain.methodology import ZONE_NAMES
from app.domain.workout_types import workout_type_of

__all__ = [
    "ReportRow",
    "build_report",
    "format_pace",
    "letter_for",
    "phase_title",
    "work_spec_of",
    "workout_plan_label",
    "workout_type_of",
]


# Прочерк вместо отсутствующей величины.
#
# Не «0» и не пустая ячейка: ноль означал бы «измерили — ноль», а
# пустая ячейка в Markdown-таблице неотличима от сдвига разметки.
DASH = "—"


# ------------------------------------------------------------------ формат


def format_pace(sec_per_km: float | None) -> str:
    """Темп — «м:сс/км». Без данных — прочерк."""
    if not sec_per_km or sec_per_km <= 0:
        return DASH
    total = int(round(sec_per_km))
    minutes, seconds = divmod(total, 60)
    return f"{minutes}:{seconds:02d}"


def format_hours(minutes: float | None) -> str:
    """Время — «ч:мм». Без данных — прочерк."""
    if minutes is None or minutes <= 0:
        return DASH
    total = int(round(minutes))
    hours, mins = divmod(total, 60)
    return f"{hours}:{mins:02d}"


def _number(value: float | None, digits: int) -> str:
    """Число с заданной точностью. Без данных — прочерк."""
    if value is None:
        return DASH
    return f"{round(float(value), digits):.{digits}f}"


def _integer(value: float | None) -> str:
    """Целое число. Без данных — прочерк."""
    if value is None:
        return DASH
    return str(int(round(float(value))))


# ------------------------------------------------------------------ план


# Тип тренировки в отчёте — буква зоны методики.
#
# `kind` в данных разный у разных источников (`easy`, `long`,
# `long_Z2`, `quality`, `composed`, а у программы Дэниэлса — `r`, `t`,
# `i`), поэтому тип определяется по виду работы, а не по `kind`.
KIND_LETTER = {
    "easy": "E",
    "long": "L",
}

# Зоны программы Дэниэлса — буква зоны напрямую.
DANIELS_LETTER = {
    "r": "R",
    "t": "T",
    "i": "I",
    "m": "M",
    "acc": "A",
}


def letter_for(workout: Workout) -> str:
    """Буква типа тренировки: E, L, R, T, I.

    Тип определяется по шагам (`app/domain/workout_types.py`), а не по
    `kind`: у разных источников `kind` разный, и неизвестное значение
    раньше давало «T» — все тренировки в отчёте помечались как
    пороговые (ТЗ Кирилла, 04.12.2026).
    """
    return _letter_for(workout)


def _letter_for(workout: Workout) -> str:
    """Буква типа тренировки: E, L, R, T, I."""
    return workout_type_of(workout) or "E"


def workout_plan_label(workout: Workout) -> str:
    """Плановое задание тренировки — «E (10 км)», «T (5×1600)».

    Объём — из плана тренировки: километраж, а если его нет (задача
    задана повторами или временем) — само задание.
    """
    letter = _letter_for(workout)
    distance_km = _plan_distance_km(workout)
    if distance_km:
        return f"{letter} ({distance_km:.0f} км)"

    reps = _plan_reps(workout)
    if reps:
        return f"{letter} ({reps})"

    objective = workout.objective or {}
    name = str(objective.get("name") or "").strip()
    if name:
        return f"{letter} ({name})"
    return letter


def _plan_distance_km(workout: Workout) -> float | None:
    """Плановый километраж — по всем шагам тренировки.

    Шаг со временем переводится в километры по темпу своей зоны: иначе
    тренировка «4 км разминка + 5×3 мин + 2 км заминка» выглядит
    короче, чем она есть, и план с фактом не сходится.

    Расчёт тот же, что у карточки тренировки и у недельного объёма:
    один расчёт на все места, иначе в отчёте и на карточке будут
    разные километры.
    """
    total_km = steps_distance_km(workout.steps)
    if total_km <= 0:
        return None
    return total_km


def work_spec_of(workout: Workout, with_rest: bool = False) -> str:
    """Состав работы тренировки — «3×1600 м», «40 мин», «2×(200 м Пв + 800 м Пв)».

    Что именно делать, а не сколько получилось:

    - **разминка и заминка в состав не входят**: «40 мин П-темпа» — это
      сорок минут работы, а не «4 км» (3 км разминки плюс 1 км заминки);
    - **работа, заданная временем, остаётся временем**: «40 мин П» не
      превращается в километры и не делится на куски;
    - **составная серия показывается целиком**: «2×(200 м Пв + 200 м Пв +
      800 м Пв)», а не «2×200 м» — по первому отрезку видно только начало
      серии, а делать надо всю.

    `with_rest` — отдых в скобках: «3×1600 м (отдых 1 мин)».
    """
    work = [s for s in workout.steps if s.role is StepRole.WORK]
    if not work:
        return ""

    blocks = _work_blocks(work)
    if not blocks:
        return ""

    if len(blocks) > 1:
        # Несколько наборов в одной тренировке (План Б: порог, интервалы и
        # повторы в одной сессии) — у каждого своё число повторов.
        return " + ".join(_block_label(reps, parts, with_zone=True)
                          for reps, parts in blocks)

    reps, parts = blocks[0]
    if reps:
        label = _block_label(reps, parts, with_zone=len(parts) > 1)
        rest = _rest_suffix(workout)
        if with_rest and rest:
            label += f" ({rest})"
        return label

    # Без сета: работа идёт подряд, кусками.
    pieces: list[Step] = []
    for step in workout.steps:
        if step.role is StepRole.WORK or (step.role is StepRole.REST and with_rest):
            pieces.append(step)
    if not pieces:
        return ""
    if len(pieces) == 1:
        # Одна работа: объём, без зоны — зона и так в букве типа.
        return _workload(pieces[0])
    body: list[str] = []
    for step in pieces:
        if step.role is StepRole.REST:
            body.append(f"отдых {_step_amount(step)}")
        else:
            body.append(_step_part(step))
    return " + ".join(body)


def _work_blocks(work: list[Step]) -> list[tuple[int, list[Step]]]:
    """Работа по наборам: для каждого — повторы и шаги первого круга.

    Наборов в тренировке может быть несколько (План Б), и у каждого своё
    число повторов, поэтому группировка идёт по номеру набора, а не по
    общей подписи: у пирамиды головная и хвостовая группы названы
    одинаково, и по названию они слились бы в одну.
    """
    order: list[int] = []
    parts: dict[int, list[Step]] = {}
    reps_by_block: dict[int, int] = {}
    for step in work:
        if (step.round or 1) != 1:
            continue
        focus_value = step.focus_value or {}
        raw = focus_value.get("set_index")
        key = int(raw) if raw is not None else 0
        if key not in parts:
            parts[key] = []
            order.append(key)
        parts[key].append(step)
        reps = focus_value.get("set_reps")
        if reps and key not in reps_by_block:
            reps_by_block[key] = int(reps)
    return [(reps_by_block.get(key, 0), parts[key]) for key in order]


def _block_label(reps: int, parts: list[Step], with_zone: bool) -> str:
    """Подпись набора: «3×1600 м», «2×(200 м Пв + 800 м Пв)», «45 мин П»."""
    if not parts:
        return ""
    if len(parts) == 1:
        amount = _step_part(parts[0]) if with_zone else _step_amount(parts[0])
        return f"{reps}×{amount}" if reps > 1 else amount
    body = " + ".join(_step_part(s) for s in parts)
    return f"{reps}×({body})" if reps > 1 else body


def _workload(step: Step) -> str:
    """Объём работы без зоны: «8 км», «40 мин», «800 м»."""
    if step.target_type is TargetType.TIME:
        return _step_amount(step)
    metres = float(step.target_value)
    if metres >= 1000:
        return f"{metres / 1000:g} км"
    return f"{int(round(metres))} м"


def _step_amount(step: Step) -> str:
    """Величина шага: «800 м», «3 мин», «30 с», «10 км».

    Километры — от десяти: у отрезка работы метры читаются точнее
    («1600 м», а не «1,6 км»), а у длинного пробежка — наоборот.
    """
    if step.target_type is TargetType.TIME:
        minutes = float(step.target_value)
        if minutes < 1:
            return f"{int(round(minutes * 60))} с"
        if minutes == int(minutes):
            return f"{int(minutes)} мин"
        return f"{minutes:g} мин"
    metres = float(step.target_value)
    if metres >= 10000:
        return f"{metres / 1000:g} км"
    return f"{int(round(metres))} м"


def _step_part(step: Step) -> str:
    """Кусок работы с зоной: «200 м Пв», «3 мин И», «200 м трусца»."""
    amount = _step_amount(step)
    focus_value = step.focus_value or {}
    pause_label = focus_value.get("pause_label")
    if pause_label:
        return f"{amount} {pause_label}"
    zone = focus_value.get("daniels_zone")
    if not zone:
        return amount
    return f"{amount} {ZONE_NAMES.get(str(zone), zone)}"


def _rest_suffix(workout: Workout) -> str:
    """Отдых сета — «отдых 1 мин», «отдых 400 м», «трусца 400 м».

    У паузы своё слово: трусца — это бег, а не отдых, и в подписи видно,
    что именно атлет делал между повторами.
    """
    rests = [s for s in workout.steps if s.role is StepRole.REST]
    if not rests:
        return ""
    rest = max(rests, key=lambda s: float(s.target_value))
    focus_value = rest.focus_value or {}
    pause_label = focus_value.get("pause_label")
    if pause_label:
        return f"{pause_label} {_step_amount(rest)}"
    return f"отдых {_step_amount(rest)}"


def _plan_reps(workout: Workout) -> str:
    """Задание повторами — «8×200», «5×1600»."""
    for step in workout.steps:
        focus_value = step.focus_value or {}
        reps = focus_value.get("set_reps")
        if not reps:
            continue
        block = focus_value.get("set_blocks")
        distance = focus_value.get("set_distance_m")
        if distance:
            return f"{reps}×{int(distance)}"
        if block:
            return f"{reps} отрезков"
    return ""


# ------------------------------------------------------------------ фаза


# Фазы сезона — по-русски. Ключ — id фазы в макро-плане.
PHASE_TITLES = {
    "run_base": "Фаза 1 · База",
    "run_build": "Фаза 2 · Порог",
    "run_specific": "Фаза 3 · Специфика",
    "run_taper": "Фаза 4 · Подводка",
    "race_run": "Гонка",
    "transition": "Переход",
    "tri_base": "База триатлона",
    "tri_build": "Связки",
    "tri_specific": "Специфика триатлона",
    "tri_taper": "Тапер триатлона",
    "race_tri": "Гонка триатлона",
}


def phase_title(phase_id: str | None, phase_number: int | None = None) -> str:
    """Название фазы недели. Без фазы — прочерк."""
    if not phase_id:
        return DASH
    title = PHASE_TITLES.get(phase_id, phase_id)
    if phase_number:
        return title
    return title


# ------------------------------------------------------------------ строка


@dataclass
class ReportRow:
    """Строка таблицы тренировок отчёта."""

    day: str
    plan: str
    status: str
    distance_km: float | None = None
    duration_min: float | None = None
    tss: float | None = None
    pace_sec_per_km: float | None = None
    avg_watts: float | None = None
    avg_hr: float | None = None
    ef: float | None = None
    avg_lss: float | None = None
    body_status: int | None = None
    feel: str = ""
    comment: str = ""
    # День и дата — для блока комментариев.
    date_iso: str = ""
    letter: str = ""


def _feedback_text(workout: Workout) -> str:
    """Оценка тренировки — одной строкой: «Ощущение: 1».

    У лёгкой работы — общее ощущение, у качественной — динамика внутри
    работы. Непроставленные поля не упоминаются: их отсутствие —
    не «ноль», а «не отмечено».
    """
    feedback = workout.feedback or {}
    kind = workout_kind_of(workout)
    parts: list[str] = []

    # «Тело» в этой колонке не выводится: у него своя колонка таблицы.
    # Дублировать значило бы показать одно и то же дважды (ТЗ Кирилла,
    # 04.12.2026).
    if kind == "easy":
        feel = feedback.get("easy_feel")
        if feel in EASY_FEEL_VALUES:
            parts.append(f"Ощущение: {EASY_FEEL_VALUES[feel]}")
    elif kind == "quality":
        rep1 = feedback.get("rep1_mental")
        if rep1 in REP1_MENTAL_VALUES:
            parts.append(f"1-й: {REP1_MENTAL_VALUES[rep1]}")
        rep2 = feedback.get("rep2_physical")
        if rep2 in REP2_PHYSICAL_VALUES:
            parts.append(f"2-й: {REP2_PHYSICAL_VALUES[rep2]}")
        want = feedback.get("want_one_more")
        if want in WANT_ONE_MORE_VALUES:
            parts.append(f"Ещё 1: {WANT_ONE_MORE_VALUES[want]}")

    return "; ".join(parts)


def _row_for_plan(workout: Workout, session: ActualSession,
                  metrics: dict[str, Any] | None) -> ReportRow:
    """Строка выполненной тренировки."""
    metrics = metrics or {}
    distance_km = None
    if metrics.get("distance_m"):
        distance_km = float(metrics["distance_m"]) / 1000.0
    elif session.distance_m:
        distance_km = float(session.distance_m) / 1000.0

    duration_min = None
    if metrics.get("duration_min"):
        duration_min = float(metrics["duration_min"])
    elif session.duration_min:
        duration_min = float(session.duration_min)

    pace = None
    if distance_km and duration_min:
        pace = duration_min * 60.0 / distance_km

    feedback = workout.feedback or {}
    body = feedback.get("body_status")

    objective = workout.objective or {}
    return ReportRow(
        day=day_label(objective.get("day")),
        plan=workout_plan_label(workout),
        status="Выполнено",
        distance_km=distance_km,
        duration_min=duration_min,
        tss=metrics.get("tss"),
        pace_sec_per_km=pace,
        avg_watts=metrics.get("avg_watts"),
        avg_hr=metrics.get("avg_hr"),
        ef=metrics.get("ef"),
        avg_lss=metrics.get("avg_lss"),
        body_status=body if body in BODY_STATUS_VALUES else None,
        feel=_feedback_text(workout),
        comment=str(feedback.get("comment") or ""),
        date_iso=str(objective.get("date") or ""),
        letter=_letter_for(workout),
    )


def _row_for_extra(session: ActualSession,
                   metrics: dict[str, Any] | None) -> ReportRow:
    """Строка бега вне плана."""
    metrics = metrics or {}
    distance_km = None
    if metrics.get("distance_m"):
        distance_km = float(metrics["distance_m"]) / 1000.0
    elif session.distance_m:
        distance_km = float(session.distance_m) / 1000.0

    duration_min = None
    if metrics.get("duration_min"):
        duration_min = float(metrics["duration_min"])
    elif session.duration_min:
        duration_min = float(session.duration_min)

    pace = None
    if distance_km and duration_min:
        pace = duration_min * 60.0 / distance_km

    return ReportRow(
        day=_weekday_short(session.date),
        plan=DASH,
        status="Вне плана",
        distance_km=distance_km,
        duration_min=duration_min,
        tss=metrics.get("tss"),
        pace_sec_per_km=pace,
        avg_watts=metrics.get("avg_watts"),
        avg_hr=metrics.get("avg_hr"),
        ef=metrics.get("ef"),
        avg_lss=metrics.get("avg_lss"),
    )


def _weekday_short(day: date) -> str:
    """День недели по-русски, коротко: «Пн», «Чт»."""
    names = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
    return names[day.weekday()]


# День недели по номеру: 0 — воскресенье (неделя начинается с него).
WEEKDAY_BY_INDEX = ("Вс", "Пн", "Вт", "Ср", "Чт", "Пт", "Сб")


def day_label(value: Any, week_start: date | None = None) -> str:
    """День недели по-русски.

    В домене `objective.day` — **номер** дня (0 — воскресенье), а не
    название: название по-русски нормализуется на границе API. Отчёт
    строится в домене и читает тренировку напрямую, поэтому переводит
    номер сам.

    Номер не из чего — день считается по дате тренировки, а она у
    висяка может быть неизвестна.
    """
    if isinstance(value, str) and value:
        return value
    if isinstance(value, int) and 0 <= value <= 6:
        return WEEKDAY_BY_INDEX[value]
    return ""


# ------------------------------------------------------------------ сборка


@dataclass
class ReportInput:
    """Всё, из чего строится отчёт.

    Явный набор входов — чтобы генератор оставался чистой функцией и
    его можно было собрать в тесте руками.
    """

    season_week: int
    week_start: date
    week_end: date
    phase_id: str | None = None
    phase_number: int | None = None
    vdot: float | None = None
    plan_run_km: float | None = None
    # План следующей недели: её тренировки (уже предложенные).
    next_week: list[dict[str, Any]] = field(default_factory=list)
    next_week_number: int | None = None
    next_phase_id: str | None = None
    next_phase_number: int | None = None
    next_week_exists: bool = False
    # Ключевые работы недели: метрики строго по рабочим отрезкам.
    key_works: list[KeyWorkLine] = field(default_factory=list)


@dataclass
class KeyWorkLine:
    """Строка блока «Ключевые работы»."""

    day: str
    letter: str
    work_spec: str
    work_pace_sec_per_km: float | None = None
    work_watts: int | None = None
    work_hr: int | None = None
    work_ef: float | None = None
    hr_drift_bpm: int | None = None
    hr_end_max: int | None = None
    power_fade_pct: float | None = None
    # Какие рабочие отрезки сравнивались, нумерация с 1: (2, N) при трёх
    # и более, (1, 2) при двух. `None` — сравнивать нечего.
    compare_from: int | None = None
    compare_to: int | None = None


def build_report(
    rows: list[ReportRow],
    data: ReportInput,
    week_tss: float | None = None,
    fact_run_km: float | None = None,
    fact_run_min: float | None = None,
) -> str:
    """Собрать Markdown-отчёт по неделе."""
    lines: list[str] = []

    phase = phase_title(data.phase_id, data.phase_number)
    lines.append(f"# Отчёт за неделю: Неделя {data.season_week} / {phase}")
    lines.append(f"- VDOT: {_number(data.vdot, 0)}")
    lines.append(
        f"- Объём: {_number(fact_run_km, 1)} / {_number(data.plan_run_km, 1)} км"
        f" ({format_hours(fact_run_min)} ч)"
    )
    lines.append(f"- Суммарный TSS: {_integer(week_tss)}")

    lines.append("")
    lines.append("## Тренировки недели")
    lines.append("")
    lines.append(
        "| День | Тип (План) | Статус | Км | Мин | TSS | Темп | Вт | ЧСС "
        "| EF | LSS | Тело | Ощущения / Работа |"
    )
    lines.append(
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- "
        "| :--- | :--- | :--- | :--- |"
    )
    for row in rows:
        lines.append("| " + " | ".join(_row_cells(row)) + " |")

    key_lines = _key_work_lines(data.key_works)
    if key_lines:
        lines.append("")
        lines.append("## Ключевые работы (только рабочие отрезки)")
        lines.append("")
        lines.append(
            "| День | Тип (Работа) | Темп | Вт | ЧСС | EF "
            "| Дрейф ЧСС | Пик ЧСС | Спад Вт |"
        )
        lines.append(
            "| :--- | :--- | :--- | :--- | :--- | :--- "
            "| :--- | :--- | :--- |"
        )
        lines.extend(key_lines)

    comments = _comment_lines(rows)
    if comments:
        lines.append("")
        lines.append("### Комментарии к тренировкам")
        lines.extend(comments)

    lines.append("")
    lines.append(_next_week_heading(data))
    lines.extend(_next_week_lines(data))

    return "\n".join(lines) + "\n"


def _signed(value: float | None, digits: int = 0, suffix: str = "") -> str:
    """Величина со знаком: «+4», «-1», «+0»."""
    if value is None:
        return DASH
    rounded = round(value, digits)
    sign = "+" if rounded >= 0 else "-"
    body = (f"{abs(rounded):.{digits}f}" if digits
            else str(int(abs(rounded))))
    return f"{sign}{body}{suffix}"


def _compare_basis(compare_from: int | None, compare_to: int | None) -> str:
    """Пометка «(1→2)» — какие отрезки сравнивались.

    В колонке должно быть видно, с чем сравнивалось: при двух рабочих
    отрезках дрейф считается между первым и вторым, при трёх и больше —
    между вторым и последним.
    """
    if compare_from is None or compare_to is None:
        return ""
    return f"({compare_from}→{compare_to})"


def _signed_with_basis(value: float | None, digits: int, suffix: str,
                       compare_from: int | None,
                       compare_to: int | None) -> str:
    """Величина со знаком и пометкой «(1→2)»."""
    base = _signed(value, digits, suffix)
    if base == DASH:
        return base
    basis = _compare_basis(compare_from, compare_to)
    return f"{base} {basis}" if basis else base


def _key_work_lines(items: list[KeyWorkLine]) -> list[str]:
    """Строки блока «Ключевые работы»."""
    lines: list[str] = []
    for item in items:
        lines.append("| " + " | ".join([
            item.day or DASH,
            f"{item.letter} ({item.work_spec})",
            format_pace(item.work_pace_sec_per_km),
            _integer(item.work_watts),
            _integer(item.work_hr),
            _number(item.work_ef, 2),
            _signed_with_basis(item.hr_drift_bpm, 0, "",
                               item.compare_from, item.compare_to),
            _integer(item.hr_end_max),
            _signed_with_basis(item.power_fade_pct, 1, "%",
                               item.compare_from, item.compare_to),
        ]) + " |")
    return lines


def _row_cells(row: ReportRow) -> list[str]:
    """Ячейки строки таблицы."""
    body = DASH
    if row.body_status is not None and row.body_status in BODY_STATUS_VALUES:
        body = str(row.body_status)
    return [
        row.day or DASH,
        row.plan or DASH,
        row.status,
        _number(row.distance_km, 1),
        _integer(row.duration_min),
        _integer(row.tss),
        format_pace(row.pace_sec_per_km),
        _integer(row.avg_watts),
        _integer(row.avg_hr),
        _number(row.ef, 2),
        _number(row.avg_lss, 2),
        body,
        row.feel or DASH,
    ]


def _comment_lines(rows: list[ReportRow]) -> list[str]:
    """Комментарии к тренировкам — отдельным списком.

    В колонке таблицы комментарий не помещается, а для анализа он
    важен: «заменил на бассейн, поберечь спину» объясняет пропуск
    лучше любой цифры.
    """
    lines: list[str] = []
    for row in rows:
        if not row.comment:
            continue
        label = row.day or row.date_iso or row.letter or "—"
        lines.append(f"- {label} ({row.letter or '—'}): {row.comment}")
    return lines


def _next_week_heading(data: ReportInput) -> str:
    """Заголовок блока следующей недели."""
    if not data.next_week_exists:
        return "## План на следующую неделю"
    phase = phase_title(data.next_phase_id, data.next_phase_number)
    number = data.next_week_number or (data.season_week + 1)
    return f"## План на следующую неделю (Неделя {number} / {phase})"


def _next_week_lines(data: ReportInput) -> list[str]:
    """Строки плана следующей недели.

    Если следующей недели нет — пишем прямо, что её нет. Молчаливый
    пустой блок читался бы как «неделя пустая», а это другое.
    """
    if not data.next_week_exists:
        return ["Плана на следующую неделю пока нет."]

    lines: list[str] = []
    for item in data.next_week:
        day = item.get("day") or DASH
        letter = item.get("letter") or DASH
        label = item.get("label") or ""
        lines.append(f"- {day}: {letter} — {label}")
    if not lines:
        lines.append("Плана на следующую неделю пока нет.")
    return lines


def build_rows(
    workouts: list[Workout],
    sessions: list[ActualSession],
    metrics_by_actual: dict[str, dict[str, Any]],
) -> list[ReportRow]:
    """Строки отчёта: плановые выполненные и бег вне плана.

    Порядок — по дате тренировки, затем по дате факта: неделя читается
    как календарь.
    """
    by_id = {s.id: s for s in sessions}

    planned: list[tuple[str, ReportRow]] = []
    for workout in workouts:
        if workout.sport is not Sport.RUN:
            continue
        if not workout.actual_id:
            continue
        session = by_id.get(workout.actual_id)
        if session is None:
            continue
        metrics = metrics_by_actual.get(session.id)
        row = _row_for_plan(workout, session, metrics)
        # Порядок — по дате **факта**: дата в плане (`objective.date`)
        # заполняется на границе API, а в домене её нет. Дата факта есть
        # всегда, и она же определяет, когда тренировка была сделана.
        planned.append((session.date.isoformat(), row))

    planned.sort(key=lambda item: (item[0] == "", item[0]))

    extras: list[tuple[str, ReportRow]] = []
    for session in sessions:
        if session.sport is not Sport.RUN:
            continue
        if session.linked_workout_id:
            continue
        metrics = metrics_by_actual.get(session.id)
        row = _row_for_extra(session, metrics)
        extras.append((session.date.isoformat(), row))

    extras.sort(key=lambda item: item[0])

    return [row for _, row in planned] + [row for _, row in extras]
