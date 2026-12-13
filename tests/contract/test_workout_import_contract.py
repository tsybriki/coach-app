"""Контракт импорта тренировки: схема ↔ домен ↔ модель.

Контракт формата — это **одно** описание, а не три. Здесь проверяется,
что три его представления совпадают:

1. **JSON Schema** (`specs/design/09-импорт-тренировок.schema.json`) —
   машинное описание формата: его читает другая модель и по нему пишет
   JSON.
2. **Доменный разбор** (`app/domain/workout_import.py`) — что приложение
   понимает на самом деле.
3. **Разбор текста** (`app/adapters/composer.py`) — формат, который уже
   возвращает модель. Импорт обязан быть с ним совместим: иначе один
   и тот же формат значил бы разное в двух местах.

**Главное свойство:** схема и домен принимают **одно и то же**. Если
схема разрешает поле, которого домен не знает, — автор пишет по схеме и
получает отказ. Если домен принимает поле, которого нет в схеме, — формат
неполон, и другая модель о нём не узнает.

Что проверяется:
  - эталонный пример проходит схему и домен;
  - поля схемы совпадают с полями домена;
  - перечисления схемы совпадают с тем, что принимает домен;
  - формат, который возвращает разбор текста, проходит схему;
  - примеры с ошибками отвергаются и схемой, и доменом.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from app.adapters.composer import ModelPlan
from app.domain.composition import INTENT_ZONES
from app.domain.enums import Sport, StepRole, TargetType
from app.domain.workout_import import (
    IMPORT_FORMAT_VERSION,
    VALID_INTENTS,
    VALID_ROLES,
    VALID_SPORTS,
    VALID_TARGET_TYPES,
    WorkoutImportError,
    parse_import,
)

ROOT = Path(__file__).resolve().parent.parent.parent
SCHEMA_PATH = ROOT / "specs" / "design" / "09-импорт-тренировок.schema.json"

# Эталонный пример: он же в документации контракта.
EXAMPLE: dict[str, Any] = {
    "name": "Интервальная тренировка",
    "sport": "run",
    "schema_version": IMPORT_FORMAT_VERSION,
    "steps": [
        {
            "role": "warmup",
            "target_type": "distance",
            "target_value": 3000,
            "intent": "easy",
            "label": "Разминка",
        },
        {
            "role": "work",
            "target_type": "distance",
            "target_value": 400,
            "intent": "interval",
            "label": "Отрезки",
            "reps": 8,
            "rest_type": "distance",
            "rest_value": 200,
        },
        {
            "role": "cooldown",
            "target_type": "distance",
            "target_value": 1000,
            "intent": "easy",
            "label": "Заминка",
        },
    ],
    "assumptions": ["объём разминки — 3 км: в тексте не указан"],
    "source_text": "8 по 400 через 200",
}


def _multi_workout_blocks(blocks: list[str]) -> list[str]:
    """JSON-блоки из документации, где тренировок больше одной.

    Отдельный пример с одной тренировкой в обёртке тоже содержит
    «workouts» — но он не про несколько тренировок.
    """
    result = []
    for block in blocks:
        try:
            payload = json.loads(block)
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, dict):
            continue
        workouts = payload.get("workouts")
        if isinstance(workouts, list) and len(workouts) >= 2:
            result.append(block)
    return result


def _all_messages(errors: list[Any]) -> list[str]:
    """Все сообщения об ошибках — включая вложенные.

    `oneOf` на верхнем уровне даёт обёртку «не подошло ни одной форме»,
    а настоящая причина — внутри. Искать надо в глубину.
    """
    messages: list[str] = []
    for error in errors:
        messages.append(error.message)
        messages.extend(_all_messages(list(error.context)))
    return messages


@pytest.fixture(scope="module")
def schema() -> dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def validator(schema: dict[str, Any]) -> Draft202012Validator:
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


# ------------------------------------------------------------------ эталон


def test_example_passes_schema(validator: Draft202012Validator):
    """Эталонный пример проходит схему."""
    errors = sorted(validator.iter_errors(EXAMPLE), key=lambda e: e.path)
    assert not errors, "; ".join(error.message for error in errors)


def test_example_parses_in_domain():
    """Эталонный пример разбирается доменом."""
    parsed = parse_import(EXAMPLE)

    assert parsed.name == "Интервальная тренировка"
    assert parsed.sport is Sport.RUN
    assert len(parsed.intents) == 3
    assert parsed.assumptions == ["объём разминки — 3 км: в тексте не указан"]
    assert parsed.source_text == "8 по 400 через 200"


def test_schema_file_exists_and_is_readable():
    """Файл контракта лежит рядом со спецификациями и читается."""
    assert SCHEMA_PATH.exists()
    assert SCHEMA_PATH.name.endswith(".schema.json")


# ------------------------------------------------------------------ совпадение


def test_schema_step_fields_match_domain(schema: dict[str, Any]):
    """Поля шага в схеме — те же, что знает домен.

    Лишнее поле в схеме: автор пишет по схеме, домен его отвергает.
    Недостающее: формат неполон, и другая модель о нём не узнает.

    Шаг в схеме — это `oneOf`: обычный шаг или группа повторов. Обе
    формы проверяются отдельно: у них разные наборы полей.
    """
    from app.domain.workout_import import (
        KNOWN_REPEAT_FIELDS,
        KNOWN_STEP_FIELDS,
    )

    assert set(schema["$defs"]["stepPlain"]["properties"]) == set(
        KNOWN_STEP_FIELDS
    )
    assert set(schema["$defs"]["stepRepeat"]["properties"]) == set(
        KNOWN_REPEAT_FIELDS
    )


def test_schema_top_fields_match_domain(schema: dict[str, Any]):
    """Поля тренировки в схеме — те же, что знает домен."""
    from app.domain.workout_import import KNOWN_TOP_FIELDS

    schema_fields = set(schema["$defs"]["workout"]["properties"])
    assert schema_fields == set(KNOWN_TOP_FIELDS)


def test_schema_roles_match_domain(schema: dict[str, Any]):
    """Перечисление ролей в схеме — как в домене.

    Роль группы повторов — отдельная: «repeat» не обычная роль шага,
    а способ разложить одну последовательность на круги.
    """
    schema_roles = set(schema["$defs"]["stepPlain"]["properties"]["role"]["enum"])
    assert schema_roles == set(VALID_ROLES)
    # В домене роль группы одна — «repeat»; обычный шаг ею не бывает.
    assert schema_roles | {"repeat"} == {role.value for role in StepRole}
    assert schema["$defs"]["stepRepeat"]["properties"]["role"]["const"] == (
        "repeat"
    )


def test_schema_target_types_match_domain(schema: dict[str, Any]):
    """Перечисление типов объёма в схеме — как в домене.

    В домене `TargetType` пять значений, но `laps`, `reps` и `open`
    использует только планировщик (силовая, ОФП, свободная тренировка).
    Фича составной тренировки принимает `distance` и `time` — и импорт
    должен принимать ровно то же, иначе один формат значил бы разное
    в двух местах.
    """
    schema_types = set(
        schema["$defs"]["stepPlain"]["properties"]["target_type"]["enum"]
    )
    assert schema_types == set(VALID_TARGET_TYPES)
    assert schema_types <= {target.value for target in TargetType}


def test_import_accepts_every_target_type_the_text_feature_accepts():
    """Импорт принимает все типы объёма, что принимает разбор текста.

    Это проверка «импорт поддерживает всё, что поддерживает сейчас
    фича»: набор типов объёма у них один.
    """
    from app.adapters.composer import _target_type as composer_target_type

    for value in VALID_TARGET_TYPES:
        assert composer_target_type(value) is not None, (
            f"тип объёма «{value}» разбор текста не принимает, "
            f"а импорт — принимает"
        )
        assert composer_target_type(value) is TargetType(value)


def test_schema_intents_match_domain(schema: dict[str, Any]):
    """Перечисление намерений в схеме — как в домене."""
    schema_intents = set(
        schema["$defs"]["stepPlain"]["properties"]["intent"]["enum"]
    )
    assert schema_intents == set(VALID_INTENTS)


def test_schema_intents_are_understood_by_composition(schema: dict[str, Any]):
    """Каждое намерение из схемы домен умеет превратить в зону.

    Иначе импорт принял бы намерение, которое потом не понимает сборка
    шагов, и тренировка получилась бы не той.
    """
    schema_intents = set(
        schema["$defs"]["stepPlain"]["properties"]["intent"]["enum"]
    )
    assert schema_intents <= set(INTENT_ZONES)


def test_schema_sports_match_domain(schema: dict[str, Any]):
    """Перечисление видов спорта в схеме — как в домене."""
    schema_sports = set(schema["$defs"]["workout"]["properties"]["sport"]["enum"])
    assert schema_sports == set(VALID_SPORTS)
    assert schema_sports == {sport.value for sport in Sport}


def test_schema_version_matches_domain(schema: dict[str, Any]):
    """Версия формата в схеме — как в домене.

    Версия живёт в двух местах схемы: в тренировке и в обёртке батча.
    Обе должны знать ту же версию, что домен: иначе файл, написанный
    по одной форме, отвергался бы по другой.
    """
    workout_versions = schema["$defs"]["workout"]["properties"][
        "schema_version"]["enum"]
    batch_versions = schema["$defs"]["batch"]["properties"][
        "schema_version"]["enum"]

    assert IMPORT_FORMAT_VERSION in workout_versions
    assert IMPORT_FORMAT_VERSION in batch_versions


def test_schema_batch_fields_match_domain(schema: dict[str, Any]):
    """Поля обёртки в схеме — те же, что знает домен."""
    from app.domain.workout_import import KNOWN_BATCH_FIELDS

    schema_fields = set(schema["$defs"]["batch"]["properties"])
    assert schema_fields == set(KNOWN_BATCH_FIELDS)


# ------------------------------------------------------------------ совместимость с текстом


def test_format_returned_by_text_parser_passes_schema(
    validator: Draft202012Validator,
):
    """Формат, который возвращает разбор текста, проходит схему.

    Это и есть «импорт поддерживает всё, что поддерживает сейчас фича
    составной тренировки»: один формат на оба входа.
    """
    plan = ModelPlan(
        name="Фартлек",
        sport=Sport.RUN,
        intents=[],
        assumptions=["объём фартлека — 8 км: в тексте не указан"],
    )
    payload = {
        "name": plan.name,
        "sport": plan.sport.value,
        "steps": [
            {
                "role": "warmup",
                "target_type": "distance",
                "target_value": 3000,
                "intent": "easy",
                "label": "Разминка",
                "reps": 1,
                "rest_type": "distance",
                "rest_value": 0,
                "notes": "",
            },
            {
                "role": "work",
                "target_type": "distance",
                "target_value": 8000,
                "intent": "threshold",
                "label": "Фартлек",
                "reps": 1,
                "rest_type": "distance",
                "rest_value": 0,
                "notes": "",
            },
        ],
        "assumptions": plan.assumptions,
    }

    errors = sorted(validator.iter_errors(payload), key=lambda e: e.path)
    assert not errors, "; ".join(error.message for error in errors)


def test_domain_accepts_what_text_parser_produces():
    """Намерения из ответа модели домен принимает без правок."""
    payload = {
        "name": "Фартлек",
        "sport": "run",
        "steps": [
            {"role": "warmup", "target_type": "distance", "target_value": 3000,
             "intent": "easy", "label": "Разминка", "reps": 1,
             "rest_type": "distance", "rest_value": 0, "notes": ""},
            {"role": "work", "target_type": "distance", "target_value": 8000,
             "intent": "threshold", "label": "Фартлек", "reps": 1,
             "rest_type": "distance", "rest_value": 0, "notes": ""},
        ],
        "assumptions": ["что-то додумано"],
    }

    parsed = parse_import(payload)
    assert [i.intent for i in parsed.intents] == ["easy", "threshold"]
    assert parsed.assumptions == ["что-то додумано"]


# ------------------------------------------------------------------ отказы


@pytest.mark.parametrize(
    ("mutate", "needle"),
    [
        (lambda p: p.update(name=""), "название"),
        (lambda p: p.update(steps=[]), "шаги"),
        (lambda p: p.update(sport="полёт"), "вид спорта"),
        (lambda p: p.update(schema_version="99"), "версия"),
        (lambda p: p["steps"][0].update(role="заминка"), "роль"),
        (lambda p: p["steps"][0].update(intent="супер"), "намерение"),
        (lambda p: p["steps"][0].update(target_value=-5), "target_value"),
        (lambda p: p["steps"][0].update(unknown=1), "unknown"),
        (lambda p: p.update(unknown=1), "unknown"),
    ],
)
def test_bad_payload_rejected_by_both_schema_and_domain(
    validator: Draft202012Validator,
    mutate,
    needle: str,
):
    """Плохой пример отвергают и схема, и домен.

    Иначе был бы разрыв: автор пишет по схеме, а приложение отвергает.
    """
    payload = json.loads(json.dumps(EXAMPLE))
    mutate(payload)

    assert list(validator.iter_errors(payload)), "схема приняла плохой пример"
    with pytest.raises(WorkoutImportError) as error:
        parse_import(payload)
    assert needle.lower() in str(error.value).lower()


def test_schema_rejects_extra_field(validator: Draft202012Validator):
    """Лишнее поле — отказ схемы.

    `additionalProperties: false` — иначе автор положит в JSON поле,
    которого нет в формате, и потеряет его молча.
    """
    payload = json.loads(json.dumps(EXAMPLE))
    payload["hr_target"] = 160

    assert list(validator.iter_errors(payload))


def test_schema_rejects_missing_required(validator: Draft202012Validator):
    """Обязательные поля — действительно обязательные."""
    for field in ("name", "sport", "steps"):
        payload = json.loads(json.dumps(EXAMPLE))
        payload.pop(field)
        assert list(validator.iter_errors(payload)), f"схема приняла без {field}"


def test_schema_allows_optional_fields_absent(validator: Draft202012Validator):
    """Необязательные поля могут отсутствовать."""
    payload = json.loads(json.dumps(EXAMPLE))
    for field in ("assumptions", "source_text", "schema_version"):
        payload.pop(field, None)

    assert not list(validator.iter_errors(payload))


def test_schema_rejects_non_positive_volume(validator: Draft202012Validator):
    """Объём должен быть больше нуля."""
    for value in (0, -100):
        payload = json.loads(json.dumps(EXAMPLE))
        payload["steps"][0]["target_value"] = value
        assert list(validator.iter_errors(payload))


def test_schema_rejects_bad_reps(validator: Draft202012Validator):
    """Повторы — целое число не меньше 1."""
    for value in (0, 2.5):
        payload = json.loads(json.dumps(EXAMPLE))
        payload["steps"][1]["reps"] = value
        assert list(validator.iter_errors(payload))


def test_schema_requires_integer_reps(validator: Draft202012Validator):
    """Дробное число повторов — ошибка типа, а не округление.

    Схема принимает три формы, поэтому верхняя ошибка — `oneOf` («не
    подошло ни одной форме»). Причина лежит глубже: её надо искать
    в дереве ошибок, иначе тест проверит только обёртку.
    """
    payload = json.loads(json.dumps(EXAMPLE))
    payload["steps"][1]["reps"] = 8.5

    errors = list(validator.iter_errors(payload))
    assert errors

    messages = _all_messages(errors)
    assert any("integer" in message.lower() for message in messages), (
        "причина отказа — не «reps должен быть целым»: " + "; ".join(messages)
    )


# ------------------------------------------------------------------ пример


def test_example_is_valid_json():
    """Эталонный пример — валидный JSON (он же пойдёт в документацию)."""
    assert json.loads(json.dumps(EXAMPLE)) == EXAMPLE


# ------------------------------------------------------------------ документация


def test_examples_in_documentation_pass_schema(
    validator: Draft202012Validator,
):
    """Примеры из документации контракта — валидный JSON по схеме.

    Документацию отдают другой модели: она напишет по примеру. Если
    пример не проходит схему, модель напишет то, что приложение
    отвергнет.
    """
    doc = (ROOT / "specs" / "design" / "09-импорт-тренировок.md").read_text(
        encoding="utf-8"
    )
    blocks = re.findall(r"```json\n(.+?)```", doc, re.S)
    assert blocks, "в документации нет примеров JSON"

    for index, block in enumerate(blocks, start=1):
        payload = json.loads(block)
        errors = sorted(validator.iter_errors(payload), key=lambda e: e.path)
        assert not errors, (
            f"пример {index} не проходит схему: "
            + "; ".join(error.message for error in errors)
        )


def test_examples_in_documentation_parse_in_domain():
    """Примеры из документации разбираются доменом.

    Разбор идёт через батч: он принимает и одну тренировку, и несколько —
    а в документации есть примеры обеих форм.
    """
    from app.domain.workout_import_batch import parse_import_batch

    doc = (ROOT / "specs" / "design" / "09-импорт-тренировок.md").read_text(
        encoding="utf-8"
    )
    blocks = re.findall(r"```json\n(.+?)```", doc, re.S)
    assert blocks

    for block in blocks:
        parsed = parse_import_batch(json.loads(block)).workouts
        assert parsed
        for item in parsed:
            assert item.name
            assert item.sport is not None
            assert item.intents


# ------------------------------------------------------------------ формы входа


def test_schema_accepts_all_three_forms(validator: Draft202012Validator):
    """Схема принимает три формы: обёртку, одиночную тренировку, массив.

    Формы те же, что принимает домен: иначе схема и домен разошлись бы,
    и автор, написавший по схеме, получил бы отказ.
    """
    forms = [
        {"workouts": [EXAMPLE]},
        EXAMPLE,
        [EXAMPLE],
    ]
    for form in forms:
        errors = list(validator.iter_errors(form))
        assert not errors, "; ".join(
            error.message for error in errors
        )


def test_domain_accepts_all_three_forms():
    """Домен принимает те же три формы."""
    from app.domain.workout_import_batch import parse_import_batch

    forms = [
        {"workouts": [EXAMPLE]},
        EXAMPLE,
        [EXAMPLE],
    ]
    results = [parse_import_batch(form).workouts for form in forms]

    for parsed in results:
        assert len(parsed) == 1
        assert parsed[0].name == EXAMPLE["name"]
    assert results[0] == results[1] == results[2]


def test_schema_and_domain_agree_on_every_form(
    validator: Draft202012Validator,
):
    """Схема и домен принимают одно и то же — на всех формах.

    Если схема отвергает то, что домен принимает (или наоборот),
    формат расползёлся: другой модели нечем пользоваться.
    """
    from app.domain.workout_import_batch import parse_import_batch

    forms = [
        {"workouts": [EXAMPLE]},
        EXAMPLE,
        [EXAMPLE],
    ]
    for form in forms:
        schema_ok = not list(validator.iter_errors(form))
        try:
            _ = parse_import_batch(form).workouts
            domain_ok = True
        except Exception:
            domain_ok = False
        assert schema_ok == domain_ok, (
            f"схема и домен разошлись на форме {list(form)}: "
            f"схема={'ок' if schema_ok else 'отказ'}, "
            f"домен={'ок' if domain_ok else 'отказ'}"
        )


def test_batch_example_from_documentation_passes_schema(
    validator: Draft202012Validator,
):
    """Пример с несколькими тренировками из документации — валиден.

    Документацию отдают другой модели: она напишет по примеру.
    """
    doc = (ROOT / "specs" / "design" / "09-импорт-тренировок.md").read_text(
        encoding="utf-8"
    )
    blocks = re.findall(r"```json\n(.+?)```", doc, re.S)

    multi = _multi_workout_blocks(blocks)
    assert multi, "в документации нет примера с несколькими тренировками"

    for block in multi:
        payload = json.loads(block)
        errors = list(validator.iter_errors(payload))
        assert not errors, "; ".join(
            error.message for error in errors
        )


def test_batch_example_from_documentation_parses_in_domain():
    """Пример с несколькими тренировками разбирается доменом."""
    from app.domain.workout_import_batch import parse_import_batch

    doc = (ROOT / "specs" / "design" / "09-импорт-тренировок.md").read_text(
        encoding="utf-8"
    )
    blocks = re.findall(r"```json\n(.+?)```", doc, re.S)

    multi = _multi_workout_blocks(blocks)
    assert multi

    for block in multi:
        parsed = parse_import_batch(json.loads(block)).workouts
        assert len(parsed) >= 2, "в примере должно быть несколько тренировок"


def test_schema_batch_limit_matches_domain(schema: dict[str, Any]):
    """Предел числа тренировок в схеме — как в домене.

    Схема, разрешающая больше, чем домен примет, вводит в заблуждение:
    файл по схеме пройдёт проверку, а приложение его отвергнет.
    """
    from app.domain.workout_import_batch import MAX_BATCH_SIZE

    schema_max = schema["$defs"]["batch"]["properties"]["workouts"]["maxItems"]
    assert schema_max == MAX_BATCH_SIZE
