"""Импорт тренировок из JSON: доменный сервис.

ТЗ (29.11.2026): кнопка Bulk Import, в поле вставляется JSON с
тренировками, они появляются в плане недели как непривязанные.
Доступно, только пока неделя не активна.

Правила, которые здесь зафиксированы:

- **неделя `proposed` или её нет** — импорт есть;
- **неделя `active` или `closed`** — импорта нет: план исполняется, и
  добавлять в него тренировки — значит менять то, что уже начали делать;
- тренировки добавляются **непривязанными** (висяками): время и окно
  выбирает пользователь;
- тренировки **не привязываются** ни к чему автоматически: ни к факту,
  ни к окну.

**Проверка формата — отдельным шагом до разбора.** Файл сначала
сверяется со схемой формата (отдельный артефакт репозитория), и только
потом разбирается доменом. Схема отвечает на вопрос «такой файл вообще
подходит по форме», домен — «что в нём написано». Смешивать их нельзя:
иначе автор файла, который писал по схеме, получает отказ с доменным
текстом и не понимает, что не так.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from app.domain.composition import WorkoutIntent
from app.domain.entities import ActualSession, Request, Week, Workout
from app.domain.enums import ImportAction, WeekStatus
from app.domain.workout_import import WorkoutImportError
from app.domain.workout_import_batch import ImportedBatch, parse_import_batch
from app.ports.storage import FormatContract
from app.services.import_replace import week_without_replaced
from app.services.week_lifecycle import TransitionError, recompute_load_target


def import_allowed(week: Week | None) -> bool:
    """Можно ли импортировать тренировки в эту неделю.

    Недели ещё нет — можно: пользователь описал тренировки для ещё не
    спланированной недели, и она появится с ними.

    `proposed` — можно: план ещё можно переделать.

    `active` и `closed` — нельзя. Активная неделя исполняется: её
    тренировки привязаны к факту. Закрытая неделя не меняется вообще
    (I23).
    """
    if week is None:
        return True
    return week.status is WeekStatus.PROPOSED


class FormatError(WorkoutImportError):
    """Файл не соответствует схеме формата.

    Отдельный класс — чтобы отличить «файл не той формы» от «в файле
    непонятное содержание»: автору файла это разные вещи.
    """


def check_format(contract: FormatContract, payload: Any) -> None:
    """Проверить формат файла по схеме — до разбора.

    Схема — контракт для автора файла. Нарушения перечисляются все сразу,
    а не по одному: править файл по одному нарушению за заходом — долго.

    Схемы нет (нет файла, он нечитаем) — проверки нет: импорт работает,
    формат проверяет домен. Это деградация, а не отказ.
    """
    errors = contract.errors(payload)
    if not errors:
        return
    listed = "; ".join(errors[:10])
    if len(errors) > 10:
        listed += f"; и ещё {len(errors) - 10}"
    raise FormatError(f"файл не проходит контракт формата: {listed}")


def parse_import_checked(
    contract: FormatContract,
    payload: Any,
) -> ImportedBatch:
    """Формат → проверка по схеме → разбор доменом.

    Два шага, и они не меняются местами: сначала форма, потом смысл.

    Возвращается разобранный импорт целиком: режим и тренировки.
    """
    check_format(contract, payload)
    return parse_import_batch(payload)


def check_import_allowed(week: Week | None) -> None:
    """Отказать, если импорт в эту неделю запрещён."""
    if import_allowed(week):
        return
    if week is None:
        return
    if week.status is WeekStatus.ACTIVE:
        raise TransitionError(
            "в активной неделе импорт недоступен: план уже исполняется"
        )
    raise TransitionError(
        "в закрытой неделе импорт недоступен: закрытая неделя не меняется"
    )


def workouts_from_intents(
    name: str,
    sport: Any,
    intents: list[WorkoutIntent],
    composition_steps: list[Any],
    duration_min: float,
    distance_m: float,
    assumptions: list[str],
    source_text: str,
    workout_id: str,
    request_id: str,
    workout_date: date | None = None,
) -> tuple[Request, Workout]:
    """Собрать запрос и тренировку из разобранного импорта.

    Запрос и тренировка — как у тренировки из разбора текста: `kind` =
    `composed`, имя — название тренировки, а объём и шаги приходят уже
    посчитанные доменом.

    Идентификаторы задаёт вызывающий: команда может прийти повторно, и
    тренировка должна быть одна, а не две одинаковые.
    """
    objective: dict[str, Any] = {"name": name}
    if assumptions:
        objective["assumptions"] = list(assumptions)
    if source_text:
        objective["source_text"] = source_text
    if workout_date is not None:
        # Дата из файла — это «на какой день тренировка». День недели
        # считаем в той же нумерации, что и окна: 0 — воскресенье.
        objective["day"] = (workout_date.weekday() + 1) % 7
        objective["date"] = workout_date.isoformat()

    request = Request(
        id=request_id,
        sport=sport,
        kind="composed",
        focus=name,
        duration_min=int(round(duration_min)),
    )
    workout = Workout(
        id=workout_id,
        request_id=request_id,
        sport=sport,
        kind="composed",
        focus=name,
        objective=objective,
        steps=list(composition_steps),
        duration_min=duration_min,
        # «Зачем» — то, что человек написал про тренировку. Если в
        # файле этого нет, остаётся прежняя заглушка: пустой блок «Зачем»
        # на экране пугает («почему это пусто?»).
        rationale=source_text or "Тренировка из импорта.",
    )
    return request, workout


def week_with_imported(
    week: Week | None,
    pairs: list[tuple[Request, Workout]],
) -> Week:
    """Неделя с импортированными тренировками — все они висяки.

    Недели ещё нет — создаётся пустая `proposed`-неделя с этими
    тренировками. Не по макро-плану: пользователь описал конкретные
    тренировки, а не всю неделю. Остальное он планирует сам.

    Тренировки добавляются в `requests` и `unplaced` — **без размещения**:
    время и окно выбирает пользователь.
    """
    requests = list(week.requests) if week is not None else []
    unplaced = list(week.unplaced) if week is not None else []
    workouts = list(week.workouts) if week is not None else []

    # Идентификаторы — разные. Задвоенный id ломает неделю: по нему
    # не найти ни тренировку, ни запрос, и удаление одной сносит обе
    # (было в боевой неделе 7: две записи `w-ofp-1`).
    known = {w.id for w in workouts} | {r.id for r in requests}
    for request, workout in pairs:
        if workout.id in known or request.id in known:
            raise TransitionError(
                f"тренировка {workout.id} уже есть в неделе"
            )
        known.add(workout.id)
        known.add(request.id)
        requests.append(request)
        unplaced.append(request)
        workouts.append(workout)

    if week is None:
        raise ValueError(
            "неделя должна быть создана до добавления импортированных тренировок"
        )

    updated = week.copy_with(
        requests=requests,
        unplaced=unplaced,
        workouts=workouts,
    )
    updated.validate()
    # Цель недели пересчитывается: импортированные тренировки стали
    # частью плана, и счётчики «N из M» должны их учитывать.
    return recompute_load_target(updated)


def apply_import(
    week: Week,
    pairs: list[tuple[Request, Workout]],
    action: ImportAction,
    actuals: list[ActualSession] | None = None,
) -> Week:
    """Импорт в неделю целиком: сначала замена, потом добавление.

    **Порядок — правило, а не деталь.** Если сначала добавить, а потом
    заменить, замена снесёт и только что добавленные тренировки: они
    тоже беговые и тоже невыполненные.

    `action` — режим импорта: `add` ничего не убирает, `replace_runs`
    убирает невыполненный бег, `replace_week` — все невыполненные
    тренировки. Выполненные не уходят никогда: к ним привязан факт.
    """
    cleaned = week_without_replaced(week, action, actuals)
    return week_with_imported(cleaned, pairs)
