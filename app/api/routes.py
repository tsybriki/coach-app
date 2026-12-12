"""BFF: маршруты и форматы ответов.

Доменной логики нет. Маршруты переводят HTTP в вызовы портов и сервисов,
ответы — в общий формат `{version, data}` / `{version, error, data}`.
"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import date, timedelta
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.adapters.fit import parse_fit
from app.api.dependencies import AppContainer, get_container
from app.domain.derivations import (
    preserve_fact_links,
    season_load_summary,
    steps_distance_km,
    week_progress,
    workout_distance_m,
)
from app.domain.entities import (
    ActualSession,
    Command,
    Request,
    Week,
    WeekSummary,
    Workout,
    WorkoutDetail,
)
from app.domain.enums import CommandType, PlanStatus, Sport, WeekStatus
from app.domain.feedback import feedback_for_workout, workout_kind_of
from app.domain.key_work import key_work_row, power_by_lap
from app.domain.methodology import pace_zone_rows
from app.domain.metrics import estimate_ftp
from app.domain.report import (
    KeyWorkLine,
    ReportInput,
    build_report,
    build_rows,
    day_label,
    letter_for,
    work_spec_of,
)
from app.ports.storage import (
    DuplicateExternalIdError,
    ExternalSourceError,
    StorageBusyError,
    VersionConflictError,
)
from app.services.week_lifecycle import (
    _as_done,
    activation_blocker,
    recompute_load_target,
)

router = APIRouter(prefix="/api/v1")


# ------------------------------------------------------------------ схемы


class CommandIn(BaseModel):
    """Конверт команды от клиента."""

    id: str = Field(min_length=1)
    type: str
    target: dict[str, Any] = Field(default_factory=dict)
    args: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(min_length=1)
    issued_at: str | None = None
    issued_by: str = "user"
    expected_version: int = 0


class BatchIn(BaseModel):
    """Несколько команд подряд. Идемпотентность по id каждой."""

    commands: list[CommandIn]


class NarrateIn(BaseModel):
    """Запрос текстового объяснения."""

    about: str
    diff: list[dict[str, Any]] | None = None


class ComposeIn(BaseModel):
    """Запрос разбора текста пожеланий в тренировку."""

    text: str
    # Неделя, для которой разбирают: нужна её нагрузка, чтобы понимать,
    # влезает ли тренировка в неделю.
    season_week: int | None = None


class ImportIn(BaseModel):
    """Запрос разбора JSON с тренировками.

    `payload` — сама разметка: объект одной тренировки или обёртка
    `{workouts: [...]}`. `text` — для вставки JSON прямо в поле: строка
    разбирается как JSON, а если это не JSON — понятный отказ.
    """
    # Разметка импорта: объект одной тренировки, обёртка
    # `{workouts: [...]}` или массив тренировок.
    payload: dict[str, Any] | list[Any] | None = None
    text: str | None = None
    season_week: int | None = None


# ------------------------------------------------------------------ ответы


def ok(container: AppContainer, data: Any, status: int = 200) -> JSONResponse:
    """Успех: версия + данные."""
    version = _version(container)
    return JSONResponse(
        status_code=status,
        content={"version": version, "data": data},
        headers={"ETag": f'"{version}"'},
    )


def fail(
    container: AppContainer,
    code: str,
    message: str,
    data: Any = None,
    status: int = 400,
) -> JSONResponse:
    """Ошибка: версия + код + сообщение. Данные — текущий снапшот."""
    version = _version(container)
    return JSONResponse(
        status_code=status,
        content={"version": version, "error": {"code": code, "message": message},
                 "data": data},
        headers={"ETag": f'"{version}"'},
    )


def _version(container: AppContainer) -> int:
    """Глобальная версия состояния — та, что в ответе и в ETag."""
    try:
        return container.storage.version()
    except (ValueError, OSError):
        return 0


# ------------------------------------------------------------------ чтение


@router.get("/snapshot")
def snapshot(container: AppContainer = Depends(get_container)) -> JSONResponse:
    """Весь сезон: план + состояние + версия."""
    season = container.season_repo.load()
    return ok(container, {
        "season": {
            "id": season.id,
            "horizon": {
                "start": season.horizon_start.isoformat(),
                "end": season.horizon_end.isoformat(),
                "season_week_count": season.season_week_count,
            },
            "slots": len(season.slots),
            "equipment": len(season.equipment),
            "plans": [
                {
                    "id": p.id,
                    "status": p.status.value,
                    "goal": p.goal.target_friendly,
                    "race_date": p.goal.race_date.isoformat(),
                }
                for p in season.plans
            ],
        },
        "athlete": _athlete_dict(container),
    })


@router.get("/week/{season_week}")
def week(season_week: int, container: AppContainer = Depends(get_container)) -> JSONResponse:
    """Одна неделя."""
    found = container.season_repo.week(season_week)
    if found is None:
        return fail(container, "not_found", f"неделя W{season_week} не найдена",
                    status=404)
    sessions = container.fact_repo.list_for_week(season_week)
    loaded = container.season_repo.load()
    stored = container.season_repo.weeks()
    data = _week_dict(
        found, sessions, loaded.slots,
        earlier=[w for w in stored if w.season_week < season_week],
        compose_available=container.composer.available,
    )
    # Метрики формы — по всем сессиям недели. Считаются на лету: закрытая
    # неделя хранит агрегат, а текущая ещё не закрыта.
    data["metrics"] = _metrics_dict(container, found, sessions)
    return ok(container, data)


def _metrics_dict(
    container: AppContainer,
    week: Week,
    sessions: list[ActualSession],
) -> dict[str, Any]:
    """Метрики недели — из разборов тренировок."""
    metrics = container.metrics.week(week, sessions)
    return metrics.as_dict()


@router.get("/report/{season_week}")
def report(season_week: int,
           container: AppContainer = Depends(get_container)) -> JSONResponse:
    """Отчёт по неделе — Markdown, для анализа и правки плана.

    Текст собирается на сервере из недели, факта, разборов и
    макро-плана. Клиент только копирует его в буфер: правила отчёта
    живут в домене, и в двух местах сразу разъедутся.

    Отчёт — чтение: он ничего не меняет и ничего не сохраняет.
    """
    found = container.season_repo.week(season_week)
    if found is None:
        return fail(container, "not_found", f"неделя W{season_week} не найдена",
                    status=404)

    sessions = container.fact_repo.list_for_week(season_week)
    loaded = container.season_repo.load()
    athlete = container.athlete_repo.get()

    # Метрики по каждой тренировке — из разборов FIT.
    metrics_by_actual: dict[str, dict[str, Any]] = {}
    for session in sessions:
        metrics_by_actual[session.id] = container.metrics.workout(
            session.id).as_dict()

    rows = build_rows(found.workouts, sessions, metrics_by_actual)

    # Фаза недели — из макро-плана.
    plan = next((p for p in loaded.plans if p.status is PlanStatus.ACTIVE), None)
    macro_by_week = {
        entry.season_week: entry for entry in (plan.macro_weeks if plan else [])
    }
    macro = macro_by_week.get(season_week)

    # Неделя TSS — агрегат по тренировкам (не из закрытого саммари:
    # текущая неделя ещё не закрыта, а её нагрузка уже посчитана).
    week_metrics = container.metrics.week(found, sessions)

    # Объём бега по факту — только бег: километраж плана беговой, и
    # сравнивать его с километражом всех видов спорта нельзя.
    run_sessions = [s for s in sessions if s.sport is Sport.RUN]
    fact_run_km = sum(s.distance_m for s in run_sessions) / 1000.0
    fact_run_min = float(sum(s.duration_min for s in run_sessions))

    # Следующая неделя — предложенная. Если её нет — так и пишем.
    next_number = season_week + 1
    next_week = container.season_repo.week(next_number)
    next_items: list[dict[str, Any]] = []
    if next_week is not None:
        next_items = _next_week_items(next_week)

    next_macro = macro_by_week.get(next_number)
    key_works = _key_work_lines(container, found, sessions)
    data = ReportInput(
        season_week=season_week,
        week_start=found.start,
        week_end=found.end,
        phase_id=macro.phase_id if macro else None,
        phase_number=_phase_number(plan, macro.phase_id if macro else None),
        vdot=athlete.vdot,
        plan_run_km=macro.run_km if macro else None,
        next_week=next_items,
        next_week_number=next_number if next_week is not None else None,
        next_phase_id=next_macro.phase_id if next_macro else None,
        next_phase_number=_phase_number(plan, next_macro.phase_id if next_macro else None),
        next_week_exists=next_week is not None,
        key_works=key_works,
    )

    text = build_report(
        rows, data,
        week_tss=week_metrics.tss or None,
        fact_run_km=fact_run_km or None,
        fact_run_min=fact_run_min or None,
    )
    return ok(container, {"season_week": season_week, "markdown": text})


def _key_work_lines(container: AppContainer, week: Week,
                    sessions: list[ActualSession]) -> list[KeyWorkLine]:
    """Ключевые работы недели — метрики строго по рабочим отрезкам.

    Только выполненные тренировки типа T и I: по лёгкому бегу и
    длинному рабочих отрезков нет, а по R отрезки короткие и в общую
    картину не идут.
    """
    by_id = {s.id: s for s in sessions}
    lines: list[Any] = []
    for workout in week.workouts:
        if workout.sport is not Sport.RUN or not workout.actual_id:
            continue
        session = by_id.get(workout.actual_id)
        if session is None:
            continue
        letter = letter_for(workout)
        if letter not in ("T", "I"):
            continue
        detail = container.detail_repo.detail(session.id)
        if detail is None or not detail.splits:
            continue
        powers = power_by_lap(detail.splits, detail.series_power)
        row = key_work_row(detail.splits, work_spec_of(workout), powers)
        if row is None:
            continue
        lines.append(KeyWorkLine(
            day=day_label((workout.objective or {}).get("day")),
            letter=letter,
            work_spec=row.work_spec,
            work_pace_sec_per_km=row.work_pace_sec_per_km,
            work_watts=row.work_watts,
            work_hr=row.work_hr,
            work_ef=row.work_ef,
            hr_drift_bpm=row.hr_drift_bpm,
            hr_end_max=row.hr_end_max,
            power_fade_pct=row.power_fade_pct,
            compare_from=row.compare_from,
            compare_to=row.compare_to,
        ))
    return lines


def _phase_number(plan: Any, phase_id: str | None) -> int | None:
    """Номер фазы — по порядку фаз в плане."""
    if plan is None or not phase_id:
        return None
    for index, phase in enumerate(plan.phases, start=1):
        if phase.id == phase_id:
            return index
    return None


def _next_week_items(week: Week) -> list[dict[str, Any]]:
    """Тренировки предложенной недели — строки плана.

    Только бег: в анализе плана бега участвует бег, и строки о велосипеде
    и плавании в плане недели только шумят.
    """
    items: list[dict[str, Any]] = []
    for workout in sorted(
        week.workouts,
        key=lambda w: str((w.objective or {}).get("date") or ""),
    ):
        if workout.sport is not Sport.RUN:
            continue
        objective = workout.objective or {}
        items.append({
            "day": day_label(objective.get("day")),
            "letter": letter_for(workout),
            "label": _report_label(workout),
        })
    return items


def _report_label(workout: Workout) -> str:
    """Задание тренировки для плана — «8 км», «3×1600 м (отдых 1 мин)».

    Объём — из шагов тренировки: там же, где он и задан.

    **Длина отрезка, а не «N отрезков»** (ТЗ Кирилла, 04.12.2026):
    «3 отрезков» ничего не говорит о том, что именно делать, а «3×1600 м»
    говорит. Отдых — в скобках, если он задан.
    """
    distance_km = 0.0
    reps = 0
    rep_volume = 0.0
    rep_volume_min = 0.0
    rest_min = 0.0
    rest_m = 0.0
    for step in workout.steps:
        focus_value = step.focus_value or {}
        is_rep = bool(focus_value.get("set_reps"))
        if step.target_type.value == "distance":
            distance_km += float(step.target_value)
        if is_rep and step.role.value == "work" and not rep_volume and not rep_volume_min:
            # Первый рабочий шаг сета — сама работа: по нему объём
            # отрезка. Не по номеру блока: номер есть не всегда, а
            # рабочий шаг в сете всегда один и тот же по объёму.
            if step.target_type.value == "distance":
                rep_volume = float(step.target_value)
            else:
                rep_volume_min = float(step.target_value)
        if step.role.value == "rest":
            # Отдых — по роли шага: он не обязан нести `set_reps`, а
            # в плане сета он идёт отдельным шагом.
            if step.target_type.value == "time":
                rest_min = max(rest_min, float(step.target_value))
            else:
                rest_m = max(rest_m, float(step.target_value))
        if is_rep:
            reps = int(focus_value["set_reps"])
    if reps:
        if rep_volume:
            label = f"{reps}×{int(round(rep_volume))} м"
        elif rep_volume_min:
            label = f"{reps}×{int(round(rep_volume_min))} мин"
        else:
            label = f"{reps} отрезков"
        if rest_min:
            label += f" (отдых {_minutes_label(rest_min)})"
        elif rest_m:
            label += f" (отдых {int(round(rest_m))} м)"
        return label
    if distance_km >= 1000:
        return f"{distance_km / 1000:.0f} км"
    if distance_km > 0:
        return f"{distance_km:.0f} м"
    objective = workout.objective or {}
    return str(objective.get("name") or workout.kind or "")


def _minutes_label(minutes: float) -> str:
    """Минуты — «1 мин», «2 мин», «1.5 мин»."""
    value = round(minutes, 1)
    if value == int(value):
        return f"{int(value)} мин"
    return f"{value:g} мин"


@router.get("/actual/{season_week}")
def actual(season_week: int, container: AppContainer = Depends(get_container)) -> JSONResponse:
    """Факт недели."""
    sessions = container.fact_repo.list_for_week(season_week)
    return ok(container, {"sessions": [_session_dict(s) for s in sessions]})


@router.get("/metrics/{actual_id}")
def metrics(actual_id: str,
            container: AppContainer = Depends(get_container)) -> JSONResponse:
    """Метрики формы одной тренировки.

    Отдельный маршрут, а не поле в факте: метрики считаются из разбора
    FIT, а разбор может ещё не быть сделан. Пока его нет — метрик нет,
    и карточка тренировки это показывает.
    """
    session = container.fact_repo.get(actual_id)
    if session is None:
        return fail(container, "not_found", f"факт {actual_id} не найден",
                    status=404)
    return ok(container, container.metrics.workout(actual_id).as_dict())


@router.get("/weeks")
def weeks(container: AppContainer = Depends(get_container)) -> JSONResponse:
    """Список сохранённых недель — скелет без шагов."""
    return ok(container, {
        "weeks": [
            {
                "id": w.id,
                "season_week": w.season_week,
                "start": w.start.isoformat(),
                "end": w.end.isoformat(),
                "status": w.status.value,
            }
            for w in container.season_repo.weeks()
        ]
    })


@router.get("/current-week")
def current_week(container: AppContainer = Depends(get_container)) -> JSONResponse:
    """Текущая неделя сезона.

    Считает сервер: клиенту не знать про дату старта сезона. Неделя
    определяется по календарной дате — неделя начинается в воскресенье.
    """
    season = container.season_repo.load()
    today = container.clock.now()
    start = season.horizon_start
    if today < start:
        week = 1
    else:
        week = ((today - start).days // 7) + 1
        week = min(week, season.season_week_count)
    week_start = start + timedelta(days=7 * (week - 1))
    return ok(container, {
        "season_week": week,
        "today": today.isoformat(),
        "start": week_start.isoformat(),
        "end": (week_start + timedelta(days=6)).isoformat(),
    })


@router.get("/detail/{actual_id}")
def detail(actual_id: str,
           container: AppContainer = Depends(get_container)) -> JSONResponse:
    """Подробный разбор выполненной тренировки: агрегаты, отрезки, ряды."""
    found = container.detail_repo.detail(actual_id)
    if found is None:
        return fail(container, "not_found",
                    f"разбор тренировки {actual_id} не загружен", status=404)
    return ok(container, _detail_dict(found))


@router.get("/athlete")
def athlete(container: AppContainer = Depends(get_container)) -> JSONResponse:
    """Профиль атлета."""
    return ok(container, _athlete_dict(container))


@router.get("/ftp-estimate")
def ftp_estimate(container: AppContainer = Depends(get_container)) -> JSONResponse:
    """Оценка FTP по разобранным тренировкам.

    FTP не знает ни Garmin, ни FIT: это пороговая мощность, которую
    измеряют отдельно. Но её можно **оценить** по данным — 95-й
    перцентиль мощности в интервальных тренировках.

    Оценка не записывается в профиль сама: пока пользователь не
    подтвердит значение, нагрузка (TSS) не считается. Подставлять
    выдуманный порог — значит показывать правдоподобную цифру, которой
    никто не мерил.
    """
    details = []
    for week in container.season_repo.weeks():
        for session in container.fact_repo.list_for_week(week.season_week):
            detail = container.detail_repo.detail(session.id)
            if detail is not None:
                details.append(detail)
    estimate = estimate_ftp(details)
    athlete = container.athlete_repo.get()
    return ok(container, {
        "estimated_ftp_w": estimate,
        "current_ftp_w": athlete.ftp_w,
        "workouts_used": len(details),
    })


@router.post("/compose")
def compose(payload: ComposeIn,
            container: AppContainer = Depends(get_container)) -> JSONResponse:
    """Разобрать текст пожеланий в структуру тренировки.

    Это чтение, а не изменение: неделя не трогается, ничего не
    сохраняется. Пользователь сначала смотрит, что получилось, и только
    потом добавляет тренировку в неделю отдельной командой.

    Модель возвращает намерения («порог», «8 км»), домен подставляет
    зону пульса, темп и длительность по профилю атлета. Модель не
    придумывает числа — иначе ошибки шли бы оттуда, где их быть не
    должно.
    """
    from app.domain.composition import CompositionError

    if not container.composer.available:
        return fail(container, "degraded",
                    "предложение тренировки недоступно: нет ключа модели",
                    status=503)

    athlete = container.athlete_repo.get()
    paces = container.methodology_repo.training_paces()
    pace_by_zone = paces.pace_by_zone(athlete.vdot) if athlete.vdot else {}
    week = None
    if payload.season_week is not None:
        week = container.season_repo.week(payload.season_week)

    try:
        outcome = container.composer.compose(
            payload.text,
            athlete=athlete,
            pace_by_zone=pace_by_zone,
            week=week,
        )
    except CompositionError as error:
        return fail(container, "invalid_request", str(error))
    except ExternalSourceError as error:
        return fail(container, "degraded",
                    f"модель недоступна: {error.message}", status=503)

    return ok(container, outcome.as_dict())


@router.post("/import/preview")
def import_preview(payload: ImportIn,
                   container: AppContainer = Depends(get_container)) -> JSONResponse:
    """Разобрать JSON с тренировками — и показать, что получилось.

    Это чтение, а не изменение: неделя не трогается, ничего не
    сохраняется. Пользователь смотрит разбор и только потом добавляет
    тренировки в неделю отдельной командой — так же, как с разбором
    текста.

    Формат — тот же, что у разбора текста: `{name, sport, steps[],
    assumptions[]}`. Одна тренировка или массив в обёртке
    `{workouts: [...]}`.
    """
    from app.domain.composition import CompositionError, build_steps
    from app.domain.workout_import import WorkoutImportError
    from app.domain.workout_import_batch import parse_import_batch

    try:
        raw = _import_payload(payload)
        parsed = parse_import_batch(raw)
    except WorkoutImportError as error:
        return fail(container, "invalid_request", str(error))
    except CompositionError as error:
        return fail(container, "invalid_request", str(error))
    except ValueError as error:
        # Не JSON в поле — понятный отказ, а не падение на 500.
        return fail(container, "invalid_request", str(error))

    athlete = container.athlete_repo.get()
    paces = container.methodology_repo.training_paces()
    pace_by_zone = paces.pace_by_zone(athlete.vdot) if athlete.vdot else {}

    workouts: list[dict[str, Any]] = []
    for name, sport, intents, assumptions, _source in parsed:
        try:
            composition = build_steps(
                intents,
                athlete=athlete,
                pace_by_zone=pace_by_zone,
                assumptions=assumptions,
            )
        except CompositionError as error:
            return fail(container, "invalid_request", str(error))
        workouts.append(
            _imported_workout_dict(composition, name, sport, assumptions)
        )

    return ok(container, {"workouts": workouts})


@router.get("/slots")
def slots(container: AppContainer = Depends(get_container)) -> JSONResponse:
    """Окна тренировок — расписание, в которое раскладывается неделя.

    Окна принадлежат среде, а не конкретной неделе: одно и то же окно
    повторяется каждую неделю. Карточка атлета показывает их, чтобы было
    видно, куда вообще можно попасть.
    """
    loaded = container.season_repo.load()
    return ok(container, {"slots": [_slot_dict(s) for s in loaded.slots]})


@router.get("/season")
def season(container: AppContainer = Depends(get_container)) -> JSONResponse:
    """Скелет сезона: фазы, недели макро-плана и загруженные недели.

    Макро-план — весь сезон целиком: что в каждой неделе задумано, до
    всякой раскладки по слотам. Загруженные недели — те, что уже есть в
    хранилище: по ним видно, что закрыто, а что ещё впереди.
    """
    loaded = container.season_repo.load()
    plan = next((p for p in loaded.plans if p.status is PlanStatus.ACTIVE), None)
    stored = {w.season_week: w for w in container.season_repo.weeks()}

    macro_weeks: list[dict[str, Any]] = []
    if plan is not None:
        for entry in plan.macro_weeks:
            week = stored.get(entry.season_week)
            # Даты недели считает сервер: клиент знает только календарь
            # текущей недели, а не горизонт сезона.
            week_start = loaded.horizon_start + timedelta(days=7 * (entry.season_week - 1))
            macro_weeks.append({
                "season_week": entry.season_week,
                "phase_id": entry.phase_id,
                "focus": entry.focus,
                "goal_text": entry.goal_text,
                "run_km": entry.run_km,
                "total_h": entry.total_h,
                "sessions_target": entry.sessions_target,
                "deload": entry.deload,
                "status": week.status.value if week else None,
                "has_fact": bool(week and week.summary),
                "start": week_start.isoformat(),
                "end": (week_start + timedelta(days=6)).isoformat(),
            })

    phases = []
    if plan is not None:
        for phase in plan.phases:
            weeks = [w.season_week for w in plan.macro_weeks
                     if w.phase_id == phase.id]
            phases.append({
                "id": phase.id,
                "objective": phase.objective,
                "focus": phase.focus,
                "week_from": min(weeks) if weeks else None,
                "week_to": max(weeks) if weeks else None,
                "load_range": list(phase.load_range) if phase.load_range else None,
                "volume_range": (list(phase.volume_range)
                                 if phase.volume_range else None),
            })

    # Нагрузка сезона — по факту и разборам FIT.
    #
    # Считается здесь, а не берётся из саммари: у недели, закрытой до
    # появления метрик, в саммари нагрузки нет, а разборы FIT лежат в
    # хранилище — и TSS пересчитывается. Так нагрузка не зависит от
    # того, когда неделю закрыли.
    weeks_with_load: dict[int, list[dict[str, Any]]] = {}
    closed_weeks: set[int] = set()
    for stored_week in container.season_repo.weeks():
        sessions = container.fact_repo.list_for_week(stored_week.season_week)
        if not sessions:
            continue
        metrics = container.metrics.week(stored_week, sessions)
        if not metrics.per_workout:
            continue
        weeks_with_load[stored_week.season_week] = metrics.per_workout
        if stored_week.status is WeekStatus.CLOSED:
            closed_weeks.add(stored_week.season_week)

    load = season_load_summary(weeks_with_load, closed_weeks=closed_weeks)

    return ok(container, {
        "id": loaded.id,
        "load": load,
        "horizon": {
            "start": loaded.horizon_start.isoformat(),
            "end": loaded.horizon_end.isoformat(),
            "season_week_count": loaded.season_week_count,
        },
        "plans": [
            {"id": p.id, "status": p.status.value,
             "goal": p.goal.target_friendly,
             "race_date": p.goal.race_date.isoformat(),
             "venue": p.goal.venue}
            for p in loaded.plans
        ],
        "phases": phases,
        "macro_weeks": macro_weeks,
    })


# ------------------------------------------------------------------ команды


@router.post("/commands")
def run_command(payload: CommandIn,
                container: AppContainer = Depends(get_container)) -> JSONResponse:
    """Одна команда. Ничего не инициируется само — только по команде."""
    return _execute(payload, container)


@router.post("/commands/batch")
def run_batch(payload: BatchIn,
               container: AppContainer = Depends(get_container)) -> JSONResponse:
    """Несколько команд подряд. Каждая — со своим id, идемпотентность по id."""
    results = [_execute(command, container) for command in payload.commands]
    return ok(container, {"results": [json.loads(bytes(r.body)) for r in results]})


def _execute(payload: CommandIn, container: AppContainer) -> JSONResponse:
    """Выполнить команду: идемпотентность → применение → запись в журнал."""
    existing = container.command_log.get(payload.id)
    if existing is not None:
        # повтор с тем же id — тот же результат, команда не применяется второй раз
        return JSONResponse(
            status_code=200,
            content={"version": existing.get("new_version", 0),
                     "data": {"status": existing.get("status"), "replayed": True}},
        )

    try:
        command_type = CommandType(payload.type)
    except ValueError:
        return fail(container, "invalid_command", f"неизвестный тип команды: {payload.type}")

    command = Command(
        id=payload.id,
        type=command_type,
        target=payload.target,
        args=payload.args,
        reason=payload.reason,
        issued_at=payload.issued_at,
        expected_version=payload.expected_version,
    )

    try:
        result = _apply(command, container)
    except VersionConflictError as error:
        current = container.season_repo.load()
        return fail(container, "version_conflict",
                    f"состояние изменилось: ожидалась версия {error.expected}, "
                    f"сейчас {error.actual}",
                    data={"version": current.version}, status=409)
    except StorageBusyError:
        return fail(container, "busy", "хранилище занято другой записью", status=409)
    except ExternalSourceError as error:
        return fail(container, "degraded",
                    f"внешний источник недоступен: {error.source}", status=503)
    except DuplicateExternalIdError as error:
        return fail(container, "invalid_command", str(error))
    except Exception as error:  # noqa: BLE001 — доменная ошибка → понятный ответ
        return fail(container, "invalid_command", str(error))

    container.command_log.append(command, result)
    return ok(container, result)


def _apply(command: Command, container: AppContainer) -> dict[str, Any]:
    """Применить команду к состоянию. Здесь — только переходы, без файлов."""
    from app.services.week_lifecycle import (
        activate_week,
        close_week,
        link_actual,
        link_actual_session,
        place_unplaced,
        remove_workout,
        replan_remainder,
        set_feedback,
        unlink_actual,
        unplace_request,
    )
    from app.services.week_proposal import (
        plan_from_macro,
    )
    from app.services.week_proposal import (
        propose_week as propose_by_rules,
    )

    # Команды, не требующие недели: загрузка факта, разбор FIT и текст
    if command.type is CommandType.IMPORT_FIT:
        # Разбор FIT-файла активности: агрегаты, отрезки, ряды для графика.
        actual_id = str(command.args.get("actual_id", ""))
        fact = container.fact_repo.get(actual_id)
        if fact is None:
            raise ValueError(f"факт {actual_id} не найден")
        if not fact.external_id:
            raise ValueError(f"у факта {actual_id} нет id активности Garmin")
        fit_path = container.fit_port.fit_path_for(fact.external_id)
        if fit_path is None:
            raise ExternalSourceError(
                "garmin", f"нет FIT-файла для активности {fact.external_id}")
        athlete = container.athlete_repo.get()
        detail = parse_fit(
            fit_path,
            hr_max=athlete.hr_max or 182,
            zones=athlete.hr_zones or None,
        )
        detail.actual_id = actual_id
        container.detail_repo.save_detail(detail)
        return {
            "status": "applied",
            "actual_id": actual_id,
            "splits": len(detail.splits),
            "new_version": container.season_repo.load().version,
        }

    if command.type is CommandType.PULL_FACT:
        # Факт тянем за неделю, а не за сегодня: неделя — вс→сб, и
        # тренировка в понедельник ещё не «сегодняшняя».
        season = container.season_repo.load()
        start = season.horizon_start
        today = container.clock.now()
        week_start = start + timedelta(days=7 * (int(command.args.get("season_week", 0)) - 1))
        week_end = week_start + timedelta(days=6)
        if week_start > today:
            week_start = today - timedelta(days=6)
        sessions = container.activity_port.pull(
            week_start, week_end, command.args.get("sport"))
        # Выкачка не должна стирать связи, поставленные пользователем:
        # факт из Garmin приходит без `linked_workout_id`.
        sessions = preserve_fact_links(
            container.fact_repo.list_for_week(
                int(command.args.get("season_week", 0))), sessions)
        for session in sessions:
            container.fact_repo.upsert(session)
        # Разбор FIT — часть выкачки: без него у тренировки нет метрик
        # формы (зоны пульса, темп в зоне, нагрузка, каденция).
        # Разбор не может сорвать выкачку: он просто не делается, если
        # файла нет.
        parsed = container.detail_importer.import_many(sessions)
        return {
            "status": "applied",
            "pulled": [s.id for s in sessions],
            "skipped": [],
            "parsed": parsed["imported"],
            "not_parsed": parsed["skipped"],
            "new_version": container.season_repo.load().version,
        }

    if command.type is CommandType.NARRATE:
        text = container.narrator_port.explain(str(command.args.get("about", "")))
        return {"status": "applied", "text": text,
                "new_version": container.season_repo.load().version}

    if command.type is CommandType.UPDATE_ATHLETE:
        # Профиль атлета — нормативы, а не план. FTP нужен для нагрузки
        # (TSS): без него метрика не считается, и задать его — только
        # здесь.
        athlete = container.athlete_repo.get()
        ftp = command.args.get("ftp_w")
        updated_athlete = replace(
            athlete,
            ftp_w=float(ftp) if ftp is not None else athlete.ftp_w,
        )
        container.athlete_repo.update(updated_athlete)
        return {
            "status": "applied",
            "ftp_w": updated_athlete.ftp_w,
            "new_version": container.season_repo.load().version,
        }

    season_week = int(command.args.get("season_week", 0))
    week = container.season_repo.week(season_week)

    diff: list[dict[str, Any]] = []

    if command.type is CommandType.PROPOSE_WEEK and week is None:
        # Недели ещё нет в хранилище — она собирается с нуля: объём по
        # видам спорта из макро-плана сезона, качественная работа бега —
        # из правил Дэниэлса, раскладка по слотам — из среды.
        season = container.season_repo.load()
        updated = plan_from_macro(season, season_week, container.planner,
                                  container.methodology_repo.workout_templates())
    elif command.type is CommandType.ADD_COMPOSED_WORKOUT and week is None:
        # Неделя ещё не спланирована, а пользователь описал тренировку.
        # Неделя создаётся — но не целиком по макро-плану, а с этой
        # одной тренировкой: он хотел именно её. Всё остальное он
        # спланирует сам (кнопка «Спланировать неделю» рядом).
        updated = _add_composed_workout(command, None, container)
    elif command.type is CommandType.BULK_IMPORT_WORKOUTS:
        # Импорт нескольких тренировок из JSON. Разбор уже сделан
        # (маршрут `/import/preview`), здесь — только добавление в неделю
        # и то, чтобы все тренировки стали непривязанными.
        #
        # Ветка стоит **до** «неделя не найдена»: недели может ещё не
        # быть, и импорт её создаёт с тренировками.
        updated = _bulk_import_workouts(command, week, container)
    elif week is None:
        raise ValueError(f"неделя W{season_week} не найдена")
    elif command.type is CommandType.PROPOSE_WEEK:
        # Неделя предлагается заново по правилам методики: макро берётся
        # из текущей недели, качественная работа — из правил Дэниэлса.
        # Проверка статуса — в сервисе: закрытую и активную неделю
        # предлагать заново нельзя (I23: закрытая неделя не меняется).
        season = container.season_repo.load()
        rebuilt = propose_by_rules(season, week, container.planner,
                                   container.methodology_repo.workout_templates())
        # Выполненное возвращается на место: факт — это сделанная
        # работа, и перепредложение плана её не отменяет.
        #
        # Раньше propose собирал неделю с нуля и терял выполненное:
        # тренировки становились невыполненными, а факты продолжали
        # помнить свои тренировки. Связь разъезжалась (I44), и следующий
        # переплан падал на инварианте I7 — «запрос r7-other-3 без
        # размещения не в unplaced» (Кирилл, 22.11.2026).
        updated = _keep_done_workouts(rebuilt, week,
                                      container.fact_repo.list_for_week(
                                          season_week))
    elif command.type is CommandType.ACTIVATE_WEEK:
        # Активация — только после закрытия предыдущей недели (I45).
        # Правило живёт в сервисе, а не в маршруте: маршрут переводит.
        earlier = [w for w in container.season_repo.weeks()
                   if w.season_week < week.season_week]
        updated = activate_week(week, earlier)
    elif command.type is CommandType.PLACE_UNPLACED:
        # Ручная привязка висяка к окну: пользователь решил, когда эта
        # тренировка. Валидаций нет — мягкое расписание.
        slot_id = str(command.args.get("slot_id", ""))
        # День берём у окна: карточка тренировки должна показать тот
        # день, в который её положили, а не тот, на котором она была.
        day = command.args.get("day")
        if day is None:
            slot = next((s for s in container.season_repo.load().slots
                         if s.id == slot_id), None)
            day = slot.day if slot is not None else None
        updated = place_unplaced(
            week,
            str(command.args.get("request_id", "")),
            slot_id,
            command.args.get("start") or None,
            day,
        )
    elif command.type is CommandType.UNPLACE_REQUEST:
        # Обратное действие: вернуть размещённую тренировку в висяки.
        updated = unplace_request(
            week, str(command.args.get("request_id", "")))
    elif command.type is CommandType.REMOVE_WORKOUT:
        # Удалить тренировку — пока неделя не активна. Правило в сервисе.
        # Факты недели передаются: связь хранится с обеих сторон (I44),
        # и удалять тренировку, которую помнит факт, нельзя.
        updated = remove_workout(
            week,
            str(command.args.get("workout_id", "")),
            actuals=container.fact_repo.list_for_week(season_week),
        )
    elif command.type is CommandType.ADD_COMPOSED_WORKOUT:
        # Тренировка из разбора текста. Разбор уже сделан (маршрут
        # `/compose`), здесь — только создание и добавление в неделю.
        updated = _add_composed_workout(command, week, container)
    elif command.type is CommandType.CLOSE_WEEK:
        # Ритуал закрытия: вытянуть остаток факта → посчитать → записать.
        # Выкачка Garmin может не удаться (нет сети, нет ключа) — тогда
        # закрываем по тому факту, что уже есть: пользователь решил
        # закрыть, и отсутствие выкачки не должно его блокировать.
        _pull_remaining_fact(container, season_week, week)
        sessions = container.fact_repo.list_for_week(season_week)
        assessment = container.assessor.assess(week, sessions)
        # Метрики формы — часть итога недели: их считают при закрытии,
        # потому что до закрытия недели они ещё меняются.
        metrics = container.metrics.week(week, sessions)
        assessment.summary.metrics = metrics.as_dict()
        updated = close_week(week, assessment.summary)
    elif command.type is CommandType.REPLAN_REMAINDER:
        # Перепланировать остаток: сделанное (с фактом) остаётся на
        # месте, остальное возвращается в план, а неделя — в
        # `proposed`, где с ней работает обычный режим propose.
        #
        # **План не пересобирается.** Пересборка по правилам создаёт
        # тренировки заново — с теми же id, что у выполненных, — и в
        # неделе оказывалось 10 тренировок вместо 8, с задвоенными id.
        # Удаление дубликата идёт по запросу, а у дубликата и у
        # выполненной запрос один, — и удаление сносило выполненную
        # тренировку вместе с фактом (Кирилл, 22.11.2026).
        #
        # Теперь команда только отвязывает тренировки без факта от
        # слотов: их можно двигать заново.
        #
        # Факты недели передаются обязательно: связь хранится с обеих
        # сторон (I44), и они могут разъехаться — факт помнит
        # тренировку, а тренировка — нет. По одной стороне делить
        # нельзя: выполненное выглядело бы невыполненным.
        updated = replan_remainder(
            week, actuals=container.fact_repo.list_for_week(season_week))
    elif command.type is CommandType.LINK_ACTUAL:
        actual_id = str(command.args.get("actual_id", ""))
        workout_id = str(command.args.get("workout_id", ""))
        actual_session = container.fact_repo.get(actual_id)
        if actual_session is None:
            raise ValueError(f"факт {actual_id} не найден")
        updated = link_actual(week, workout_id, actual_session)
        # Обратная ссылка на факте: без неё факт снова предлагается к связыванию.
        container.fact_repo.upsert(
            link_actual_session(actual_session, workout_id))
        # Оценка приходит вместе с привязкой: человек оценивает тренировку
        # в момент, когда привязывает факт, а не отдельным шагом после.
        # Оценки в команде нет — привязка просто без неё.
        if "feedback" in command.args:
            workout = next((w for w in updated.workouts
                            if w.id == workout_id), None)
            if workout is None:
                raise ValueError(f"в неделе {week.id} нет тренировки {workout_id}")
            feedback = feedback_for_workout(workout, command.args.get("feedback"))
            updated = set_feedback(updated, workout_id, feedback.as_dict())
    elif command.type is CommandType.SET_FEEDBACK:
        # Субъективная оценка тренировки. Значения приводит домен: клиент
        # может прислать что угодно, и мусор отбрасывается, а не падает.
        workout_id = str(command.args.get("workout_id", ""))
        workout = next((w for w in week.workouts if w.id == workout_id), None)
        if workout is None:
            raise ValueError(f"в неделе {week.id} нет тренировки {workout_id}")
        feedback = feedback_for_workout(workout, command.args.get("feedback"))
        updated = set_feedback(week, workout_id, feedback.as_dict())
    elif command.type is CommandType.UNLINK_ACTUAL:
        workout_id = str(command.args.get("workout_id", ""))
        updated = unlink_actual(week, workout_id)
        # Ссылка снимается с факта, иначе он навсегда остаётся занятым.
        for session in container.fact_repo.list_for_week(season_week):
            if session.linked_workout_id == workout_id:
                session.linked_workout_id = None
                container.fact_repo.upsert(session)
    else:
        raise ValueError(f"команда {command.type} пока не реализована")

    version = container.season_repo.put_week(updated, command.expected_version)
    before = week.status.value if week is not None else "нет"
    diff.append({"path": f"week.W{season_week}", "before": before,
                 "after": updated.status.value})
    return {"status": "applied", "new_version": version, "diff": diff,
            "consequences": {"scope": "local", "affected": [f"W{season_week}"]},
            "warnings": []}


def _keep_done_workouts(rebuilt: Week, original: Week,
                         actuals: list[Any]) -> Week:
    """Вернуть выполненные тренировки в пересобранную неделю.

    Пересборка по правилам делает новый план — и в нём нет тренировок,
    которые уже выполнены: у них есть факт, а не намерение на будущее.
    Но факт не теряется: выполненное остаётся в неделе, на своём месте
    и со своей связью.

    Что делаем:
      - выполненные тренировки, их запросы и размещения — возвращаем;
      - их факты остаются связанными (факт живёт в хранилище фактов,
        ссылка на тренировку — в тренировке).

    Выполненной считается тренировка, которую помнит факт, — по обеим
    сторонам связи (I44). Разъезд сторон и был причиной падения: после
    propose факт помнил тренировку, а у тренировки `actual_id` был
    пуст, и следующий переплан считал её невыполненной.

    `unplaced` собирается как **все запросы без размещения**: иначе
    выполненный запрос без размещения выпадает из обеих корзин, и
    инвариант I7 падает (Кирилл, 22.11.2026).
    """
    done_by_id = {w.id for w in original.workouts if w.actual_id}
    done_by_fact = {
        session.linked_workout_id
        for session in actuals
        if session.linked_workout_id
    }
    done_ids = done_by_id | done_by_fact

    actual_by_workout: dict[str, str] = {
        w.id: w.actual_id for w in original.workouts if w.actual_id
    }
    for session in actuals:
        if (session.linked_workout_id
                and session.id not in actual_by_workout.values()):
            actual_by_workout[session.linked_workout_id] = session.id

    done_workouts = [
        _as_done(w, actual_by_workout.get(w.id))
        for w in original.workouts
        if w.id in done_ids
    ]
    if not done_workouts:
        return rebuilt

    done_request_ids = {w.request_id for w in done_workouts}
    done_requests = [r for r in original.requests
                     if r.id in done_request_ids]
    done_assignments = [
        a for a in original.assignments if a.request_id in done_request_ids
    ]

    # Размещения выполненного — в начало: порядок размещённых тренировок
    # на экране идёт по времени, и выполненное было раньше остального.
    #
    # Выполненные **заменяют** одноимённые из пересборки, а не
    # добавляются к ним: пересборка даёт свои тренировки с теми же id
    # (`w-r7-1…`, `w-ofp-1`), и без замены в неделе снова окажутся
    # дубликаты — ровно то, из-за чего неделя выглядела «10 тренировок
    # вместо 8».
    done_workout_ids = {w.id for w in done_workouts}
    done_request_id_set = {r.id for r in done_requests}

    assignments = done_assignments + [
        a for a in rebuilt.assignments if a.request_id not in done_request_id_set
    ]
    workouts = done_workouts + [
        w for w in rebuilt.workouts if w.id not in done_workout_ids
    ]
    requests = done_requests + [
        r for r in rebuilt.requests if r.id not in done_request_id_set
    ]

    # unplaced — все запросы без размещения.
    placed_ids = {a.request_id for a in assignments}
    unplaced = [r for r in requests if r.id not in placed_ids]

    merged = rebuilt.copy_with(
        status=WeekStatus.PROPOSED,
        requests=requests,
        assignments=assignments,
        unplaced=unplaced,
        workouts=workouts,
    )
    merged.validate()
    return merged


def _import_payload(payload: ImportIn) -> Any:
    """Что именно прислали: разобранный объект или строка с JSON.

    Вставка JSON в поле — это строка. Если это не JSON, отказ должен
    быть понятным: «это не JSON», а не «KeyError: 'name'».
    """
    if payload.payload is not None:
        return payload.payload
    body_text = (payload.text or "").strip()
    if not body_text:
        raise ValueError("нечего разбирать: вставь JSON с тренировками")
    try:
        return json.loads(body_text)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"это не JSON: {error.msg} (позиция {error.pos})"
        ) from error


def _imported_workout_dict(
    composition: Any,
    name: str,
    sport: Sport,
    assumptions: list[str],
) -> dict[str, Any]:
    """Собранная тренировка → вид для экрана разбора.

    Тот же вид, что у разбора текста: шаги, объём, длительность и «что
    я додумал». Сериализация — та же (`Composition.as_dict`), чтобы
    экраны разбора не разъехались.
    """
    view: dict[str, Any] = dict(composition.as_dict())
    view["name"] = name
    view["sport"] = sport.value
    view["assumptions"] = list(assumptions)
    return view


def _add_composed_workout(
    command: Command,
    week: Week | None,
    container: AppContainer,
) -> Week:
    """Добавить разобранную тренировку в неделю — висяком.

    Висяк, а не в окно: время и место выбирает пользователь, система
    ничего за него не решает (решение Кирилла).

    Тренировка создаётся из намерений, которые пришли с разбором: модель
    сказала «порог», домен подставил зону и темп. Здесь ничего не
    пересчитывается — разбор уже сделан, его результат приходит в
    команде.

    `week` может быть None: недели ещё нет, и пользователь описал
    тренировку для ещё не спланированной недели. Тогда неделя
    создаётся — с этой одной тренировкой, а не по макро-плану.
    """
    from app.domain.composition import WorkoutIntent, build_steps
    from app.domain.enums import Sport, StepRole, TargetType

    season_week = int(command.args.get("season_week", 0))

    intents_raw = command.args.get("intents") or []
    if not isinstance(intents_raw, list) or not intents_raw:
        raise ValueError("в команде нет ни одного намерения")

    intents: list[WorkoutIntent] = []
    for item in intents_raw:
        if not isinstance(item, dict):
            continue
        try:
            role = StepRole(str(item.get("role") or "work"))
            sport = Sport(str(item.get("sport") or "run"))
            target_type = TargetType(str(item.get("target_type") or "distance"))
        except ValueError:
            continue
        try:
            target_value = float(item.get("target_value") or 0.0)
        except (TypeError, ValueError):
            continue
        if target_value <= 0:
            continue
        try:
            rest_type = TargetType(str(item.get("rest_type") or "distance"))
        except ValueError:
            rest_type = TargetType.DISTANCE
        try:
            rest_value = float(item.get("rest_value") or 0.0)
        except (TypeError, ValueError):
            rest_value = 0.0
        try:
            reps = max(1, int(item.get("reps") or 1))
        except (TypeError, ValueError):
            reps = 1
        intents.append(WorkoutIntent(
            role=role,
            sport=sport,
            target_type=target_type,
            target_value=target_value,
            intent=str(item.get("intent") or "easy"),
            label=str(item.get("label") or ""),
            reps=reps,
            notes=str(item.get("notes") or ""),
            rest_type=rest_type,
            rest_value=max(0.0, rest_value),
        ))
    if not intents:
        raise ValueError("намерения не разобрались")

    athlete = container.athlete_repo.get()
    paces = container.methodology_repo.training_paces()
    pace_by_zone = paces.pace_by_zone(athlete.vdot) if athlete.vdot else {}
    composition = build_steps(
        intents,
        athlete=athlete,
        pace_by_zone=pace_by_zone,
        assumptions=[str(a) for a in (command.args.get("assumptions") or [])],
    )
    name = str(command.args.get("name") or "").strip() or composition.name

    # Идентификаторы — случайные: команда может прийти повторно, и
    # тренировка должна быть одна, а не две одинаковые.
    suffix = uuid4().hex[:8]
    workout_id = f"w-composed-{suffix}"
    request_id = f"r-composed-{suffix}"

    steps = [s.step for s in composition.steps]
    duration = round(sum(s.duration_min for s in steps), 2)
    objective: dict[str, Any] = {"name": name}
    if composition.assumptions:
        objective["assumptions"] = list(composition.assumptions)
    source_text = str(command.args.get("source_text") or "")
    if source_text:
        objective["source_text"] = source_text

    request = Request(
        id=request_id,
        sport=composition.sport,
        kind="composed",
        focus=name,
        duration_min=int(round(duration)),
    )
    workout = Workout(
        id=workout_id,
        request_id=request_id,
        sport=composition.sport,
        kind="composed",
        focus=name,
        objective=objective,
        steps=steps,
        duration_min=duration,
        rationale="Тренировка из твоего описания.",
    )

    updated = _week_with_composed(
        week,
        request=request,
        workout=workout,
        season_week=season_week,
        container=container,
    )
    updated.validate()
    return updated


def _bulk_import_workouts(
    command: Command,
    week: Week | None,
    container: AppContainer,
) -> Week:
    """Импортировать тренировки из JSON — все непривязанными.

    **Только пока неделя не активна.** Активная неделя исполняется:
    её тренировки привязаны к факту, и добавление новых в план значило бы
    менять то, что уже начали делать. Закрытая неделя не меняется
    вообще (I23).

    Проверка статуса — в сервисе (`check_import_allowed`), а не здесь:
    правило живёт в домене, маршрут только переводит.

    Тренировки становятся **висяками**: время и окно выбирает
    пользователь, система ничего за него не решает. Привязки к факту
    не происходит — факт пользователь ставит сам.
    """
    from app.domain.composition import build_steps
    from app.domain.workout_import_batch import parse_import_batch
    from app.services.workout_import_service import (
        check_import_allowed,
        week_with_imported,
        workouts_from_intents,
    )

    check_import_allowed(week)

    season_week = int(command.args.get("season_week", 0))
    # Команда несёт **исходный JSON**, а не результат разбора: разбор
    # делает сервер, тем же кодом, что и предпросмотр. Клиенту не надо
    # знать доменный вид тренировки — иначе формат расползёлся бы по
    # двум местам.
    raw = command.args.get("payload")
    if raw is None and command.args.get("text") is not None:
        raw = _import_payload(ImportIn(text=str(command.args["text"])))
    items = parse_import_batch(raw)

    athlete = container.athlete_repo.get()
    paces = container.methodology_repo.training_paces()
    pace_by_zone = paces.pace_by_zone(athlete.vdot) if athlete.vdot else {}

    pairs: list[tuple[Request, Workout]] = []
    for name, sport, intents, assumptions, source_text in items:
        composition = build_steps(
            intents,
            athlete=athlete,
            pace_by_zone=pace_by_zone,
            assumptions=assumptions,
        )
        steps = [step.step for step in composition.steps]
        duration = round(sum(step.duration_min for step in steps), 2)
        distance = steps_distance_km(steps) * 1000.0
        suffix = uuid4().hex[:8]
        request, workout = workouts_from_intents(
            name=name,
            sport=sport,
            intents=[],
            composition_steps=steps,
            duration_min=duration,
            distance_m=distance,
            assumptions=list(composition.assumptions),
            source_text=source_text,
            workout_id=f"w-import-{suffix}",
            request_id=f"r-import-{suffix}",
        )
        pairs.append((request, workout))

    if week is None:
        week = _empty_week_for_import(season_week, container)

    updated = week_with_imported(week, pairs)
    return updated


def _empty_week_for_import(season_week: int,
                            container: AppContainer) -> Week:
    """Пустая `proposed`-неделя для импорта.

    Не по макро-плану: пользователь описал конкретные тренировки, а не
    всю неделю. Остальное он планирует сам.
    """
    season = container.season_repo.load()
    plan = next((p for p in season.plans if p.status is PlanStatus.ACTIVE), None)
    macro = plan.macro_week(season_week) if plan is not None else None
    week_start = season.horizon_start + timedelta(days=7 * (season_week - 1))
    week_end = week_start + timedelta(days=6)
    focus = (macro.goal_text or macro.focus) if macro else "Импорт тренировок"
    return Week(
        id=f"W{season_week}",
        plan_id=plan.id if plan is not None else "",
        season_week=season_week,
        start=week_start,
        end=week_end,
        status=WeekStatus.PROPOSED,
        focus=focus,
        load_target={"hours": 0.0, "sessions": 0.0, "distance_m": 0.0},
        requests=[],
        assignments=[],
        unplaced=[],
        workouts=[],
    )


def _week_with_composed(
    week: Week | None,
    request: Request,
    workout: Workout,
    season_week: int,
    container: AppContainer,
) -> Week:
    """Неделя с добавленной тренировкой-висяком.

    Недели ещё нет — создаётся пустая `proposed`-неделя с этой одной
    тренировкой. Не по макро-плану: пользователь описал конкретную
    тренировку, а не всю неделю. Остальное он спланирует сам.
    """
    if week is not None:
        updated = week.copy_with(
            requests=list(week.requests) + [request],
            unplaced=list(week.unplaced) + [request],
            workouts=list(week.workouts) + [workout],
        )
        updated.validate()
        # Цель недели пересчитывается: тренировка из разбора стала
        # частью плана, и счётчики «N из M» должны её учитывать.
        return recompute_load_target(updated)

    season = container.season_repo.load()
    plan = next((p for p in season.plans if p.status is PlanStatus.ACTIVE), None)
    macro = plan.macro_week(season_week) if plan is not None else None
    week_start = season.horizon_start + timedelta(days=7 * (season_week - 1))
    week_end = week_start + timedelta(days=6)
    focus = (macro.goal_text or macro.focus) if macro else "Тренировка из описания"
    return Week(
        id=f"W{season_week}",
        plan_id=plan.id if plan is not None else "",
        season_week=season_week,
        start=week_start,
        end=week_end,
        status=WeekStatus.PROPOSED,
        focus=focus,
        # Нагрузка недели — пока только эта тренировка: неделя не
        # спланирована, и макро-план к ней ещё не применён.
        load_target={
            "hours": round(workout.duration_min / 60.0, 2),
            "sessions": 1.0,
            "distance_m": workout_distance_m(workout),
        },
        requests=[request],
        unplaced=[request],
        workouts=[workout],
    )


def _pull_remaining_fact(
    container: AppContainer,
    season_week: int,
    week: Week,
) -> list[str]:
    """Вытянуть остаток факта недели перед закрытием.

    Первый шаг ритуала закрытия: «вытянуть остаток факта → сопоставить
    руками → посчитать и записать». Сопоставление — руками, а выкачка
    может быть нечем: Garmin недоступен, ключа нет, сети нет.

    Недоступность источника — не повод отказывать в закрытии: закрываем
    по тому факту, что уже есть, и говорим, что выкачка не удалась.
    Связи пользователя при этом сохраняются.
    """
    try:
        sessions = container.activity_port.pull(week.start, week.end)
    except ExternalSourceError:
        return []

    preserved = preserve_fact_links(
        container.fact_repo.list_for_week(season_week), sessions)
    for session in preserved:
        container.fact_repo.upsert(session)
    return [s.id for s in preserved]


@router.post("/narrate")
def narrate(payload: NarrateIn,
            container: AppContainer = Depends(get_container)) -> JSONResponse:
    """Текстовое объяснение. Нарратор не считает и не применяет."""
    text = container.narrator_port.explain(payload.about, payload.diff)
    return ok(container, {"text": text})


# ------------------------------------------------------------------ события


@router.get("/events")
def events(container: AppContainer = Depends(get_container)) -> StreamingResponse:
    """SSE: изменения версии.

    Односторонний поток «сервер → клиент». Heartbeat каждые 25 секунд —
    чтобы прокси не рвал соединение.
    """
    async def stream() -> AsyncIterator[str]:
        # Версия — та же глобальная, что в снапшоте и в ETag. Если SSE
        # отдаёт версию сезона, клиент видит расхождение и перезагружает
        # данные при каждом событии.
        last = _version(container)
        yield f"data: {json.dumps({'version': last, 'changed': []})}\n\n"
        while True:
            import asyncio

            await asyncio.sleep(25)
            current = _version(container)
            if current != last:
                last = current
                yield f"data: {json.dumps({'version': current, 'changed': []})}\n\n"
            else:
                yield ": heartbeat\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            # Сжатие потока ломает поток: буферизация съедает heartbeat
            # и события приходят пачками вместо сразу.
            "Content-Encoding": "identity",
        },
    )


# ------------------------------------------------------------------ сериализация


def _week_dict(
    week: Week,
    sessions: list[ActualSession] | None = None,
    slots: list[Any] | None = None,
    earlier: list[Week] | None = None,
    compose_available: bool = True,
) -> dict[str, Any]:
    # Окно тренировки: слот. Тренировка знает свой слот через размещение
    # запроса, а не напрямую.
    slot_by_id = {s.id: s for s in (slots or [])}
    assignment_by_request = {a.request_id: a for a in week.assignments}
    # Тренировка по запросу: у каждого запроса недели есть своя
    # тренировка (инвариант I20), и по ней висяк показывает детали.
    workout_by_request = {w.request_id: w for w in week.workouts}

    data: dict[str, Any] = {
        "id": week.id,
        "season_week": week.season_week,
        "start": week.start.isoformat(),
        "end": week.end.isoformat(),
        "status": week.status.value,
        "focus": week.focus,
        "load_target": week.load_target,
        "requests": [
            {"id": r.id, "sport": r.sport.value, "kind": r.kind, "focus": r.focus,
             "duration_min": r.duration_min}
            for r in week.requests
        ],
        "assignments": [
            {"request_id": a.request_id, "slot_id": a.slot_id, "start": a.start,
             "duration_min": a.duration_min}
            for a in week.assignments
        ],
        # Непривязанные тренировки — с деталями.
        #
        # Висяк показывается списком, но по нему должно быть видно, что
        # это за тренировка: название, структура, шаги. Иначе
        # пользователь знает только «Лёгкий бег, 46 мин» и решает,
        # куда её поставить, вслепую. Детали берём из тренировки
        # запроса — она у висяка одна и та же, что и в списке.
        "unplaced": [
            _unplaced_dict(r, workout_by_request.get(r.id))
            for r in week.unplaced
        ],
        # Окна недели — чтобы клиент мог предложить, куда привязать
        # висяка: без них привязка вручную невозможно.
        "slots": [_slot_dict(s) for s in sorted(
            slots or [], key=lambda s: (s.day, s.start))],
        "workouts": [
            _workout_dict(w, week, slot_by_id, assignment_by_request)
            for w in week.workouts
        ],
        "summary": _summary_dict(week.summary) if week.summary else None,
    }
    # Факт недели против плана: «N из M». Считается по всем активностям
    # недели — связанным и нет.
    data["progress"] = week_progress(week, sessions or [])
    # Можно ли активировать неделю. Правило — на сервере (I45): пока
    # предыдущая неделя не закрыта, активация следующей недоступна.
    data["can_activate"] = activation_blocker(week, earlier or []) is None
    data["activate_blocked_by"] = activation_blocker(week, earlier or [])
    # Доступен ли разбор текста в тренировку. Без ключа модели кнопку
    # «Предложить тренировку» лучше не показывать, чем показывать и
    # отказывать.
    data["compose_available"] = compose_available
    return data


def _steps_dict(steps: Any) -> list[dict[str, Any]]:
    """Шаги тренировки — плоский список."""
    return [
        {
            "id": s.id,
            "role": s.role.value,
            "sport": s.sport.value,
            "target_type": s.target_type.value,
            "target_value": s.target_value,
            "focus": s.focus.value,
            "focus_value": s.focus_value,
            "duration_min": s.duration_min,
            "label": s.label,
            "notes": s.notes,
            "group": s.group,
            "round": s.round,
        }
        for s in steps
    ]


def _unplaced_dict(request: Any, workout: Any = None) -> dict[str, Any]:
    """Непривязанная тренировка — с деталями.

    Висяк показывается списком, и по нему должно быть видно, что это за
    тренировка: название, структура, шаги. Иначе пользователь знает
    только «Лёгкий бег, 46 мин» и решает, куда её поставить, вслепую.

    Детали берём из тренировки запроса: она у висяка одна и та же, что
    и в списке размещённых, — иначе карточка и детали показывали бы
    разное.
    """
    data: dict[str, Any] = {
        "id": request.id,
        "sport": request.sport.value,
        "kind": request.kind,
        "focus": request.focus,
        "duration_min": request.duration_min,
        "name": request.focus,
        "objective": {},
        "steps": [],
        "rationale": None,
    }
    if workout is None:
        return data
    objective = dict(workout.objective or {})
    data["name"] = objective.get("name") or workout.focus or request.focus
    data["focus"] = workout.focus or request.focus
    data["duration_min"] = workout.duration_min
    data["distance_m"] = workout_distance_m(workout)
    # id висяка — это id запроса, а тренировка своя. Обе нужны: по
    # запросу ищется висяк, по тренировке — сама тренировка (удаление).
    data["workout_id"] = workout.id
    data["request_id"] = workout.request_id
    # Факт висяка: висяк с фактом — это выполненная тренировка,
    # потерявшая размещение (например, после переплана остатка).
    # Клиент по нему не показывает корзину: выполненное не удаляется.
    data["actual_id"] = workout.actual_id
    data["objective"] = objective
    data["steps"] = _steps_dict(workout.steps)
    data["rationale"] = workout.rationale
    return data


def _summary_dict(summary: WeekSummary) -> dict[str, Any]:
    return {
        "week_id": summary.week_id,
        "closed_at": summary.closed_at,
        "totals": summary.totals,
        "verdict": summary.verdict,
        "missed": summary.missed,
        "extra": summary.extra,
        "deviations": summary.deviations,
        "intensity": summary.intensity,
        "per_session": summary.per_session,
        # Метрики формы — посчитаны при закрытии недели.
        "metrics": summary.metrics,
    }


def _session_dict(session: ActualSession) -> dict[str, Any]:
    return {
        "id": session.id,
        "date": session.date.isoformat(),
        "sport": session.sport.value,
        "duration_min": session.duration_min,
        "distance_m": session.distance_m,
        "hr_avg": session.hr_avg,
        "hr_max": session.hr_max,
        "moderate_min": session.moderate_min,
        "vigorous_min": session.vigorous_min,
        "source": session.source.value,
        "external_id": session.external_id,
        "linked_workout_id": session.linked_workout_id,
    }


def _detail_dict(detail: WorkoutDetail) -> dict[str, Any]:
    """Разбор тренировки в ответе API."""
    return {
        "actual_id": detail.actual_id,
        "duration_s": detail.duration_s,
        "elapsed_s": detail.elapsed_s,
        "distance_m": detail.distance_m,
        "ascent_m": detail.ascent_m,
        "descent_m": detail.descent_m,
        "avg_hr": detail.avg_hr,
        "max_hr": detail.max_hr,
        "avg_cadence": detail.avg_cadence,
        "max_cadence": detail.max_cadence,
        "avg_power_w": detail.avg_power_w,
        "max_power_w": detail.max_power_w,
        "normalized_power_w": detail.normalized_power_w,
        "calories": detail.calories,
        "hr_zone_minutes": {
            zone: round(value, 1)
            for zone, value in detail.hr_zone_minutes.items()
        },
        "cadence_source": detail.cadence_source,
        "power_source": detail.power_source,
        "splits": [
            {
                "index": s.index,
                "duration_s": s.duration_s,
                "distance_m": s.distance_m,
                "avg_hr": s.avg_hr,
                "max_hr": s.max_hr,
                "avg_cadence": s.avg_cadence,
                "avg_speed_mps": s.avg_speed_mps,
                "ascent_m": s.ascent_m,
            }
            for s in detail.splits
        ],
        "series": {
            "hr": [list(point) for point in detail.series_hr],
            "cadence": [list(point) for point in detail.series_cadence],
            "power": [list(point) for point in detail.series_power],
            "distance": [list(point) for point in detail.series_distance],
        },
    }


def _workout_dict(
    workout: Any,
    week: Week,
    slot_by_id: dict[str, Any],
    assignment_by_request: dict[str, Any],
) -> dict[str, Any]:
    """Тренировка недели — с днём и датой.

    День и дата берутся из окна, в которое тренировка попала: окно
    принадлежит среде, и тренировка без окна (висяк) дня не имеет.
    """
    assignment = assignment_by_request.get(workout.request_id)
    slot = slot_by_id.get(assignment.slot_id) if assignment else None
    day_name, date_iso = _workout_day_date(
        week.start,
        slot.day if slot else None,
        workout.time,
    )
    objective = dict(workout.objective or {})
    # `objective.day` в данных — номер дня (0 — воскресенье). На экране
    # нужен день по-русски, поэтому нормализуем здесь, на границе API.
    objective_day = objective.get("day")
    if isinstance(objective_day, int):
        objective["day"] = _weekday_name(objective_day)
    objective.setdefault("day", day_name)
    objective.setdefault("date", date_iso)
    objective.setdefault("slot_id", slot.id if slot else "")
    return {
        "id": workout.id,
        "request_id": workout.request_id,
        "sport": workout.sport.value,
        "kind": workout.kind,
        "focus": workout.focus,
        "objective": objective,
        "location": workout.location,
        "time": workout.time,
        "day": day_name,
        "date": date_iso,
        "slot_id": slot.id if slot else "",
        "rationale": workout.rationale,
        "duration_min": workout.duration_min,
        # Километраж плана — по шагам с дистанцией. Без него в плашке
        # тренировки только минуты, а «55 мин» ничего не говорит о том,
        # длинная это тренировка или нет.
        "distance_m": workout_distance_m(workout),
        "status": workout.status.value,
        "actual_id": workout.actual_id,
        # Оценка тренировки — вместе с видом работы: клиент по виду
        # работы решает, какие поля показывать в форме, а по оценке —
        # что уже отмечено.
        "feedback": workout.feedback or {},
        "feedback_kind": workout_kind_of(workout),
        "steps": _steps_dict(workout.steps),
    }


# Названия зон пульса атлета — по-русски.
#
# Профиль задаёт семь зон без названий: «Z1 100–118» на экране читается
# как код, а не как зона. Названия живут здесь, а не в профиле: профиль —
# это нормативы атлета, а «восстановление» и «выносливость» — слова
# про его зоны, а не про его пульс.
HR_ZONE_NAMES = {
    "Z1": "Восстановление",
    "Z2": "Лёгкая",
    "Z3": "Выносливость",
    "Z4": "Темповая",
    "Z5": "Пороговая",
    "Z6": "Суперпороговая",
    "Z7": "VO2max",
}


def _hr_zone_names(zones: dict[str, tuple[int, int]]) -> dict[str, str]:
    """Названия зон пульса — по коду зоны.

    Зона, которой нет в словаре, остаётся без названия: придумывать
    имя для неизвестной зоны нельзя.
    """
    return {
        name: HR_ZONE_NAMES[name]
        for name in zones
        if name in HR_ZONE_NAMES
    }


def _athlete_dict(container: AppContainer) -> dict[str, Any]:
    profile = container.athlete_repo.get()
    paces = container.methodology_repo.training_paces()
    return {
        "vdot": profile.vdot,
        "hr_zones": {
            name: {"low": low, "high": high}
            for name, (low, high) in profile.hr_zones.items()
        },
        # Названия зон пульса — по-русски. Коды «Z1…Z7» на экране
        # ничего не значат, а карточка профиля ими и раньше не
        # пользовалась: зоны показывались только на графике разбора.
        "hr_zone_names": _hr_zone_names(profile.hr_zones),
        # Темпы на текущей форме — по VDOT, из справочника Дэниэлса.
        # Считает домен: клиент таблицу не знает и дублировать её не
        # должен.
        "pace_zones": pace_zone_rows(profile, paces),
        "hr_max": profile.hr_max,
        "rhr": profile.rhr,
        "lth": profile.lth,
        "weight_kg": profile.weight_kg,
        "injuries": profile.injuries,
        "form": _form_text(profile.form),
        "form_code": profile.form or "",
        # FTP — пороговая мощность. Без неё нагрузка (TSS) не считается.
        "ftp_w": profile.ftp_w,
        # Сколько беговых сессий в неделю — форма спортсмена.
        "runs_per_week": profile.runs_per_week,
    }


# Дни недели по-русски. Неделя сезона начинается с воскресенья (вс→сб),
# поэтому `slot.day` = 0 — это воскресенье.
DAY_NAMES = ("ВС", "ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ")

# Состояние атлета — кодом из пайплайна. На экране нужен текст:
# «recovering_after_back_injury» читается как ошибка, а не как состояние.
FORM_NAMES = {
    "recovering_after_back_injury": "Восстановление после травмы спины",
    "fresh": "Форма хорошая",
    "peaking": "Форма на пике",
    "tired": "Усталость",
    "injured": "Травма",
    "unknown": "—",
}


def _form_text(form: str | None) -> str:
    """Состояние атлета по-русски."""
    if not form:
        return "—"
    return FORM_NAMES.get(form, form)


def _slot_dict(slot: Any) -> dict[str, Any]:
    """Окно тренировки — для карточки атлета и выбора места для тренировки."""
    day = int(slot.day)
    return {
        "id": slot.id,
        "day": day,
        "day_name": DAY_NAMES[day] if 0 <= day < len(DAY_NAMES) else "",
        "start": slot.start,
        "end": slot.end,
        "capacity_min": slot.capacity_min,
        "equipment_ids": list(slot.equipment_ids),
        # Что в этом окне невозможно: велотренажёра на асфальте нет.
        "forbidden_sports": sorted(s.value for s in slot.forbidden_sports),
        "note": slot.note,
    }


def _weekday_name(day: int) -> str:
    """День недели по-русски из номера (0 — воскресенье)."""
    return DAY_NAMES[day] if 0 <= day < len(DAY_NAMES) else ""


def _workout_day_date(
    week_start: date,
    slot_day: int | None,
    slot_start: str | None,
) -> tuple[str, str]:
    """День недели и дата тренировки — по её окну.

    Окно задаёт и день, и время: тренировка без окна (висяк) дня не
    имеет, и показывать ей чужую дату нельзя.
    """
    if slot_day is None or slot_start is None:
        return ("", "")
    day = int(slot_day)
    if not 0 <= day < len(DAY_NAMES):
        return ("", "")
    # Неделя начинается с воскресенья: смещение дня — это сам номер дня.
    offset = day
    day_date = week_start + timedelta(days=offset)
    return (_weekday_name(day), day_date.isoformat())
