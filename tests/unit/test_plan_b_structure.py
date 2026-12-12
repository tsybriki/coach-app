"""План Б (фаза IV) и отбор качественных работ недели.

ТЗ Кирилла (12.12.2026):

- база 24-недельного плана переписана по Табл. 19.1; фаза IV — План Б:
  две качественные работы в неделю, и обе составные (в одной сессии идёт
  и пороговая, и интервальная, и повторная работа);
- в неделе программы бывает три качественные работы (T1, T2, T3), а
  мест в неделе спортсмена может не хватать: берутся первые по
  приоритету, и T1 не пропадает молча;
- работа, заданная временем, остаётся временем: «20 мин в П-темпе
  (= 6400 м)» — это двадцать минут по темпу атлета, а не дистанция
  книги для элитного бегуна;
- предел объёма сокращает повторы, а не выкидывает тренировку.

Правила живут в справочнике (`reference/daniels/training_plan_19_1.txt`
→ `tools/parse_daniels_plan.py` → JSON → `app/domain/methodology.py`).
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from app.adapters.daniels import load_paces, load_plan
from app.domain.entities import Athlete, LoadModel, Slot
from app.domain.enums import Sport
from app.domain.methodology import (
    ZONE_INTERVAL,
    ZONE_REPETITION,
    ZONE_THRESHOLD,
)
from app.services.week_planner import (
    WeeklyTarget,
    WeekPlanInput,
    WeekPlanner,
)

REPO = Path(__file__).resolve().parent.parent.parent
REFERENCE = REPO / "reference" / "daniels"

HR_ZONES = {
    "Z1": (100, 118), "Z2": (118, 135), "Z3": (136, 150), "Z4": (150, 160),
    "Z5": (160, 168), "Z6": (169, 172), "Z7": (173, 182),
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

WEEK_KM = 57.0
WEEK_MIN = 329


@pytest.fixture(scope="module")
def paces():
    return load_paces(REFERENCE)


@pytest.fixture(scope="module")
def plan():
    return load_plan(REFERENCE)


@pytest.fixture
def athlete() -> Athlete:
    return Athlete(
        vdot=49.0, hr_zones=HR_ZONES, hr_max=182, rhr=54, lth=164,
        runs_per_week=6, quality_per_week=2,
    )


def make_planner(athlete: Athlete, paces, plan) -> WeekPlanner:
    return WeekPlanner(
        templates={},
        load_model=LoadModel(adaptation_rate={"run": 1.0}),
        athlete=athlete,
        paces=paces,
        plan=plan,
    )


def _week(planner: WeekPlanner, phase: int, week: int):
    return planner.build_from(WeekPlanInput(
        season_week=week,
        week_start=date(2026, 12, 6),
        week_end=date(2026, 12, 12),
        targets=[WeeklyTarget(sport=Sport.RUN, duration_min=WEEK_MIN,
                              focus="неделя")],
        slots=SLOTS,
        phase=phase,
        week=week,
        run_km=WEEK_KM,
    ))


def _zones(workout) -> set[str]:
    return {
        str((s.focus_value or {}).get("daniels_zone"))
        for s in workout.steps
        if (s.focus_value or {}).get("daniels_zone")
    }


# ------------------------------------------------------------------ План Б


def test_plan_b_weeks_have_two_quality_works(plan):
    """Недели 19–23 Плана Б: две качественные работы."""
    for week in range(19, 24):
        entry = plan.week(4, week)
        assert entry is not None, f"нет недели {week} фазы IV"
        quality = [r for r in entry.recipes if r.kind in ("R", "T", "I")]
        assert len(quality) == 2, (
            f"в неделе {week} {len(quality)} качественных работ, а нужно две"
        )


def test_plan_b_last_week_is_race(plan):
    """Неделя 24: одна работа и целевое соревнование."""
    entry = plan.week(4, 24)
    assert entry is not None
    quality = [r for r in entry.recipes if r.kind in ("R", "T", "I")]
    assert len(quality) == 1, "в последней неделе одна работа"
    assert any(r.kind == "RACE" for r in entry.recipes), (
        "в последней неделе — целевое соревнование"
    )


def test_plan_b_work_is_one_combined_session(plan):
    """Работа Плана Б — одна сессия: порог, интервалы и повторы вместе."""
    entry = plan.week(4, 19)
    assert entry is not None
    first = [r for r in entry.recipes if r.kind == "T"][0]
    zones = {s.zone for recipe_set in first.sets for s in recipe_set.segments}
    zones |= {s.zone for s in first.flat}
    assert ZONE_THRESHOLD in zones, "в работе есть пороговый темп"
    assert ZONE_INTERVAL in zones, "в работе есть интервальный темп"
    assert ZONE_REPETITION in zones, "в работе есть повторный темп"


# ------------------------------------------------------------------ отбор работ


def test_i62_quality_work_is_taken_by_priority_t1_first(athlete, paces, plan):
    """I62: качественные работы — по приоритету T1 → T2 → T3.

    В неделе 9 программы три работы: пирамида в повторном темпе (T1),
    порог (T2), интервалы (T3). Мест в неделе спортсмена — два: берутся
    T1 и T2, а не T2 и T3 за счёт потери T1.
    """
    planner = make_planner(athlete, paces, plan)
    week = _week(planner, 2, 9)
    quality = [w for w in week.workouts if w.kind in ("r", "t", "i")]
    assert len(quality) == 2, f"в неделе {len(quality)} качественных работ"
    assert quality[0].kind == "r", "первая работа недели — повторный темп"
    assert quality[1].kind == "t", "вторая — пороговый темп"


def test_i62_without_limit_all_works_are_taken(athlete, paces, plan):
    """I62: без ограничения в профиле берутся все работы недели."""
    planner = make_planner(replace(athlete, quality_per_week=0), paces, plan)
    week = _week(planner, 2, 9)
    quality = [w for w in week.workouts if w.kind in ("r", "t", "i")]
    assert len(quality) == 3, "в неделе программы три качественные работы"


def test_i63_cap_cuts_reps_and_keeps_the_workout(athlete, paces, plan):
    """I63: предел сокращает повторы, а не выкидывает тренировку.

    Серия недели 10 — «200 м Пв + 200 м Л + 200 м Пв + 400 м Л + 800 м
    Пв + 400 м Л». Предел объёма в повторном темпе срезает число серий, но
    сама серия остаётся целой: все её куски на месте.
    """
    planner = make_planner(athlete, paces, plan)
    week = _week(planner, 2, 10)
    repeats = [w for w in week.workouts if w.kind == "r"]
    assert repeats, "работа в повторном темпе есть в неделе"
    workout = repeats[0]
    work = [s for s in workout.steps if s.role.value == "work"]
    distances = [float(s.target_value) for s in work]
    assert 800.0 in distances, "в серии есть кусок 800 м"
    assert distances[:3] == [200.0, 200.0, 800.0], (
        f"серия обрезана: {distances}"
    )
    # Предел соблюдён: объём в повторном темпе не больше 5 % недели.
    total = sum(distances)
    assert total <= WEEK_KM * 1000 * 0.05 + 1, f"повторного темпа {total} м"


def test_i63_cap_keeps_all_parts_of_a_composite_series(athlete, paces, plan):
    """I63: сокращаются повторы, а не куски серии.

    Пирамида недели 9: 4 × 200 м, 2 × 400 м, 800 м, 2 × 400 м, 4 × 200 м —
    пять групп одной серии. Предел объёма уменьшает число повторов, но все
    пять групп остаются: выкинуть голову пирамиды — значит выкинуть часть
    тренировки.
    """
    planner = make_planner(athlete, paces, plan)
    week = _week(planner, 2, 9)
    repeats = [w for w in week.workouts if w.kind == "r"]
    assert repeats, "работа в повторном темпе есть в неделе"
    first_round = [
        float(s.target_value) for s in repeats[0].steps
        if s.role.value == "work" and (s.round or 1) == 1
    ]
    assert first_round == [200.0, 400.0, 800.0, 400.0, 200.0], (
        f"пирамида обрезана: {first_round}"
    )


# ------------------------------------------------------------------ пределы зон


def test_i66_threshold_cap_is_share_of_week_time(athlete, paces, plan):
    """I66: предел порогового темпа — доля времени недели, а не километраж.

    План Б (неделя 19): «2 × (3200 м П-темпа + 2 мин отдыха)» — это
    6400 м, и по километрам недели предел 10 % равен 5700 м: работа была
    бы срезана до одного повтора, и План Б перестал бы быть Планом Б. По
    времени 2 × 3200 м при П-темпе 4:20/км — это 25 минут, а предел 10 %
    недельных 329 минут — 33 минуты: работа остаётся в книжном виде.
    """
    from app.domain.report import work_spec_of

    planner = make_planner(athlete, paces, plan)
    week = _week(planner, 4, 19)
    threshold = [w for w in week.workouts if w.kind == "t"]
    assert threshold, "пороговая работа есть в неделе"
    spec = work_spec_of(threshold[0])
    assert spec.startswith("2×3200 м П"), (
        f"пороговый блок Плана Б срезан: {spec}"
    )


# ------------------------------------------------------------------ запись «~»

def test_i65_equivalent_record_takes_first_form(plan):
    """I65: «~» — эквивалент, и задаёт первая форма.

    «20 мин в П-темпе (= 6400 м)» — это двадцать минут по П-темпу, а 6400 м
    — пересчёт книги для элитного бегуна. По дистанции книги объём
    завышается на треть.
    """
    entry = plan.week(2, 12)
    assert entry is not None
    blocks = [r for r in entry.recipes if r.kind == "T"]
    assert len(blocks) == 2, "у недели 12 две записи пороговой работы"
    minutes_blocks = blocks[1]
    first = minutes_blocks.sets[0].segments[0] if minutes_blocks.sets \
        else minutes_blocks.flat[0]
    assert first.minutes == 20.0, "в записи двадцать минут П-темпа"
    assert first.distance_m is None, "дистанция книги не подставляется"


def test_set_name_shows_actual_reps(athlete, paces, plan):
    """Название набора — с настоящим числом повторов.

    Предел объёма уменьшил книжные четыре серии недели 10 до двух, и
    название «4×(200м Пв + 200м Л + …)» над двумя кругами вводило бы в
    заблуждение: название обязано меняться вместе с числом повторов.
    """
    planner = make_planner(athlete, paces, plan)
    week = _week(planner, 2, 10)
    repeats = [w for w in week.workouts if w.kind == "r"]
    assert repeats, "работа в повторном темпе есть в неделе"
    groups = {s.group for s in repeats[0].steps if s.group}
    assert groups, "у набора есть название"
    for group in groups:
        assert not group.startswith("4×"), (
            f"название набора устарело: {group}"
        )
        assert group.startswith("2×"), f"название набора: {group}"
