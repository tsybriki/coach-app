"""Проверка формата импорта — отдельным шагом до разбора.

Контракт формата — отдельный артефакт (`specs/design/09-импорт-тренировок.schema.json`).
Файл сначала сверяется со схемой, и только потом разбирается доменом:
схема отвечает на вопрос «такой ли файл по форме», домен — «что в нём
написано».

Что проверяется:
  - файл, не проходящий схему, отвергается **до** разбора, и в отказе
    сказано, где именно нарушение («тренировка 2, шаг 1»);
  - нарушений перечисляются все сразу, а не по одному;
  - схемы нет — импорт работает: это деградация, а не отказ;
  - форма и домен не разошлись: то, что схема принимает, домен тоже
    принимает, и наоборот.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.adapters.contract import SchemaContractAdapter, schema_path
from app.domain.workout_import import WorkoutImportError
from app.domain.workout_import_batch import parse_import_batch
from app.services.workout_import_service import (
    FormatError,
    check_format,
    parse_import_checked,
)

ROOT = Path(__file__).resolve().parent.parent.parent

WORKOUT = {
    "name": "Порог 3×1600",
    "sport": "run",
    "steps": [
        {"role": "warmup", "sport": "run", "target_type": "distance",
         "target_value": 3000},
        {"role": "work", "sport": "run", "target_type": "distance",
         "target_value": 1600, "intent": "threshold", "reps": 3,
         "rest_type": "time", "rest_value": 60},
    ],
}


@pytest.fixture(scope="module")
def contract() -> SchemaContractAdapter:
    path = schema_path(ROOT)
    assert path is not None, "нет файла схемы формата импорта"
    return SchemaContractAdapter(path)


def test_schema_file_is_a_separate_artefact():
    """Схема формата — отдельный файл репозитория, а не часть кода."""
    path = schema_path(ROOT)
    assert path is not None, "схемы нет рядом с контрактом"
    assert path.name.endswith(".schema.json")
    schema = json.loads(path.read_text(encoding="utf-8"))
    assert schema["$schema"].startswith("https://json-schema.org/")
    assert "$defs" in schema, "в схеме нет описаний"


def test_i70_format_is_checked_before_parsing(contract):
    """I70: формат проверяется по схеме до разбора.

    Намеренное намерение не из списка — это ошибка формы, и говорить о
    ней должен шаг проверки формата, а не доменный разбор.
    """
    payload = {"workouts": [WORKOUT, {
        "name": "Сломанная", "sport": "run",
        "steps": [{"role": "work", "target_type": "distance",
                   "target_value": 1000, "intent": "супермарафон"}],
    }]}

    with pytest.raises(FormatError) as error:
        check_format(contract, payload)

    message = str(error.value)
    assert "не проходит контракт формата" in message
    assert "тренировка 2" in message, f"в отказе нет места: {message}"


def test_i70_violations_are_listed_at_once(contract):
    """I70: нарушений перечисляются все сразу — править по одному долго."""
    payload = {"workouts": [{
        "name": "Сломанная", "sport": "run",
        "steps": [
            {"role": "work", "target_type": "distance", "target_value": 1000,
             "intent": "супермарафон"},
            {"role": "выдумка", "target_type": "distance",
             "target_value": 500},
        ],
    }]}

    errors = contract.errors(payload)

    assert len(errors) >= 2, f"нарушений {len(errors)}, а надо все: {errors}"
    assert any("шаг 2" in message for message in errors), errors
    assert any("шаг 1" in message for message in errors), errors


def test_i70_valid_file_passes_the_contract(contract):
    """I70: годный файл проходит проверку формата."""
    assert contract.errors({"workouts": [WORKOUT]}) == []
    assert contract.errors(WORKOUT) == []
    assert contract.errors([WORKOUT]) == []


def test_i70_missing_schema_does_not_break_import():
    """I70: схемы нет — импорт работает.

    Схема — контракт для автора файла, а не условие работы приложения:
    разбор в домене остаётся последней линией.
    """
    without_schema = SchemaContractAdapter(None)

    assert without_schema.errors({"workouts": [WORKOUT]}) == []
    parsed = parse_import_checked(without_schema, {"workouts": [WORKOUT]}).workouts
    assert len(parsed) == 1


def test_i70_format_and_domain_agree(contract):
    """I70: форма и домен не разошлись.

    То, что схема принимает, домен принимает; то, что схема отвергает, —
    домен тоже.
    """
    cases = [
        ({"workouts": [WORKOUT]}, True),
        (WORKOUT, True),
        ([WORKOUT], True),
        # нет вида спорта у тренировки — по контракту он обязателен
        ({"name": "Лёгкий", "steps": [
            {"role": "work", "target_type": "distance",
             "target_value": 5000}]}, False),
        # имя из одних пробелов
        ({"name": "  ", "sport": "run", "steps": [
            {"role": "work", "target_type": "distance",
             "target_value": 5000}]}, False),
        # неизвестное поле
        ({"name": "Лёгкий", "sport": "run", "colour": "red", "steps": [
            {"role": "work", "target_type": "distance",
             "target_value": 5000}]}, False),
        # объём не число
        ({"name": "Лёгкий", "sport": "run", "steps": [
            {"role": "work", "target_type": "distance",
             "target_value": "5 км"}]}, False),
    ]
    for payload, should_pass in cases:
        by_schema = not contract.errors(payload)
        try:
            _ = parse_import_batch(payload).workouts
            by_domain = True
        except WorkoutImportError:
            by_domain = False
        assert by_schema == by_domain == should_pass, (
            f"файл {payload}: схема={by_schema} домен={by_domain} "
            f"ожидалось={should_pass}"
        )
