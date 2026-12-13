"""
workout_import.py — импорт тренировки из JSON.

JSON — тот же формат, что возвращает разбор текста: `{name, sport,
steps[], assumptions[]}`. Значит, **один путь обслуживает и текст, и
JSON**: импорт разбирает JSON в те же `WorkoutIntent[]`, что и модель.

**Почему не отдельный формат для импорта.** Если бы импорт давал свои
данные, всё, что умеет фича «составная тренировка» (зона по
намерению, темп по форме, повторы, отдых, автоназвание), пришлось бы
дублировать — а потом они разъедутся. Общий формат = поддержка всех
возможностей по умолчанию.

**Границы разбора.** Только то, что человек назвал: объём, повторы,
отдых, намерение. Зон, темпов, пульсов и минут в формате нет — их
считает домен по профилю атлета и таблице Дэниэлса. Формат, который
даёт числа, которые домен потом посчитает иначе, был бы ловушкой.

**Отказ вместо догадки.** Неизвестное намерение, отрицательный объём,
шаг без роли — это отказ с понятным текстом, а не «поправим и пойдём
дальше»: молчаливая починка превращает чужую ошибку в чужую же тренировку.
"""
from __future__ import annotations

from typing import Any, NoReturn

from app.domain.composition import CompositionError, WorkoutIntent
from app.domain.enums import Sport, StepRole, TargetType

__all__ = [
    "IMPORT_FORMAT_VERSION",
    "KNOWN_BATCH_FIELDS",
    "VALID_INTENTS",
    "VALID_ROLES",
    "VALID_TARGET_TYPES",
    "WorkoutImportError",
    "parse_import",
]


# Версия формата. В формате будет расширение, и старый импорт должен
# отличаться от нового: без версии старый файл молча прочитали бы по
# новым правилам.
IMPORT_FORMAT_VERSION = "1"

# Намерение по интенсивности → зона правила Дэниэлса.
#
# Тот же набор, что принимает разбор текста: домен знает, что значит
# «порог» (пульс, темп, зона), и не должен получать это от автора.
VALID_INTENTS = (
    "easy",
    "long",
    "marathon",
    "steady",
    "threshold",
    "interval",
    "repetition",
)

VALID_ROLES = ("warmup", "work", "rest", "cooldown", "transition")

VALID_TARGET_TYPES = ("distance", "time")

VALID_SPORTS = ("run", "bike", "swim", "hiit", "strength", "ofp", "mobility")

# Поля шага, которые формат знает. Лишние — отказ: в формате нет
# «прочих полей», и молча выбросить неизвестное поле — значит потерять
# то, ради чего импортировали.
KNOWN_STEP_FIELDS = (
    "role", "sport", "target_type", "target_value", "intent",
    "label", "reps", "rest_type", "rest_value", "notes",
)

KNOWN_TOP_FIELDS = (
    "name", "sport", "steps", "assumptions", "source_text", "schema_version",
)

# Поля обёртки импорта — уровнем выше отдельной тренировки.
#
# Обёртка `{workouts: [...]}` — рекомендуемая форма для нескольких
# тренировок: в ней можно добавить поля уровня импорта, не задев
# формат самой тренировки.
KNOWN_BATCH_FIELDS = ("workouts", "schema_version")


class WorkoutImportError(CompositionError):
    """Формат импорта нарушен.

    Наследует `CompositionError`: разбор текста и импорт JSON — одна
    ошибка для вызывающего.
    """


def _fail(message: str) -> NoReturn:
    raise WorkoutImportError(message)


def _sport(value: Any, default: Sport) -> Sport:
    """Вид спорта из строки.

    Не указан — берётся `default` (вид тренировки). Указан, но не
    понятен — отказ: молча заменить «бег» на вид тренировки значит
    потерять то, что автор написал.
    """
    if value is None:
        return default
    text = str(value).strip().lower()
    if text not in VALID_SPORTS:
        _fail(f"не понятен вид спорта «{text}»")
    return Sport(text)


def _role(value: Any) -> StepRole | None:
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if text not in VALID_ROLES:
        return None
    return StepRole(text)


def _target_type(value: Any) -> TargetType | None:
    if not isinstance(value, str):
        return None
    text = value.strip().lower()
    if text not in VALID_TARGET_TYPES:
        return None
    return TargetType(text)


