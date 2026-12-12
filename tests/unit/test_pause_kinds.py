"""Паузы внутри качественной работы: лёгкий бег, трусца, отдых.

ТЗ Кирилла (12.12.2026): в шаблонах 24-недельного плана восстановительная
трусца была записана как E (лёгкий бег), из-за чего искажался расчёт
километража. Видов паузы три, и считаются они по-разному:

- **E** — лёгкий бег: дистанция по темпу E;
- **jog** — восстановительная трусца: бег на месте, по стадионной таблице
  (30 с → 100 м, 1-2 мин → 200 м, 3 мин → 400 м, 4 мин → 600 м);
- **rest** — отдых без бега: метров нет вовсе.

Разметка шаблонов недель 7-24 задана по книге (Кирилл, 12.12.2026):
перебивка пороговой работы в неделях 11, 12, 16 и 18 — лёгкий бег;
короткая пауза после порогового блока — отдых; всё остальное — трусца.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.adapters.daniels import load_paces, load_plan
from app.domain.entities import Athlete
from app.domain.enums import StepRole
from app.domain.methodology import (
    JOG_PACE_OFFSET_SEC,
    PAUSE_JOG,
    PAUSE_REST,
    RecipeSegment,
    build_steps,
    easy_pace_sec,
    jog_distance_m,
    jog_pace_sec,
    segment_distance_m,
)

REPO = Path(__file__).resolve().parent.parent.parent
REFERENCE = REPO / "reference" / "daniels"

HR_ZONES = {
    "Z1": (100, 118), "Z2": (118, 135), "Z3": (136, 150), "Z4": (150, 160),
    "Z5": (160, 168), "Z6": (169, 172), "Z7": (173, 182),
}


@pytest.fixture(scope="module")
def paces():
    return load_paces(REFERENCE)


@pytest.fixture(scope="module")
def plan():
    return load_plan(REFERENCE)


@pytest.fixture
def athlete() -> Athlete:
    return Athlete(
        vdot=49.0,
        hr_zones=HR_ZONES,
        hr_max=182,
        rhr=54,
        lth=164,
    )


def recipes_of(plan, phase: int, week: int, kind: str):
    """Все рецепты недели программы по виду работы.

    Вида может быть два: в неделе 12 пороговая работа стоит и целиком
    («45 мин»), и с перебивками (альтернатива из книги).
    """
    entry = plan.week(phase, week)
    assert entry is not None, f"нет недели {phase}:{week}"
    found = [r for r in entry.recipes if r.kind == kind]
    assert found, f"в неделе {phase}:{week} нет работы {kind}"
    return found


def recipe_of(plan, phase: int, week: int, kind: str):
    """Первый рецепт недели программы по виду работы."""
    return recipes_of(plan, phase, week, kind)[0]


def steps_of(recipe, paces, athlete):
    return build_steps(recipe, paces.pace_by_zone(athlete.vdot), athlete)


def pauses_of(recipe):
    """Все паузы рецепта: куски с пометкой вида паузы."""
    result = []
    for recipe_set in recipe.sets:
        result.extend(recipe_set.segments)
    result.extend(recipe.flat)
    return [s for s in result if s.pause]


def all_pauses(plan, phase: int, week: int):
    """Все паузы недели программы."""
    entry = plan.week(phase, week)
    assert entry is not None
    result = []
    for recipe in entry.recipes:
        result.extend(pauses_of(recipe))
    return result


# ------------------------------------------------------------------ счёт пауз


def test_i67_rest_has_no_distance_and_jog_has():
    """I67: отдых без бега метров не даёт, трусца — бег.

    Отдых — это «постоять», а трусца — это «пробежать трусцой на месте».
    Если считать отдых как лёгкий бег, километраж недели завышается на
    сотни метров в каждой серии.
    """
    pace_by_zone = {"E": 300.0}
    rest = RecipeSegment(zone="E", minutes=2.0, pause=PAUSE_REST)
    jog = RecipeSegment(zone="E", minutes=2.0, pause=PAUSE_JOG)
    assert segment_distance_m(rest, pace_by_zone) == 0.0, (
        "отдых без бега — ноль метров"
    )
    assert segment_distance_m(jog, pace_by_zone) == 200.0, (
        "две минуты трусцы — 200 м по стадионной таблице"
    )


def test_i67_jog_by_distance_is_taken_as_is():
    """I67: заданная трусцой дистанция берётся как есть."""
    jog = RecipeSegment(zone="E", distance_m=800.0, pause=PAUSE_JOG)
    assert segment_distance_m(jog, {"E": 300.0}) == 800.0


def test_i68_jog_time_follows_stadium_table():
    """I68: трусца по времени — стадионная таблица.

    30 с → 100 м, 1-2 мин → 200 м, 3 мин → 400 м, 4 мин → 600 м.
    """
    assert jog_distance_m(0.5) == 100.0
    assert jog_distance_m(1.0) == 200.0
    assert jog_distance_m(2.0) == 200.0
    assert jog_distance_m(3.0) == 400.0
    assert jog_distance_m(4.0) == 600.0


def test_i68_jog_time_in_segment_distance():
    """I68: то же правило работает в куске работы."""
    segment = RecipeSegment(zone="E", minutes=3.0, pause=PAUSE_JOG)
    assert segment_distance_m(segment, {"E": 300.0}) == 400.0, (
        "три минуты трусцы — 400 м"
    )


# ------------------------------------------------------------------ разметка


@pytest.mark.parametrize("phase,week", [(2, 11), (2, 12), (3, 16), (3, 18)])
def test_threshold_breaks_are_easy_not_jog(plan, phase, week):
    """Перебивка пороговой работы в неделях 11, 12, 16 и 18 — E.

    Это переход между пороговыми отрезками, а не восстановление внутри
    серии: атлет продолжает бежать, просто легче.
    """
    breaks = []
    for recipe in recipes_of(plan, phase, week, "T"):
        breaks.extend(s for s in recipe.flat if s.zone == "E")
    assert breaks, f"в неделе {week} есть перебивка"
    for segment in breaks:
        assert segment.pause is None, (
            f"перебивка недели {week} помечена как {segment.pause}"
        )
        assert segment.minutes is not None, "перебивка задана временем"


@pytest.mark.parametrize("phase,week", [(2, 7), (2, 9), (3, 13), (3, 15),
                                        (3, 17)])
def test_short_break_after_threshold_block_is_rest(plan, phase, week):
    """Короткая пауза после порогового блока — отдых без бега."""
    recipe = recipe_of(plan, phase, week, "T")
    rests = [s for s in pauses_of(recipe) if s.pause == PAUSE_REST]
    assert rests, f"в неделе {week} есть отдых после порогового блока"
    for segment in rests:
        assert segment.minutes is not None and segment.minutes <= 2.0, (
            "короткая пауза — до двух минут"
        )


@pytest.mark.parametrize("phase,week", [(4, 20), (4, 22)])
def test_rest_after_threshold_block_in_plan_b(plan, phase, week):
    """В Плане Б после порогового блока — отдых, а трусца — в остальном."""
    recipe = recipe_of(plan, phase, week, "T")
    kinds = {s.pause for s in pauses_of(recipe)}
    assert PAUSE_REST in kinds, f"в неделе {week} есть отдых"
    assert PAUSE_JOG in kinds, f"в неделе {week} есть трусца"


def test_all_pauses_have_a_kind(plan):
    """Каждая пауза в шаблонах недель 7-24 — одного из трёх видов."""
    for phase, weeks in ((2, range(7, 13)), (3, range(13, 19)),
                         (4, range(19, 25))):
        for week in weeks:
            entry = plan.week(phase, week)
            assert entry is not None, f"нет недели {phase}:{week}"
            for recipe in entry.recipes:
                for segment in pauses_of(recipe):
                    assert segment.pause in (PAUSE_JOG, PAUSE_REST), (
                        f"в неделе {week} пауза без вида: {segment}"
                    )


def test_pause_kind_is_shown_in_work_spec(plan, paces, athlete):
    """В подписи работы пауза называется своим словом."""
    from app.domain.entities import Workout
    from app.domain.enums import Sport
    from app.domain.report import work_spec_of

    recipe = recipe_of(plan, 2, 9, "T")
    steps = steps_of(recipe, paces, athlete)
    workout = Workout(
        id="w1", request_id="r1", sport=Sport.RUN, kind="t",
        focus="Работа в пороговом темпе", steps=steps,
    )
    spec = work_spec_of(workout, with_rest=True)
    assert "отдых" in spec, f"в подписи нет отдыха: {spec}"


def test_i69_jog_pace_is_slower_than_easy_run(paces, athlete):
    """I69: темп трусцы — восстановление, а не лёгкий бег.

    Источника, который бы называл темп трусцы, нет: в легенде книги «бег
    трусцой» — это «восстановление, лёгкий темп», отдельного темпа там
    нет. Поэтому темп задан правилом: трусца медленнее лёгкого бега на
    JOG_PACE_OFFSET_SEC (Кирилл, 12.12.2026: «6-6.20»).

    При VDOT 49 лёгкий бег — 5:35, трусца — 6:05.
    """
    pace_by_zone = paces.pace_by_zone(athlete.vdot)
    easy = easy_pace_sec(pace_by_zone)
    jog = jog_pace_sec(pace_by_zone)
    assert easy == 335.0, f"лёгкий бег {easy} с/км, а должно быть 335 (5:35)"
    assert jog == 365.0, f"трусца {jog} с/км, а должно быть 365 (6:05)"
    assert jog == easy + JOG_PACE_OFFSET_SEC
    assert jog > easy, "трусца не может быть быстрее лёгкого бега"


def test_i69_jog_step_shows_jog_pace(plan, paces, athlete):
    """I69: в шаге трусцы — темп трусцы, и длительность с ним сходится.

    «200 м @ 6:05» — это 73 секунды. Если длительность считать по
    табличному темпу E (5:23), шаг покажет 65 секунд и карточка будет врать.
    """
    recipe = recipe_of(plan, 2, 10, "R")
    steps = steps_of(recipe, paces, athlete)
    jogs = [
        s for s in steps
        if (s.focus_value or {}).get("pause") == PAUSE_JOG
    ]
    assert jogs, "в работе есть трусца"
    for step in jogs:
        assert (step.focus_value or {}).get("pace_min_per_km") == "6:05", (
            "у трусцы не тот темп"
        )
        expected = float(step.target_value) / 1000.0 * 365.0 / 60.0
        assert step.duration_min == pytest.approx(expected, abs=0.02), (
            "длительность трусцы не сходится с её темпом"
        )


def test_i69_easy_break_keeps_easy_pace(plan, paces, athlete):
    """I69: перебивка лёгким бегом остаётся лёгким бегом.

    Перебивка пороговой работы (2-4 мин) — это лёгкий бег, а не трусца:
    темп у неё лёгкий, 5:35.
    """
    recipe = recipe_of(plan, 2, 11, "T")
    steps = steps_of(recipe, paces, athlete)
    breaks = [
        s for s in steps
        if s.role is StepRole.REST
        and (s.focus_value or {}).get("pause") is None
        and (s.focus_value or {}).get("zone")
    ]
    assert breaks, "в пороговой работе есть перебивка"
    for step in breaks:
        assert (step.focus_value or {}).get("pace_min_per_km") == "5:35"


def test_jog_step_carries_pause_kind(plan, paces, athlete):
    """Шаг трусцы несёт вид паузы — по нему считают и показывают."""
    recipe = recipe_of(plan, 2, 9, "R")
    steps = steps_of(recipe, paces, athlete)
    jogs = [
        s for s in steps
        if (s.focus_value or {}).get("pause") == PAUSE_JOG
    ]
    assert jogs, "в работе есть трусца"
    for step in jogs:
        assert (step.focus_value or {}).get("pause_label") == "трусца"
        assert step.role is StepRole.REST, "трусца — это пауза"
