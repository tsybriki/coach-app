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

from dataclasses import dataclass
from datetime import date
from typing import Any, NoReturn

from app.domain.composition import CompositionError, WorkoutIntent
from app.domain.enums import Sport, StepRole, TargetType

__all__ = [
    "IMPORT_FORMAT_VERSION",
    "KNOWN_BATCH_FIELDS",
    "KNOWN_REPEAT_FIELDS",
    "SUPPORTED_FORMAT_VERSIONS",
    "VALID_INTENTS",
    "VALID_ROLES",
    "VALID_TARGET_TYPES",
    "ImportedWorkout",
    "WorkoutImportError",
    "parse_import",
]


# Версия формата. В формате будет расширение, и старый импорт должен
# отличаться от нового: без версии старый файл молча прочитали бы по
# новым правилам.
#
# Второй формат — расширение первого: он добавил дату тренировки,
# шаг-группу повторов и трусцу. Старые файлы разбираются по-старому,
# поэтому первый формат поддерживается и дальше.
IMPORT_FORMAT_VERSION = "2"
SUPPORTED_FORMAT_VERSIONS = ("1", "2")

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
    # Восстановительная трусца: зона лёгкая, но темп медленнее лёгкого
    # бега. Отдельное намерение, а не «easy»: смешивать их нельзя.
    "jog",
)

VALID_ROLES = ("warmup", "work", "rest", "cooldown", "transition")

# Роль шага-группы: последовательность шагов, повторённая reps раз.
REPEAT_ROLE = "repeat"

# Сколько повторов у группы и сколько шагов в круге.
MAX_REPEAT_REPS = 50
MAX_REPEAT_STEPS = 20

VALID_TARGET_TYPES = ("distance", "time")

VALID_SPORTS = ("run", "bike", "swim", "hiit", "strength", "ofp", "mobility")

# Поля шага, которые формат знает. Лишние — отказ: в формате нет
# «прочих полей», и молча выбросить неизвестное поле — значит потерять
# то, ради чего импортировали.
KNOWN_STEP_FIELDS = (
    "role", "sport", "target_type", "target_value", "intent",
    "label", "reps", "rest_type", "rest_value", "notes",
)

# Поля группы повторов: шаг-группа «repeat» — это последовательность
# шагов, повторённая reps раз.
KNOWN_REPEAT_FIELDS = ("role", "reps", "steps", "label", "notes")

KNOWN_TOP_FIELDS = (
    "name", "sport", "steps", "assumptions", "source_text", "schema_version",
    # Дата тренировки внутри недели: указана — тренировка встаёт на этот
    # день, не указана — остаётся непривязанной.
    "date",
)

# Поля обёртки импорта — уровнем выше отдельной тренировки.
#
# Обёртка `{workouts: [...]}` — рекомендуемая форма для нескольких
# тренировок: в ней можно добавить поля уровня импорта, не задев
# формат самой тренировки.
#
# `action` — режим импорта: что он делает с открытой неделей.
KNOWN_BATCH_FIELDS = ("workouts", "schema_version", "action")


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


def _parse_repeat_group(item: dict[str, Any], index: int | str,
                         default_sport: Sport) -> WorkoutIntent:
    """Шаг-группа «repeat» → намерение с вложенными шагами.

    Группа — это одна последовательность шагов, повторённая reps раз.
    Объём группы считается по всем кругам, поэтому и репс, и длина
    последовательности ограничены: иначе в тренировку попадёт объём,
    который человек не описал.
    """
    unknown = [key for key in item if key not in KNOWN_REPEAT_FIELDS]
    if unknown:
        _fail(f"шаг-группа {index}: неизвестные поля: {', '.join(sorted(unknown))}")

    reps = _positive_int(item.get("reps"), f"шаг-группа {index}: reps", 1)
    if reps > MAX_REPEAT_REPS:
        _fail(f"шаг-группа {index}: повторов больше {MAX_REPEAT_REPS}")

    raw_steps = item.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        _fail(f"шаг-группа {index}: не указаны шаги круга")
    if len(raw_steps) > MAX_REPEAT_STEPS:
        _fail(f"шаг-группа {index}: шагов в круге больше {MAX_REPEAT_STEPS}")

    nested = [
        _parse_step(step, f"{index}.{position}", default_sport)
        for position, step in enumerate(raw_steps, start=1)
    ]
    for step in nested:
        if step.steps:
            _fail(f"шаг-группа {index}: внутри группы не может быть ещё одной группы")

    return WorkoutIntent(
        role=StepRole.REPEAT,
        sport=default_sport,
        target_type=TargetType.DISTANCE,
        target_value=0.0,
        intent="easy",
        label=str(item.get("label") or "").strip(),
        reps=reps,
        notes=str(item.get("notes") or "").strip(),
        steps=tuple(nested),
    )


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
    if version is None:
        return
    if str(version) not in SUPPORTED_FORMAT_VERSIONS:
        supported = ", ".join(f"«{item}»" for item in SUPPORTED_FORMAT_VERSIONS)
        _fail(f"версия формата «{version}» не поддерживается "
              f"(поддерживаются: {supported})")


@dataclass(frozen=True)
class ImportedWorkout:
    """Разобранная тренировка импорта.

    Всё, что файл сказал о тренировке: название, вид спорта, шаги
    (намерения), допущения, исходный текст и дату. Дата нужна, чтобы
    тренировка встала на свой день недели; пустая — тренировка остаётся
    непривязанной.
    """

    name: str
    sport: Sport
    intents: list[WorkoutIntent]
    assumptions: list[str]
    source_text: str = ""
    date: date | None = None


def parse_import(payload: Any) -> ImportedWorkout:
    """JSON импорта → разобранная тренировка.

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

    return ImportedWorkout(
        name=name,
        sport=sport,
        intents=intents,
        assumptions=assumptions,
        source_text=source_text or "",
        date=_parse_date(payload.get("date")),
    )


def _parse_date(value: Any) -> date | None:
    """Дата тренировки внутри недели — ISO, «2026-12-14».

    Не указана — тренировка остаётся непривязанной. Указана, но это не
    дата — отказ: молча проигнорировать дату значит поставить тренировку
    не туда.
    """
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        _fail("поле «date» — не дата")
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        _fail(f"не понята дата «{value}» (нужен вид «2026-12-14»)")


def _parse_step(item: Any, index: int | str, default_sport: Sport) -> WorkoutIntent:
    """Один шаг формата → намерение.

    Шагом может быть и группа повторов: role «repeat», сколько раз
    повторить (reps) и сама последовательность шагов круга (steps).
    """
    if not isinstance(item, dict):
        _fail(f"шаг {index} — не объект")
    if item.get("role") == REPEAT_ROLE:
        return _parse_repeat_group(item, index, default_sport)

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
