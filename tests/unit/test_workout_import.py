"""Импорт тренировки из JSON: доменный разбор.

ТЗ (26.11.2026): формат импорта должен поддерживать всё, что умеет
фича составной тренировки, и быть легко генерируемым.

Ключевое решение: импорт даёт **те же `WorkoutIntent[]`**, что и разбор
текста. Значит, зоны, темпы, повторы, отдых и автоназвание работают в
импорте без единой отдельной реализации.

Что проверяется:
  - разбор хорошего JSON даёт намерения, годные для сборки тренировки;
  - намерение определяет зону: «threshold» → порог, «easy» → лёгкая;
  - неизвестное поле, неизвестное намерение, отрицательный объём —
    отказ с понятным текстом, а не молчаливая починка;
  - объём в метрах, а не в километрах;
  - отдых — часть своего круга.
"""
from __future__ import annotations

import pytest

from app.domain.composition import CompositionError
from app.domain.entities import Athlete
from app.domain.enums import Sport, StepRole, TargetType
from app.domain.workout_import import (
    IMPORT_FORMAT_VERSION,
    VALID_INTENTS,
    WorkoutImportError,
    parse_import,
)

# Зона **пульса атлета**, в которую попадает зона правила. В шаге лежит
# она, а зона правила — в `intent`.
ZONE_ATHLETE_EASY = "Z2"
ZONE_ATHLETE_THRESHOLD = "Z5"



def _athlete() -> Athlete:
    return Athlete(
        vdot=49.0,
        hr_max=182,
        rhr=48,
        lth=164,
        hr_zones={"Z1": (100, 118), "Z2": (118, 135), "Z5": (160, 168)},
        ftp_w=411.0,
    )


# Темпы по зонам **правила** (E, T, I, R) — так их отдаёт домен.
PACE = {"E": 335.0, "M": 300.0, "T": 260.0, "I": 240.0, "R": 230.0}


def _payload(**overrides):
    data = {
        "name": "Интервальная тренировка",
        "sport": "run",
        "schema_version": IMPORT_FORMAT_VERSION,
        "steps": [
            {"role": "warmup", "target_type": "distance", "target_value": 3000,
             "intent": "easy", "label": "Разминка"},
            {"role": "work", "target_type": "distance", "target_value": 400,
             "intent": "interval", "label": "Отрезки", "reps": 8,
             "rest_type": "distance", "rest_value": 200},
            {"role": "cooldown", "target_type": "distance", "target_value": 1000,
             "intent": "easy", "label": "Заминка"},
        ],
    }
    data.update(overrides)
    return data


# ------------------------------------------------------------------ разбор


def test_parse_returns_name_sport_intents():
    parsed = parse_import(_payload())

    assert parsed.name == "Интервальная тренировка"
    assert parsed.sport is Sport.RUN
    assert len(parsed.intents) == 3
    assert parsed.assumptions == []
    assert parsed.source_text == ""


def test_parse_reads_step_fields():
    intents = parse_import(_payload()).intents

    warmup = intents[0]
    assert warmup.role is StepRole.WARMUP
    assert warmup.target_type is TargetType.DISTANCE
    assert warmup.target_value == 3000.0
    assert warmup.intent == "easy"
    assert warmup.label == "Разминка"


def test_parse_reads_reps_and_rest():
    """«8×400 через 200» — повторы и отдых."""
    intents = parse_import(_payload()).intents

    work = intents[1]
    assert work.reps == 8
    assert work.rest_type is TargetType.DISTANCE
    assert work.rest_value == 200.0


def test_parse_reads_assumptions_and_source_text():
    parsed = parse_import(_payload(
        assumptions=["объём разминки — 3 км: в тексте не указан"],
        source_text="8 по 400 через 200",
    ))

    assert parsed.assumptions == ["объём разминки — 3 км: в тексте не указан"]
    assert parsed.source_text == "8 по 400 через 200"


def test_step_sport_defaults_to_workout_sport():
    """Шаг без своего вида спорта наследует вид тренировки."""
    intents = parse_import(_payload()).intents

    assert all(intent.sport is Sport.RUN for intent in intents)


def test_step_sport_can_differ():
    """Шаг может быть другим видом спорта: «бег, потом 15 мин в зале»."""
    payload = _payload(steps=[
        {"role": "work", "target_type": "distance", "target_value": 8000,
         "intent": "easy", "sport": "run"},
        {"role": "work", "target_type": "time", "target_value": 15,
         "intent": "easy", "sport": "strength"},
    ])
    intents = parse_import(payload).intents

    assert intents[0].sport is Sport.RUN
    assert intents[1].sport is Sport.STRENGTH


# ------------------------------------------------------------------ отказы


def test_unknown_top_field_is_refused():
    """Неизвестное поле — отказ.

    Молча выбросить его — значит потерять то, ради чего импортировали.
    """
    with pytest.raises(WorkoutImportError) as error:
        parse_import(_payload(power=310))

    assert "power" in str(error.value)


def test_unknown_step_field_is_refused():
    with pytest.raises(WorkoutImportError) as error:
        parse_import(_payload(steps=[
            {"role": "work", "target_type": "distance", "target_value": 1000,
             "intent": "easy", "hr_target": 160},
        ]))

    assert "hr_target" in str(error.value)


