"""Качественная работа: разминка, заминка и отдых между повторами.

ТЗ Кирилла (29.11.2026): в плане недели 9 у интервалов и порога не
было разминки и заминки. «Разминка от 3 до 5, заминка 1». Исправить,
чтобы с этим не ошибаться больше.

Правила:

1. **Разминка 3 км и заминка 1 км — у любой работы, кроме E и L.**
   Лёгкий и длинный бег — сами по себе лёгкая работа, разминка им
   не нужна. Всё остальное (порог, интервалы, повторный темп, бег с
   ускорением) — работа: перед ней разминка, после заминка.

   В справочнике Дэниэлса разминка и заминка были прописаны только у
   недели 7 — единственной, которую переписывали вручную. У остальных
   23 недель стояли нули, и качественные работы шли без них.

2. **Отдых — между повторами, а не один раз в конце.**
   По оригиналу Дэниэлса: «3 х (3200 м в П-темпе + 2 мин отдыха)» —
   отдых внутри каждого круга. Парсер выносил «+ 2 мин отдыха» в конец
   тренировки, и отдых стоял один раз после всех повторов.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.adapters.daniels import load_paces, load_plan
from app.domain.entities import Athlete, LoadModel, Slot
from app.domain.enums import StepRole
from app.domain.methodology import build_steps
from app.services.week_planner import WeekPlanner

REPO = Path(__file__).resolve().parent.parent.parent
REFERENCE = REPO / "reference" / "daniels"

HR_ZONES = {
    "Z1": (100, 118),
    "Z2": (118, 135),
    "Z3": (136, 150),
    "Z4": (150, 160),
    "Z5": (160, 168),
    "Z6": (169, 172),
    "Z7": (173, 182),
}

SLOTS = [
    Slot(id="mon", day=1, start="18:45", end="20:15", capacity_min=90),
    Slot(id="tue", day=2, start="18:30", end="19:45", capacity_min=75),
    Slot(id="wed", day=3, start="17:00", end="19:00", capacity_min=120),
    Slot(id="thu", day=4, start="10:30", end="11:15", capacity_min=45),
    Slot(id="fri", day=5, start="18:00", end="19:00", capacity_min=60),
    Slot(id="sat", day=6, start="10:00", end="11:00", capacity_min=60),
    Slot(id="sun", day=0, start="11:00", end="13:00", capacity_min=120),
]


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


def make_planner(athlete: Athlete, paces, plan) -> WeekPlanner:
    return WeekPlanner(
        templates={},
        load_model=LoadModel(adaptation_rate={"run": 1.0}),
        athlete=athlete,
        paces=paces,
        plan=plan,
    )


def pace_by_zone(paces, athlete):
    return paces.pace_by_zone(athlete.vdot)


def recipe_of(plan, phase: int, week: int, kind: str):
    """Рецепт недели программы по виду работы."""
    entry = plan.week(phase, week)
    assert entry is not None, f"нет недели {phase}:{week}"
    for recipe in entry.recipes:
        if recipe.kind == kind:
            return recipe
    raise AssertionError(f"в неделе {phase}:{week} нет работы {kind}")


def steps_of(recipe, paces, athlete):
    return build_steps(recipe, pace_by_zone(paces, athlete), athlete)


# ------------------------------------------------------------------ разминка


def test_quality_work_has_warmup(plan, paces, athlete):
    """Пороговая работа начинается с разминки."""
    recipe = recipe_of(plan, 2, 9, "T")
    steps = steps_of(recipe, paces, athlete)

    warmups = [s for s in steps if s.role is StepRole.WARMUP]
    assert warmups, "у пороговой работы нет разминки"
    assert warmups[0].target_value == 3000.0, "разминка не 3 км"


def test_quality_work_has_cooldown(plan, paces, athlete):
    """Пороговая работа заканчивается заминкой."""
    recipe = recipe_of(plan, 2, 9, "T")
    steps = steps_of(recipe, paces, athlete)

    cooldowns = [s for s in steps if s.role is StepRole.COOLDOWN]
    assert cooldowns, "у пороговой работы нет заминки"
    assert cooldowns[0].target_value == 1000.0, "заминка не 1 км"


def test_interval_work_has_warmup_and_cooldown(plan, paces, athlete):
    """Интервальная работа — тоже: разминка и заминка."""
    recipe = recipe_of(plan, 2, 9, "I")
    steps = steps_of(recipe, paces, athlete)

    assert any(s.role is StepRole.WARMUP for s in steps), "нет разминки"
    assert any(s.role is StepRole.COOLDOWN for s in steps), "нет заминки"


def test_warmup_comes_before_work(plan, paces, athlete):
    """Разминка — до работы, а не после."""
    recipe = recipe_of(plan, 2, 9, "T")
    steps = steps_of(recipe, paces, athlete)

    roles = [s.role for s in steps]
    assert roles[0] is StepRole.WARMUP, "первым шагом должна быть разминка"
    assert roles[-1] is StepRole.COOLDOWN, "последним шагом должна быть заминка"


def test_warmup_and_cooldown_are_easy(plan, paces, athlete):
    """Разминка и заминка — в лёгкой зоне."""
    recipe = recipe_of(plan, 2, 9, "T")
    steps = steps_of(recipe, paces, athlete)

    for step in steps:
        if step.role in (StepRole.WARMUP, StepRole.COOLDOWN):
            zone = (step.focus_value or {}).get("zone")
            assert zone == "Z2", "разминка и заминка — в лёгкой зоне"


def test_easy_run_has_no_warmup(plan, paces, athlete):
    """Лёгкий бег — не качественная работа: разминки у него нет."""
    # Неделя 1:4 — в ней есть лёгкий бег и длинный бег.
    recipe = recipe_of(plan, 1, 4, "FILL")
    steps = steps_of(recipe, paces, athlete)

    assert not [s for s in steps if s.role is StepRole.WARMUP], \
        "у лёгкого бега не должно быть разминки"
    assert not [s for s in steps if s.role is StepRole.COOLDOWN], \
        "у лёгкого бега не должно быть заминки"


def test_long_run_has_no_warmup(plan, paces, athlete):
    """Длинный бег — тоже лёгкая работа."""
    recipe = recipe_of(plan, 1, 4, "LONG")
    steps = steps_of(recipe, paces, athlete)

    assert not [s for s in steps if s.role is StepRole.WARMUP], \
        "у длинного бега не должно быть разминки"


def test_every_quality_week_of_the_program_has_warmup(plan, paces, athlete):
    """Правило держится на всех неделях программы, а не только на девятой.

    Разминка была прописана в справочнике только у недели 7 — остальные
    23 недели шли без неё. Проверяем все: дефект был не в одной неделе.
    """
    without = []
    for entry in plan.weeks:
        for recipe in entry.recipes:
            if recipe.kind in ("FILL", "LONG", "RACE"):
                continue
            steps = steps_of(recipe, paces, athlete)
            if not any(s.role is StepRole.WARMUP for s in steps):
                without.append(f"{entry.phase}:{entry.week}/{recipe.kind}")

    assert not without, (
        "качественная работа без разминки: " + ", ".join(without)
    )


def test_every_quality_week_of_the_program_has_cooldown(plan, paces,
                                                        athlete):
    """То же для заминки."""
    without = []
    for entry in plan.weeks:
        for recipe in entry.recipes:
            if recipe.kind in ("FILL", "LONG", "RACE"):
                continue
            steps = steps_of(recipe, paces, athlete)
            if not any(s.role is StepRole.COOLDOWN for s in steps):
                without.append(f"{entry.phase}:{entry.week}/{recipe.kind}")

    assert not without, (
        "качественная работа без заминки: " + ", ".join(without)
    )


# ------------------------------------------------------------------ отдых


def test_rest_is_between_reps_not_after(plan, paces, athlete):
    """Отдых — между повторами, а не один раз в конце.

    По оригиналу Дэниэлса: «3 х (3200 м в П-темпе + 2 мин отдыха)» —
    отдых внутри каждого круга.
    """
    recipe = recipe_of(plan, 2, 9, "T")
    steps = steps_of(recipe, paces, athlete)

    roles = [s.role for s in steps]
    works = [i for i, role in enumerate(roles) if role is StepRole.WORK]
    rests = [i for i, role in enumerate(roles) if role is StepRole.REST]

    assert len(works) == 3, f"ожидалось 3 повтора, получилось {len(works)}"
    assert len(rests) == 3, (
        f"отдых должен быть в каждом круге (3), получилось {len(rests)}"
    )
    # Отдых идёт после каждой работы, кроме последней.
    for work_index, rest_index in zip(works, rests, strict=False):
        assert rest_index > work_index, "отдых должен идти после работы"


def test_rest_between_reps_has_its_own_step(plan, paces, athlete):
    """Отдых — отдельный шаг с понятным объёмом."""
    recipe = recipe_of(plan, 2, 9, "T")
    steps = steps_of(recipe, paces, athlete)

    rests = [s for s in steps if s.role is StepRole.REST]
    assert rests, "отдыха нет"
    # 2 минуты отдыха — это время, а не расстояние.
    assert rests[0].target_type.value == "time", \
        "отдых задан временем, а не расстоянием"
    assert rests[0].target_value == 2.0, "отдых не 2 минуты"


def test_interval_rest_between_reps(plan, paces, athlete):
    """У интервалов отдых тоже внутри круга."""
    recipe = recipe_of(plan, 2, 9, "I")
    steps = steps_of(recipe, paces, athlete)

    roles = [s.role for s in steps]
    works = [i for i, role in enumerate(roles) if role is StepRole.WORK]
    rests = [i for i, role in enumerate(roles) if role is StepRole.REST]

    assert len(works) >= 5, "интервалов должно быть не меньше пяти"
    assert len(rests) >= 5, (
        f"отдых должен быть в каждом круге, получилось {len(rests)}"
    )


def test_rest_is_in_easy_zone(plan, paces, athlete):
    """Отдых и трусца — не в рабочей зоне.

    Трусца — это бег, и она идёт в лёгкой зоне; отдых без бега — не бег
    вовсе, у него нет ни зоны, ни пульса: стоя.
    """
    recipe = recipe_of(plan, 2, 9, "T")
    steps = steps_of(recipe, paces, athlete)

    rests = [s for s in steps if s.role is StepRole.REST]
    assert rests, "в работе есть пауза"
    for step in rests:
        focus_value = step.focus_value or {}
        if focus_value.get("pause") == "rest":
            assert focus_value.get("zone") is None, (
                "у отдыха без бега нет зоны пульса"
            )
            assert "hr_target" not in focus_value, (
                "у отдыха без бега нет пульса"
            )
        else:
            zone = focus_value.get("zone")
            assert zone == "Z2", "трусца — в лёгкой зоне"


# ------------------------------------------------------------------ инвариант


def test_i56_quality_work_has_warmup_cooldown_and_rest_between_reps(
    plan, paces, athlete
):
    """I56: у качественной работы есть разминка, заминка и отдых между
    повторами.

    Три вещи в одном правиле, потому что они и в одной беде: качественная
    работа без разминки и заминки, и отдых, стоящий один раз в конце
    вместо отдыха между повторами.

    Проверяется на **всех** неделях программы: разминка была прописана
    в справочнике только у недели 7, и остальные 23 шли без неё.
    """
    problems: list[str] = []

    for entry in plan.weeks:
        for recipe in entry.recipes:
            if recipe.kind in ("FILL", "LONG", "RACE", "STRIDE"):
                continue
            steps = steps_of(recipe, paces, athlete)
            roles = [s.role for s in steps]

            if StepRole.WARMUP not in roles:
                problems.append(f"{entry.phase}:{entry.week}/{recipe.kind} "
                                f"— нет разминки")
            if StepRole.COOLDOWN not in roles:
                problems.append(f"{entry.phase}:{entry.week}/{recipe.kind} "
                                f"— нет заминки")

            works = roles.count(StepRole.WORK)
            rests = roles.count(StepRole.REST)
            if rests < works - 1:
                problems.append(
                    f"{entry.phase}:{entry.week}/{recipe.kind} — "
                    f"отдыха {rests}, а работ {works}: отдых не между "
                    f"повторами"
                )

    assert not problems, "; ".join(problems)
