"""Импорт формата 2: дата, группы повторов, трусца, плавание.

ТЗ (13.12.2026): импорт недели с датами, составными сериями повторов,
трусцой и плейсхолдером плавания.

Что проверяется:
  - дата тренировки разбирается и ставит тренировку на свой день;
  - без даты тренировка остаётся непривязанной, как раньше;
  - группа `repeat` разворачивается в круги, и объём считается по ним
    всем, а не по одному кругу;
  - трусца — лёгкая зона, но её собственный темп: не «лёгкий бег»;
  - плейсхолдер плавания импортируется и не идёт в беговой километраж;
  - `source_text` попадает в блок «Зачем» — без нового поля.
"""
from __future__ import annotations

from datetime import date

import pytest

from app.domain.composition import build_steps
from app.domain.entities import Athlete, Week
from app.domain.enums import Sport, StepRole, WeekStatus
from app.domain.workout_import import WorkoutImportError, parse_import
from app.domain.workout_import_batch import parse_import_batch
from app.services.workout_import_service import (
    week_with_imported,
    workouts_from_intents,
)
from app.services.workout_import_service import (
    workouts_from_intents as build_pair,
)

# Зона **пульса атлета**, в которую попадает зона правила.
ZONE_ATHLETE_EASY = "Z2"


def _athlete() -> Athlete:
    return Athlete(
        vdot=49.0,
        hr_max=182,
        rhr=48,
        lth=164,
        hr_zones={"Z1": (100, 118), "Z2": (118, 135), "Z5": (160, 168)},
        ftp_w=411.0,
    )


# Темпы по зонам **правила** (E, T, I, R).
PACE = {"E": 335.0, "M": 300.0, "T": 260.0, "I": 240.0, "R": 230.0}


def _repeat_payload(**overrides):
    payload = {
        "schema_version": "2",
        "name": "Повторы: 3×(200 + 200 + 800)",
        "sport": "run",
        "date": "2026-12-14",
        "source_text": "Стадионная классика.",
        "steps": [
            {
                "role": "warmup", "target_type": "distance",
                "target_value": 3000, "intent": "easy",
            },
            {
                "role": "repeat",
                "reps": 3,
                "steps": [
                    {"role": "work", "target_type": "distance",
                     "target_value": 200, "intent": "repetition"},
                    {"role": "rest", "target_type": "distance",
                     "target_value": 200, "intent": "jog"},
                    {"role": "work", "target_type": "distance",
                     "target_value": 200, "intent": "repetition"},
                    {"role": "rest", "target_type": "distance",
                     "target_value": 400, "intent": "jog"},
                    {"role": "work", "target_type": "distance",
                     "target_value": 800, "intent": "repetition"},
                    {"role": "rest", "target_type": "distance",
                     "target_value": 400, "intent": "jog"},
                ],
            },
            {
                "role": "cooldown", "target_type": "distance",
                "target_value": 1500, "intent": "easy",
            },
        ],
    }
    payload.update(overrides)
    return payload


# ------------------------------------------------------------------ дата


def test_i71_date_is_parsed():
    """Дата тренировки разбирается в дату."""
    parsed = parse_import(_repeat_payload())

    assert parsed.date == date(2026, 12, 14)


def test_i71_workout_without_date_has_no_date():
    """Без даты тренировка остаётся непривязанной, как раньше."""
    payload = _repeat_payload()
    payload.pop("date")

    assert parse_import(payload).date is None


def test_i71_bad_date_is_refused():
    """Мусор в дате — отказ, а не «непривязанная тренировка».

    Иначе импорт пройдёт, а тренировка встанет не на тот день.
    """
    with pytest.raises(WorkoutImportError) as error:
        parse_import(_repeat_payload(date="14.12.2026"))

    assert "дата" in str(error.value).lower()


def test_i71_date_puts_the_workout_on_that_day():
    """Дата ставит тренировку на свой день недели.

    День нумеруется как в окнах: 0 — воскресенье. 14.12.2026 — понедельник.
    """
    parsed = parse_import(_repeat_payload())
    _, workout = build_pair(
        name=parsed.name,
        sport=parsed.sport,
        intents=[],
        composition_steps=[],
        duration_min=30.0,
        distance_m=8000.0,
        assumptions=[],
        source_text=parsed.source_text,
        workout_id="w-import-date",
        request_id="r-import-date",
        workout_date=parsed.date,
    )

    objective = workout.objective or {}
    assert objective["day"] == 1
    assert objective["date"] == "2026-12-14"


