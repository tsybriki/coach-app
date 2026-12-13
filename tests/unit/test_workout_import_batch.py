"""Импорт нескольких тренировок: доменный батч.

ТЗ (29.11.2026): вставлять несколько тренировок за раз. Формат батча
зафиксирован в домене, а не в маршруте: формат — это контракт между
человеком и приложением, и он живёт в одном месте.
"""
from __future__ import annotations

import pytest

from app.domain.composition import CompositionError
from app.domain.enums import Sport
from app.domain.workout_import import WorkoutImportError
from app.domain.workout_import_batch import (
    MAX_BATCH_SIZE,
    parse_import_batch,
)


def _workout(name: str = "Лёгкий бег", target: int = 8000) -> dict:
    return {
        "name": name,
        "sport": "run",
        "steps": [
            {"role": "work", "target_type": "distance",
             "target_value": target, "intent": "easy"},
        ],
    }


# ------------------------------------------------------------------ три формы


def test_batch_accepts_wrapper():
    """Обёртка `{workouts: [...]}` — рекомендуемая форма."""
    parsed = parse_import_batch({"workouts": [_workout()]}).workouts

    assert len(parsed) == 1
    item = parsed[0]
    assert item.name == "Лёгкий бег"
    assert item.sport is Sport.RUN
    assert len(item.intents) == 1


def test_batch_accepts_plain_array():
    """Массив тренировок — тоже форма."""
    parsed = parse_import_batch([_workout("Первая"), _workout("Вторая")]).workouts

    assert [item.name for item in parsed] == ["Первая", "Вторая"]


def test_batch_accepts_single_workout():
    """Одна тренировка — тоже форма: батч из одного."""
    parsed = parse_import_batch(_workout()).workouts

    assert len(parsed) == 1
    assert parsed[0].name == "Лёгкий бег"


def test_all_three_forms_give_the_same_result():
    """Три формы входа — один результат.

    Иначе формат зависел бы от того, как автор обернул данные.
    """
    one = parse_import_batch(_workout()).workouts
    wrapped = parse_import_batch({"workouts": [_workout()]}).workouts
    listed = parse_import_batch([_workout()]).workouts

    assert one == wrapped == listed


# ------------------------------------------------------------------ несколько


def test_batch_parses_several_workouts():
    """Несколько тренировок разбираются все."""
    parsed = parse_import_batch({"workouts": [
        _workout("Лёгкий бег"),
        _workout("Интервалы", 4800),
        _workout("Длинный бег", 14000),
    ]}).workouts

    assert [item.name for item in parsed] == [
        "Лёгкий бег", "Интервалы", "Длинный бег",
    ]


def test_batch_keeps_assumptions_per_workout():
    """«Что додумал» — у каждой тренировки своё."""
    first = _workout("Первая")
    first["assumptions"] = ["разминка не указана"]
    second = _workout("Вторая")
    second["assumptions"] = ["объём заминки придуман"]

    parsed = parse_import_batch({"workouts": [first, second]}).workouts

    assert parsed[0].assumptions == ["разминка не указана"]
    assert parsed[1].assumptions == ["объём заминки придуман"]


def test_batch_keeps_steps_per_workout():
    """Шаги не смешиваются между тренировками."""
    first = _workout("Первая")
    first["steps"] = [
        {"role": "warmup", "target_type": "distance", "target_value": 2000},
        {"role": "work", "target_type": "distance", "target_value": 8000,
         "intent": "easy"},
    ]
    second = _workout("Вторая")

    parsed = parse_import_batch({"workouts": [first, second]}).workouts

    assert len(parsed[0].intents) == 2
    assert len(parsed[1].intents) == 1


# ------------------------------------------------------------------ отказы


def test_empty_batch_is_refused():
    """Пустой импорт — ошибка: импортировать нечего."""
    with pytest.raises(WorkoutImportError):
        parse_import_batch({"workouts": []})