def _number(value: Any, field: str, *, allow_zero: bool = False) -> float:
    """Число из поля. Не число — отказ, а не ноль."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(f"поле «{field}» — не число")
    number = float(value)
    if allow_zero:
        if number < 0:
            _fail(f"поле «{field}» отрицательное")
    elif number <= 0:
        _fail(f"поле «{field}» должно быть больше нуля")
    return number


def _positive_int(value: Any, field: str, default: int) -> int:
    """Целое число. Мусор — значение по умолчанию, а не отказ.

    `reps` и `rest_value` — необязательные поля со значениями по
    умолчанию; отсутствие значения не ошибка формата.
    """
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        _fail(f"поле «{field}» — не целое число")
    if value < 1:
        _fail(f"поле «{field}» должно быть не меньше 1")
    return value


def check_version(payload: dict[str, Any]) -> None:
    """Версия формата — как в коде, так и в обёртке батча.

    Проверка была только у одной тренировки, а версия в обёртке — то
    же поле — молча игнорировалась: файл нового формата в обёртке проходил
    как старый.
    """
    version = payload.get("schema_version")
    if version is not None and str(version) != IMPORT_FORMAT_VERSION:
        _fail(f"версия формата «{version}» не поддерживается "
              f"(ждалась «{IMPORT_FORMAT_VERSION}»)")


def parse_import(payload: Any) -> tuple[str, Sport, list[WorkoutIntent], list[str], str]:
    """JSON импорта → название, вид спорта, намерения, допущения, текст.

    Возвращает ровно то, из чего дальше собирается тренировка: тот же
    набор, что даёт разбор текста.
    """
    if not isinstance(payload, dict):
        _fail("импорт должен быть объектом JSON")

    unknown = [key for key in payload if key not in KNOWN_TOP_FIELDS]
    if unknown:
        _fail(f"неизвестные поля: {', '.join(sorted(unknown))}")

    check_version(payload)

    name = payload.get("name")
    if not isinstance(name, str) or not name.strip():
        _fail("не указано название тренировки")
    name = name.strip()

    # Вид спорта у тренировки обязателен: по контракту формата он есть
    # всегда, а «не бег, а плавание» молча превратилось бы в бег.
    sport_value = payload.get("sport")
    if sport_value is None:
        _fail("не указан вид спорта")
    sport = _sport(sport_value, Sport.RUN)

    steps_raw = payload.get("steps")
    if not isinstance(steps_raw, list) or not steps_raw:
        _fail("не указаны шаги тренировки")

    intents: list[WorkoutIntent] = []
    for index, item in enumerate(steps_raw, start=1):
        intents.append(_parse_step(item, index, sport))

    assumptions = [
        str(text).strip()
        for text in (payload.get("assumptions") or [])
        if str(text).strip()
    ]
    source_text = payload.get("source_text")
    if source_text is not None and not isinstance(source_text, str):
        _fail("поле «source_text» — не строка")

    return name, sport, intents, assumptions, source_text or ""


def _parse_step(item: Any, index: int, default_sport: Sport) -> WorkoutIntent:
    """Один шаг формата → намерение."""
    if not isinstance(item, dict):
        _fail(f"шаг {index} — не объект")

    unknown = [key for key in item if key not in KNOWN_STEP_FIELDS]
    if unknown:
        _fail(f"шаг {index}: неизвестные поля: {', '.join(sorted(unknown))}")

    role = _role(item.get("role"))
    if role is None:
        _fail(f"шаг {index}: не указана или не понятна роль")

    target_type = _target_type(item.get("target_type"))
    if target_type is None:
        _fail(f"шаг {index}: не указан или не понятен тип объёма")

    target_value = _number(item.get("target_value"), f"шаг {index}: target_value")

    intent = item.get("intent")
    if intent is None:
        intent = "easy"
    else:
        intent = str(intent).strip().lower()
        if intent not in VALID_INTENTS:
            _fail(f"шаг {index}: не понятно намерение «{intent}»")

    sport = _sport(item.get("sport"), default_sport)

    rest_type = item.get("rest_type")
    if rest_type is None:
        rest_type = TargetType.DISTANCE
    else:
        parsed = _target_type(rest_type)
        if parsed is None:
            _fail(f"шаг {index}: не указан или не понятен тип отдыха")
        rest_type = parsed

    return WorkoutIntent(
        role=role,
        sport=sport,
        target_type=target_type,
        target_value=target_value,
        intent=intent,
        label=str(item.get("label") or "").strip(),
        reps=_positive_int(item.get("reps"), f"шаг {index}: reps", 1),
        notes=str(item.get("notes") or "").strip(),
        rest_type=rest_type,
        rest_value=_number(
            item.get("rest_value", 0.0), f"шаг {index}: rest_value",
            allow_zero=True,
        ),
    )
