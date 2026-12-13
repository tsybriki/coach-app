"""Адаптер контракта формата: JSON Schema импорта тренировок.

Схема — **отдельный артефакт** репозитория
(`specs/design/09-импорт-тренировок.schema.json`): по ней пишет JSON
другая модель, а приложение проверяет файл **до** разбора.
Знание о том, где файл схемы лежит и в каком формате он записан, —
здесь; домен и сервисы знают только список нарушений.

**Схемы нет — проверки нет.** Это не ошибка и не отказ: разбор в домене
остаётся последней линией, и импорт работает. Схема — контракт для
автора файла, а не условие работы приложения.

**Сообщения — по-русски.** Нарушение из `jsonschema` приходит по-английски
и обрезанным («is not valid under any of the given schemas» — что именно
не так, не сказано). Здесь нарушение раскрывается: путь до места
(«тренировка 2, шаг 1») и короткая фраза по-русски.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

__all__ = ["SchemaContractAdapter", "schema_path"]

# Имя файла схемы — рядом с контрактом, в папке спецификаций.
SCHEMA_FILE = "09-импорт-тренировок.schema.json"

# Как называется нарушение по-русски.
PHRASES = {
    "enum": "значение не из списка",
    "required": "нет обязательного поля",
    "type": "не тот тип",
    "additionalProperties": "лишнее поле",
    "minItems": "слишком мало элементов",
    "maxItems": "слишком много элементов",
    "minLength": "слишком коротко",
    "maxLength": "слишком длинно",
    "minimum": "меньше минимума",
    "exclusiveMinimum": "меньше минимума",
    "pattern": "не подходит по образцу",
}

# Как называется место в файле по-русски: индекс в «workouts» — это
# тренировка, индекс в «steps» — шаг. Нумерация — с единицы, как у
# человека: «тренировка 2», «шаг 1».
PLACE_NAMES = {"workouts": "тренировка", "steps": "шаг"}


def schema_path(repo_root: Path | None = None) -> Path | None:
    """Путь к файлу схемы формата импорта.

    Схема — версионируемое правило, как и таблицы Дэниэлса: она лежит в
    репозитории рядом с контрактом, а не в хранилище.
    """
    if repo_root is None:
        repo_root = Path(__file__).resolve().parent.parent.parent
    candidate = repo_root / "specs" / "design" / SCHEMA_FILE
    return candidate if candidate.is_file() else None


def _where(path: list[Any]) -> str:
    """Путь до места нарушения по-русски: «тренировка 2, шаг 1, поле intent».

    Имена полей — как в формате (их ищут в файле), а места — по-русски и
    с единицы: так автор файла понимает, что именно чинить.
    """
    parts: list[str] = []
    index = 0
    while index < len(path):
        part = path[index]
        if isinstance(part, int):
            name = PLACE_NAMES.get(str(path[index - 1]), "элемент")
            parts.append(f"{name} {part + 1}")
        elif index + 1 < len(path) and isinstance(path[index + 1], int):
            # Имя контейнера («workouts», «steps») — рядом с номером
            # не нужно: номер и так называет место по-русски.
            index += 1
            continue
        else:
            parts.append(f"поле {part}")
        index += 1
    return ", ".join(parts)


def _phrase(error: Any) -> str:
    """Короткая фраза о нарушении — по-русски."""
    phrase = PHRASES.get(str(error.validator), "не соответствует формату")
    if str(error.validator) == "enum":
        allowed = error.validator_value
        if isinstance(allowed, list) and allowed:
            phrase = f"{phrase}: {', '.join(str(item) for item in allowed)}"
    if str(error.validator) == "required":
        # «'sport' is a required property» → «sport»
        text = error.message
        marker = "' is a required property"
        if text.startswith("'") and marker in text:
            phrase = f"{phrase}: {text[1:text.index(marker)]}"
    if str(error.validator) == "type":
        expected = error.validator_value
        if isinstance(expected, list):
            expected = ", ".join(str(item) for item in expected)
        phrase = f"{phrase} (ожидается {expected})"
    return phrase


class SchemaContractAdapter:
    """Порт `FormatContract`: проверка файла по JSON Schema."""

    def __init__(self, path: Path | None) -> None:
        self._path = path
        self._forms: dict[str, Any] = {}
        if path is not None and path.is_file():
            try:
                from jsonschema import Draft202012Validator

                schema = json.loads(path.read_text(encoding="utf-8"))
                defs = schema.get("$defs", {})
                # Проверка идёт по той форме, к которой файл относится:
                # с «workouts» — обёртка, список — список, иначе — одна
                # тренировка. Общий oneOf схемы для этого не годится: он
                # сообщает по каждой форме сразу («это не обёртка», «это не
                # массив», «это не тренировка»), и настоящая причина в
                # сообщении теряется.
                self._forms = {
                    name: Draft202012Validator({**defs[name], "$defs": defs})
                    for name in ("batch", "workoutList", "workout")
                    if name in defs
                }
            except (OSError, ValueError, ImportError, KeyError):
                # Схема нечитаема или не разобралась: контракт не работает,
                # импорт — работает (домен проверяет сам).
                self._forms = {}

    def _form(self, payload: Any) -> str | None:
        """Форма файла: обёртка, список или одна тренировка."""
        if isinstance(payload, list):
            return "workoutList"
        if isinstance(payload, dict) and "workouts" in payload:
            return "batch"
        if isinstance(payload, dict):
            return "workout"
        return None

    def errors(self, payload: Any) -> list[str]:
        """Нарушения формата — по одному на каждое, понятным текстом."""
        form = self._form(payload)
        if form is None or form not in self._forms:
            # Не объект и не массив — это разберёт домен, и его сообщение
            # («импорт должен быть объектом JSON») яснее любого.
            return []
        messages: list[str] = []
        for error in self._forms[form].iter_errors(payload):
            where = _where(list(error.path))
            phrase = _phrase(error)
            messages.append(f"{where}: {phrase}" if where else phrase)
        return messages