def test_i71_workout_without_date_has_no_day():
    """Без даты у тренировки нет дня — она висяк."""
    payload = _repeat_payload()
    payload.pop("date")
    parsed = parse_import(payload)

    _, workout = build_pair(
        name=parsed.name,
        sport=parsed.sport,
        intents=[],
        composition_steps=[],
        duration_min=30.0,
        distance_m=8000.0,
        assumptions=[],
        source_text="",
        workout_id="w-import-nodate",
        request_id="r-import-nodate",
        workout_date=parsed.date,
    )

    assert "day" not in (workout.objective or {})


# ------------------------------------------------------------------ группа repeat


def test_i72_repeat_group_is_parsed():
    """Группа повторов разбирается в намерение с вложенными шагами."""
    parsed = parse_import(_repeat_payload())

    group = parsed.intents[1]
    assert group.role is StepRole.REPEAT
    assert group.reps == 3
    assert len(group.steps) == 6
    assert group.steps[0].intent == "repetition"
    assert group.steps[1].intent == "jog"


def test_i72_repeat_group_expands_into_rounds():
    """Группа разворачивается в круги: у каждого круга свой номер."""
    parsed = parse_import(_repeat_payload())
    composition = build_steps(parsed.intents, _athlete(), PACE)

    steps = [item.step for item in composition.steps]
    rounds = sorted({step.round for step in steps if step.round is not None})
    assert rounds == [1, 2, 3]
    # В каждом круге — шесть блоков: три работы и три паузы.
    first_round = [s for s in steps if s.round == 1]
    assert len(first_round) == 6


def test_i72_repeat_group_counts_every_round_in_the_volume():
    """Объём группы — по всем кругам.

    Три круга по 2200 м — это 6600 м, а не 2200: объём тренировки
    показывает, сколько бег в самом деле.
    """
    from app.domain.derivations import steps_distance_km

    parsed = parse_import(_repeat_payload())
    composition = build_steps(parsed.intents, _athlete(), PACE)
    steps = [item.step for item in composition.steps]

    # 3000 разминка + 3×(200+200+200+400+800+400) + 1500 заминка.
    assert round(steps_distance_km(steps) * 1000) == 11100


def test_i72_repeat_group_blocks_are_marked():
    """У блоков круга видно, сколько кругов и какой это блок."""
    parsed = parse_import(_repeat_payload())
    composition = build_steps(parsed.intents, _athlete(), PACE)

    work = next(
        item.step for item in composition.steps
        if item.step.role is StepRole.WORK
    )
    assert work.focus_value["set_reps"] == 3
    assert work.focus_value["set_blocks"] == 6
    assert work.focus_value["set_block"] == 1


def test_i72_repeat_group_without_steps_is_refused():
    """Группа без шагов — отказ: круга не из чего собрать."""
    payload = _repeat_payload()
    payload["steps"] = [{
        "role": "repeat", "reps": 3, "steps": [],
    }]

    with pytest.raises(WorkoutImportError):
        parse_import(payload)


def test_i72_nested_repeat_group_is_refused():
    """Внутри группы не может быть ещё одной группы."""
    payload = _repeat_payload()
    payload["steps"] = [{
        "role": "repeat",
        "reps": 2,
        "steps": [{
            "role": "repeat",
            "reps": 2,
            "steps": [{
                "role": "work", "target_type": "distance",
                "target_value": 400, "intent": "repetition",
            }],
        }],
    }]

    with pytest.raises(WorkoutImportError) as error:
        parse_import(payload)

    assert "групп" in str(error.value).lower()


def test_i72_too_many_reps_is_refused():
    """Повторов больше 50 — отказ: это не неделя, а опечатка."""
    payload = _repeat_payload()
    payload["steps"] = [{
        "role": "repeat",
        "reps": 51,
        "steps": [{
            "role": "work", "target_type": "distance",
            "target_value": 400, "intent": "repetition",
        }],
    }]

    with pytest.raises(WorkoutImportError):
        parse_import(payload)


# ------------------------------------------------------------------ трусца


def test_i69_jog_is_easy_zone_with_its_own_pace():
    """Трусца — лёгкая зона, но темп свой: медленнее лёгкого бега."""
    parsed = parse_import(_repeat_payload())
    composition = build_steps(parsed.intents, _athlete(), PACE)

    jog = next(
        item.step for item in composition.steps
        if item.step.role is StepRole.REST
    )
    assert jog.focus_value["zone"] == ZONE_ATHLETE_EASY
    assert jog.focus_value["pause"] == "jog"
    assert jog.focus_value["pause_label"] == "трусца"

    easy = composition.steps[0].step
    assert jog.focus_value["pace_min_per_km"] != easy.focus_value[
        "pace_min_per_km"]


def test_i69_jog_pace_is_slower_than_easy():
    """Темп трусцы — медленнее лёгкого бега.

    Иначе «трусца» была бы лёгким бегом, и объём пауз считался бы
    не по той таблице.
    """
    from app.domain.methodology import easy_pace_sec, jog_pace_sec

    jog = jog_pace_sec(PACE)
    easy = easy_pace_sec(PACE)
    assert jog is not None and easy is not None
    assert jog > easy