def test_unknown_intent_is_refused():
    """Неизвестное намерение — отказ, а не «easy».

    Молчаливая замена на «easy» превратила бы интервалы в лёгкий бег.
    """
    with pytest.raises(WorkoutImportError) as error:
        parse_import(_payload(steps=[
            {"role": "work", "target_type": "distance", "target_value": 1000,
             "intent": "супермарафон"},
        ]))

    assert "супермарафон" in str(error.value)


def test_unknown_role_is_refused():
    with pytest.raises(WorkoutImportError):
        parse_import(_payload(steps=[
            {"role": "заминка", "target_type": "distance",
             "target_value": 1000, "intent": "easy"},
        ]))


def test_unknown_target_type_is_refused():
    with pytest.raises(WorkoutImportError):
        parse_import(_payload(steps=[
            {"role": "work", "target_type": "kilometers",
             "target_value": 1000, "intent": "easy"},
        ]))


def test_negative_volume_is_refused():
    with pytest.raises(WorkoutImportError):
        parse_import(_payload(steps=[
            {"role": "work", "target_type": "distance", "target_value": -100,
             "intent": "easy"},
        ]))


def test_zero_volume_is_refused():
    """Нулевой объём — отказ: шага без объёма не существует."""
    with pytest.raises(WorkoutImportError):
        parse_import(_payload(steps=[
            {"role": "work", "target_type": "distance", "target_value": 0,
             "intent": "easy"},
        ]))


def test_missing_name_is_refused():
    with pytest.raises(WorkoutImportError):
        parse_import(_payload(name=""))


def test_missing_steps_is_refused():
    with pytest.raises(WorkoutImportError):
        parse_import(_payload(steps=[]))


def test_missing_intent_defaults_to_easy():
    """Намерение необязательно: без него — лёгкая работа."""
    intents = parse_import(_payload(steps=[
        {"role": "work", "target_type": "distance", "target_value": 5000},
    ])).intents

    assert intents[0].intent == "easy"


def test_unsupported_schema_version_is_refused():
    """Формат будет расширяться: старый импорт должен отличаться."""
    with pytest.raises(WorkoutImportError) as error:
        parse_import(_payload(schema_version="99"))

    assert "версия" in str(error.value)


def test_first_format_version_is_still_accepted():
    """Файлы первого формата разбираются как раньше.

    Второй формат — расширение первого: старый файл не должен вдруг
    перестать импортироваться.
    """
    parsed = parse_import(_payload(schema_version="1"))

    assert parsed.name == "Интервальная тренировка"
    assert len(parsed.intents) == 3


def test_missing_schema_version_is_allowed():
    """Версия необязательна: формат без неё — версия 1."""
    payload = _payload()
    payload.pop("schema_version")

    parsed = parse_import(payload)
    assert parsed.name == "Интервальная тренировка"


def test_import_error_is_composition_error():
    """Разбор текста и импорт JSON — одна ошибка для вызывающего."""
    with pytest.raises(CompositionError):
        parse_import(_payload(name=""))


def test_not_an_object_is_refused():
    with pytest.raises(WorkoutImportError):
        parse_import([1, 2, 3])


# ------------------------------------------------------------------ совместимость


def test_imported_intents_build_the_same_workout_as_text():
    """Главное свойство импорта: он даёт ту же тренировку, что и текст.

    Импорт не «похож» на разбор текста — он даёт **те же намерения**,
    из которых домен собирает шаги. Значит, зоны, темпы, повторы и
    отдых работают в импорте без отдельной реализации.
    """
    from app.domain.composition import build_steps

    parsed = parse_import(_payload())

    composition = build_steps(parsed.intents, _athlete(), PACE,
                              assumptions=parsed.assumptions)

    # Разминка и заминка — лёгкая зона пульса атлета.
    assert composition.steps[0].step.focus_value["zone"] == ZONE_ATHLETE_EASY
    # Работа — интервальная: намерение определило зону. В шаге лежит
    # зона **пульса атлета**, а зона правила — в `intent`.
    work_steps = [s for s in composition.steps
                  if s.step.role is StepRole.WORK]
    assert work_steps
    assert work_steps[0].step.focus_value["intent"] == "interval"
    # У интервальной зоны пульсового соответствия нет (она быстрее
    # максимума пульса) — шаг задаётся темпом, без зоны пульса.
    assert work_steps[0].step.focus_value["pace_min_per_km"]
    assert "zone" not in work_steps[0].step.focus_value
    # Повторы развернулись: 8 работ и 8 отдыхов.
    rests = [s for s in composition.steps if s.step.role is StepRole.REST]
    assert len(rests) == 8
    # Темп посчитан доменом, а не пришёл из JSON.
    assert work_steps[0].step.focus_value["pace_min_per_km"]


def test_intent_threshold_gives_threshold_zone():
    """Намерение «threshold» → пороговая зона."""
    from app.domain.composition import build_steps

    intents = parse_import(_payload(steps=[
        {"role": "work", "target_type": "distance", "target_value": 5000,
         "intent": "threshold"},
    ])).intents
    composition = build_steps(intents, _athlete(), PACE)

    assert composition.steps[0].step.focus_value["intent"] == "threshold"
    assert composition.steps[0].step.focus_value["zone"] == ZONE_ATHLETE_THRESHOLD


def test_valid_intents_match_the_parser():
    """Набор намерений в модуле — тот же, что принимает домен.

    Расхождение означало бы, что импорт принимает намерение, которое
    потом не понимает сборка шагов.
    """
    from app.domain.composition import INTENT_ZONES

    assert set(VALID_INTENTS) <= set(INTENT_ZONES)
