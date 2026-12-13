"""Импорт нескольких тренировок: доменный батч.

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
импорта (`schema_version`), не задев формат самой тренировки.

**Ошибка в одной тренировке — отказ всего импорта.** Импорт читают
за один раз и целиком: наполовину применённый импорт означал бы
неделю, в которой половина тренировок есть, а половина потерялась.
"""
from __future__ import annotations

from typing import Any

from app.domain.composition import WorkoutIntent
from app.domain.enums import Sport
from app.domain.workout_import import (
    KNOWN_BATCH_FIELDS,
    WorkoutImportError,
    check_version,
    parse_import,
)

__all__ = ["MAX_BATCH_SIZE", "parse_import_batch"]

# Сколько тренировок можно импортировать за раз.
#
# Ограничение не на «красиво», а на смысл: импорт — это план недели.
# Неделя Дэниэлса — 6–9 тренировок, и неделя спортивного плана — того
# же порядка. Больше — это уже не неделя, а опечатка: такого импорта
# не должно быть в приложении, и его незачем поддерживать.
MAX_BATCH_SIZE = 50


def parse_import_batch(
    payload: Any,
) -> list[tuple[str, Sport, list[WorkoutIntent], list[str], str]]:
    """Разметка импорта → список разобранных тренировок.

    Возвращает для каждой тренировки то же, что `parse_import`:
    `(name, sport, intents, assumptions, source_text)`.

    Пустой импорт — ошибка: импортировать нечего.
    """
    items = _extract_items(payload)

    if not items:
        raise WorkoutImportError("в импорте нет ни одной тренировки")
    if len(items) > MAX_BATCH_SIZE:
        raise WorkoutImportError(
            f"в импорте {len(items)} тренировок, а можно не больше "
            f"{MAX_BATCH_SIZE}"
        )

    parsed: list[tuple[str, Sport, list[WorkoutIntent], list[str], str]] = []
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
    return parsed


def _extract_items(payload: Any) -> list[Any]:
    """Из трёх форм входа — список тренировок."""
    if isinstance(payload, list):
        return payload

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
        return inner

    return [payload]