def test_empty_array_is_refused():
    with pytest.raises(WorkoutImportError):
        parse_import_batch([])


def test_workouts_field_must_be_a_list():
    """«workouts» — список, а не что-то другое."""
    with pytest.raises(WorkoutImportError) as error:
        parse_import_batch({"workouts": {"name": "Одна"}})
    assert "не список" in str(error.value)


def test_unknown_field_in_wrapper_is_refused():
    """Неизвестное поле обёртки — отказ, а не молчаливое выбрасывание."""
    with pytest.raises(WorkoutImportError) as error:
        parse_import_batch({"workouts": [_workout()], "week": 7})
    assert "неизвестные поля" in str(error.value)


def test_error_in_one_workout_names_its_number():
    """Ошибка в одной тренировке говорит, в какой.

    В батче из двадцати тренировок «не понятно намерение» без номера
    бесполезно.
    """
    bad = _workout("Сломанная")
    bad["steps"] = [
        {"role": "work", "target_type": "distance", "target_value": 1000,
         "intent": "супермарафон"},
    ]

    with pytest.raises(WorkoutImportError) as error:
        parse_import_batch({"workouts": [_workout(), bad]})

    assert "тренировка 2" in str(error.value)


def test_one_broken_workout_refuses_whole_batch():
    """Ошибка в одной тренировке отказывает всему импорту.

    Наполовину применённый импорт означал бы неделю, в которой
    половина тренировок есть, а половина потерялась.
    """
    bad = _workout("Сломанная")
    bad["steps"] = []

    with pytest.raises(WorkoutImportError):
        parse_import_batch({"workouts": [_workout(), bad]})


def test_too_many_workouts_is_refused():
    """Больше, чем в неделе, — это опечатка, а не импорт."""
    payload = {"workouts": [
        _workout(f"Тренировка {i}")
        for i in range(MAX_BATCH_SIZE + 1)
    ]}

    with pytest.raises(WorkoutImportError) as error:
        parse_import_batch(payload)

    assert "можно не больше" in str(error.value)


def test_batch_error_is_composition_error():
    """Разбор текста и импорт JSON — одна ошибка для вызывающего."""
    with pytest.raises(CompositionError):
        parse_import_batch({"workouts": [_workout(name="")]})


def test_batch_rejects_garbage():
    """Мусор — отказ, а не пустой импорт."""
    with pytest.raises(WorkoutImportError):
        parse_import_batch([1, 2, 3])


def test_unsupported_version_in_wrapper_is_refused():
    """Версия формата в обёртке — то же поле, что и у одной тренировки.

    Раньше версия проверялась только у одной тренировки, а в обёртке
    молча игнорировалась: файл нового формата в обёртке проходил как
    старый.
    """
    payload = {"workouts": [_workout()], "schema_version": "99"}

    with pytest.raises(WorkoutImportError) as error:
        parse_import_batch(payload)

    assert "версия формата" in str(error.value)


def test_supported_version_in_wrapper_is_allowed():
    """Версия «1» в обёртке — обычный импорт."""
    payload = {"workouts": [_workout()], "schema_version": "1"}

    parsed = parse_import_batch(payload).workouts

    assert len(parsed) == 1


def test_second_version_in_wrapper_is_allowed():
    """Версия «2» — нынешний формат: дата, группы, трусца."""
    payload = {"workouts": [_workout()], "schema_version": "2"}

    parsed = parse_import_batch(payload).workouts

    assert len(parsed) == 1


def test_dates_survive_the_batch():
    """Дата каждой тренировки — своя."""
    first = _workout("Первая")
    first["date"] = "2026-12-14"
    second = _workout("Вторая")
    second["date"] = "2026-12-15"

    parsed = parse_import_batch({"workouts": [first, second]}).workouts

    assert parsed[0].date.isoformat() == "2026-12-14"
    assert parsed[1].date.isoformat() == "2026-12-15"
