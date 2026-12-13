"""
Импорт нескольких тренировок: доменный батч.

ТЗ (29.11.2026): вставлять несколько тренировок за раз. Формат батча
должен быть зафиксирован в том же месте, где зафиксирован формат одной
тренировки — иначе «формат импорта» и «то, что приложение на самом
деле понимает» разъедутся.

**Почему батч в домене, а не в маршруте.** Формат — это контракт между
человеком (или моделью) и приложением. Он живёт в домене: `parse_import`
разбирает одну тренировку, `parse_import_batch` — несколько. Маршрут
только переводит.

**Три формы на вход** — все дают один и тот же результат:

1. одна тренировка: `{name, sport, steps[]}`;
2. обёртка: `{workouts: [{...}, {...}]}`;
3. массив: `[{...}, {...}]`.

Обёртка — рекомендуемая форма: в ней можно добавить поля уровня
импорта (`schema_version`, `action`), не задев формат самой тренировки.

**Режим импорта (`action`) — на уровне обёртки.** Он говорит, что
импорт делает с открытой неделей: `add` — только добавить (по умолчанию),
`replace_runs` — заменить невыполненный бег, `replace_week` — заменить все
невыполненные тренировки. Без режима импорт ничего не удаляет: сносить
собранное можно лишь по явному указанию.

**Ошибка в одной тренировке — отказ всего импорта.** Импорт читают
за один раз и целиком: наполовину применённый импорт означал бы
неделю, в которой половина тренировок есть, а половина потерялась.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.domain.enums import ImportAction
from app.domain.workout_import import (
    KNOWN_BATCH_FIELDS,
    ImportedWorkout,
    WorkoutImportError,
    check_version,
    parse_import,
)

__all__ = ["MAX_BATCH_SIZE", "ImportedBatch", "parse_import_batch"]

# Сколько тренировок можно импортировать за раз.
#
# Ограничение не на «красиво», а на смысл: импорт — это план недели.
# Неделя Дэниэлса — 6–9 тренировок, и неделя спортивного плана — того
# же порядка. Больше — это уже не неделя, а опечатка: такого импорта
# не должно быть в приложении, и его незачем поддерживать.
MAX_BATCH_SIZE = 50

# Режимы импорта, которые понимает домен.
#
# Тот же набор, что в схеме формата: схема отвечает «такой ли файл по
# форме», домен — «что в нём написано».
VALID_IMPORT_ACTIONS = ("add", "replace_runs", "replace_week")


@dataclass(frozen=True)
class ImportedBatch:
    """Разобранный импорт: режим и тренировки.

    Режим — что импорт делает с открытой неделей. Тренировки — то же,
    что даёт `parse_import`: название, вид спорта, шаги, допущения,
    текст и дата.

    Режим и тренировки — в одном объекте, потому что они из одного
    разбора: разбирать файл дважды, чтобы взять режим из одного места
    и тренировки из другого, — значит получить разные файлы.
    """

    action: ImportAction
    workouts: list[ImportedWorkout]


def parse_import_batch(
    payload: Any,
) -> ImportedBatch:
    """Разметка импорта → режим и список разобранных тренировок.

    Для каждой тренировки — то же, что `parse_import`: название, вид
    спорта, шаги, допущения, текст и дата.

    Пустой импорт — ошибка: импортировать нечего.
    """
    items, action = _extract_items(payload)

    if not items:
        raise WorkoutImportError("в импорте нет ни одной тренировки")
    if len(items) > MAX_BATCH_SIZE:
        raise WorkoutImportError(
            f"в импорте {len(items)} тренировок, а можно не больше "
            f"{MAX_BATCH_SIZE}"
        )

    parsed: list[ImportedWorkout] = []
    for index, item in enumerate(items, start=1):
        try:
            parsed.append(parse_import(item))
        except WorkoutImportError as error:
            # Номер тренировки — чтобы ошибку можно было найти: в батче
            # из двадцати тренировок «шаг 2: не понятно намерение»
            # без номера бесполезно.
            raise WorkoutImportError(
                f"тренировка {index}: {error}"
            ) from error
    return ImportedBatch(action=action, workouts=parsed)


def _extract_items(payload: Any) -> tuple[list[Any], ImportAction]:
    """Из трёх форм входа — список тренировок и режим импорта.

    Режим задаётся только в обёртке: одна тренировка и массив его не
    несут, и там он всегда `add`.
    """
    if isinstance(payload, list):
        return payload, ImportAction.ADD

    if isinstance(payload, dict) and "workouts" in payload:
        unknown = [
            key for key in payload if key not in KNOWN_BATCH_FIELDS
        ]
        if unknown:
            raise WorkoutImportError(
                f"неизвестные поля: {', '.join(sorted(unknown))}"
            )
        check_version(payload)
        inner = payload["workouts"]
        if not isinstance(inner, list):
            raise WorkoutImportError("поле «workouts» — не список")
        return inner, _action(payload.get("action"))

    return [payload], ImportAction.ADD


def _action(value: Any) -> ImportAction:
    """Режим импорта из обёртки.

    Не указан — `add`: импорт добавляет, и ничего не удаляет. Указан,
    но не понятен — отказ: молча заменить «заменить неделю» на «добавить»
    значит сделать не то, что написали, — и не то, что ожидали.
    """
    if value is None:
        return ImportAction.ADD
    text = str(value).strip().lower()
    if text not in VALID_IMPORT_ACTIONS:
        supported = ", ".join(f"«{item}»" for item in VALID_IMPORT_ACTIONS)
        raise WorkoutImportError(
            f"не понятен режим импорта «{value}» (поддерживаются: {supported})"
        )
    return ImportAction(text)