# ------------------------------------------------------------------ плавание


def test_i73_swim_placeholder_imports():
    """Плейсхолдер плавания импортируется без ошибок."""
    parsed = parse_import_batch({
        "schema_version": "2",
        "workouts": [{
            "date": "2026-12-15",
            "name": "Бассейн",
            "sport": "swim",
            "source_text": "Разгрузить ноги.",
            "steps": [
                {"role": "work", "target_type": "time", "target_value": 45},
            ],
        }],
    }).workouts

    assert len(parsed) == 1
    assert parsed[0].sport is Sport.SWIM
    assert parsed[0].intents[0].target_type.value == "time"


def test_i73_swim_step_gets_no_running_pace():
    """Плавательный шаг не получает беговый темп.

    Темпы зон — беговые. 45 минут в бассейне по беговому темпу — это
    8 километров бега, которых не было.
    """
    parsed = parse_import({
        "schema_version": "2",
        "name": "Бассейн",
        "sport": "swim",
        "steps": [
            {"role": "work", "target_type": "time", "target_value": 45},
        ],
    })

    composition = build_steps(parsed.intents, _athlete(), PACE)
    step = composition.steps[0].step

    assert "pace_min_per_km" not in (step.focus_value or {})
    assert step.duration_min == 45.0


def test_i73_swim_does_not_count_into_run_distance():
    """Плавание не идёт в беговой километраж недели.

    Факт недели считает беговые километры по сессиям со спортом `run`.
    План должен считаться так же, иначе «N из M» сравнивает бег с суммой
    по всем видам спорта.
    """
    week = Week(
        id="W9",
        plan_id="p",
        season_week=9,
        start=date(2026, 11, 29),
        end=date(2026, 12, 5),
        status=WeekStatus.PROPOSED,
        focus="Набираем 60 км",
        load_target={},
        requests=[],
        assignments=[],
        unplaced=[],
        workouts=[],
    )

    parsed = parse_import_batch({
        "schema_version": "2",
        "workouts": [{
            "date": "2026-12-15",
            "name": "Бассейн",
            "sport": "swim",
            "steps": [
                {"role": "work", "target_type": "time", "target_value": 45},
            ],
        }],
    }).workouts

    pairs = []
    for index, item in enumerate(parsed):
        composition = build_steps(item.intents, _athlete(), PACE)
        pairs.append(build_pair(
            name=item.name,
            sport=item.sport,
            intents=[],
            composition_steps=[s.step for s in composition.steps],
            duration_min=45.0,
            distance_m=0.0,
            assumptions=[],
            source_text=item.source_text,
            workout_id=f"w-import-swim-{index}",
            request_id=f"r-import-swim-{index}",
            workout_date=item.date,
        ))

    updated = week_with_imported(week, pairs)
    assert updated.load_target["distance_m"] == 0.0
    assert updated.load_target["minutes"] == 45.0


# ------------------------------------------------------------------ «Зачем»


def test_i74_source_text_becomes_the_rationale():
    """`source_text` из файла — это текст в блоке «Зачем»."""
    parsed = parse_import(_repeat_payload())

    _, workout = workouts_from_intents(
        name=parsed.name,
        sport=parsed.sport,
        intents=[],
        composition_steps=[],
        duration_min=30.0,
        distance_m=8000.0,
        assumptions=[],
        source_text=parsed.source_text,
        workout_id="w-import-why",
        request_id="r-import-why",
    )

    assert workout.rationale == "Стадионная классика."


def test_i74_empty_source_text_keeps_the_fallback():
    """Без текста остаётся прежняя заглушка.

    Пустой блок «Зачем» на экране выглядит как ошибка, а не как
    «человек ничего не написал».
    """
    parsed = parse_import(_repeat_payload(source_text=""))

    _, workout = workouts_from_intents(
        name=parsed.name,
        sport=parsed.sport,
        intents=[],
        composition_steps=[],
        duration_min=30.0,
        distance_m=8000.0,
        assumptions=[],
        source_text=parsed.source_text,
        workout_id="w-import-norationale",
        request_id="r-import-norationale",
    )

    assert workout.rationale == "Тренировка из импорта."


# ------------------------------------------------------------------ обратная совместимость


def test_i70_first_format_file_still_imports():
    """Файл первого формата импортируется как раньше."""
    payload = {
        "schema_version": "1",
        "name": "Лёгкий бег",
        "sport": "run",
        "steps": [{
            "role": "work", "target_type": "distance",
            "target_value": 8000, "intent": "easy",
        }],
    }

    parsed = parse_import(payload)

    assert parsed.name == "Лёгкий бег"
    assert parsed.date is None
    assert len(parsed.intents) == 1
