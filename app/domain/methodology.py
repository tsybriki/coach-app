"""Правила методологии: рецепты тренировок, темпы, программа недель.

Правила — данные. Они приходят через порт `MethodologyRepo`; домен знает их
язык, но не знает, откуда они взялись и в каком файле лежат.

Язык правил:

- **Зона** — интенсивность методики: `E` (лёгкий), `M` (марафонский),
  `T` (пороговый), `I` (интервальный), `R` (повторный). Это интенсивность
  правила, а не зона пульса атлета: пульс — свойство спортсмена, зона
  правила — нет.
- **Рецепт** — одна тренировка: наборы с повторами либо плоский список кусков.
- **Ограничение недели** (`ZoneCap`) — сколько километров недели можно бежать
  в зоне: доля недельного километража и, у части зон, потолок в километрах
  («8 % недельного километража или 10 км — что меньше»).
- **Программа** (`MethodPlan`) — недели программы по фазам плюс правило
  «сколько недель в какой фазе, если до старта N недель» (`WeekSchedule`).

Производные (темпы, длительности шагов, объём недели) не хранятся — считаются.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.domain.entities import Athlete, Step
from app.domain.enums import FocusType, Sport, StepRole, TargetType

ZONE_EASY = "E"
ZONE_MARATHON = "M"
ZONE_THRESHOLD = "T"
ZONE_INTERVAL = "I"
ZONE_REPETITION = "R"

# Виды пауз внутри работы. Пауза — это не зона пульса: зона у неё одна
# (лёгкая), а вид отвечает за то, считается ли пауза бегом.
PAUSE_JOG = "jog"      # восстановительная трусца — бег на месте
PAUSE_REST = "rest"    # отдых без бега: стоя или шагом

# Как пауза выглядит на экране и в отчёте. «Трусца» — не зона пульса:
# это про вид бега, а не про темп.
PAUSE_LABELS = {
    PAUSE_JOG: "трусца",
    PAUSE_REST: "отдых",
}

# Темп лёгкого бега — «E» текущей формы плюс 12 секунд на километр.
#
# Не «E» из таблицы Дэниэлса: «E» — это верх лёгкой зоны. Бег в нём
# на длинной дистанции держит HR у верхней границы Z2 и перестаёт быть
# лёгким, а «лёгкий бег» в этой зоне и есть основа недели. Середина
# лёгкой зоны — на 12 секунд медленнее «E».
#
# **Смещение, а не константа.** При форме VDOT 48 это 328 + 12 = 340
# (5:40) — так и было. Но зашитое число перестаёт соответствовать
# спортсмену, когда форма меняется: лёгкий бег остался бы на прежнем
# темпе, план разошёлся бы с формой, а карточка профиля показывала бы
# одно, а план — другое. Поэтому темп считается от зоны «E» текущей
# формы: при VDOT 49 это 323 + 12 = 335 (5:35).
#
# Правило одно на все места, где встречается лёгкий бег: восстановление
# между отрезками, основная часть пробежки, длинный бег. Темпы для
# отрезков и тестов не трогаем: там темп и есть содержание работы.
EASY_PACE_OFFSET_SEC = 12.0

# Трусца — восстановление, а не лёгкий бег.
#
# **Источника, который бы называл темп трусцы, нет.** В легенде книги
# (OCR-текст, reference/daniels/raw_training_plan_19_1.txt) «бег трусцой»
# — это «восстановление, лёгкий темп»: отдельного темпа там нет, в
# таблице заданы только дистанции и время. Поэтому темп трусцы задан
# правилом, а не выдуманным числом: трусца медленнее лёгкого бега на
# JOG_PACE_OFFSET_SEC (Кирилл, 12.12.2026: «6-6.20» при лёгком 5:35 —
# это +30 секунд на километр).
#
# Правило одно на все места, где встречается трусца: между повторами,
# в перебивках интервальной работы, в составных работах Плана Б.
JOG_PACE_OFFSET_SEC = 30.0


def easy_pace_sec(pace_by_zone: dict[str, float]) -> float | None:
    """Темп лёгкого бега: «E» текущей формы плюс 12 секунд.

    Без справочника или без зоны «E» — темпа нет: это «не задано», а не
    выдуманное число.
    """
    easy = pace_by_zone.get(ZONE_EASY)
    if easy is None:
        return None
    return easy + EASY_PACE_OFFSET_SEC


def jog_pace_sec(pace_by_zone: dict[str, float]) -> float | None:
    """Темп трусцы: лёгкий бег плюс запас на восстановление."""
    easy = easy_pace_sec(pace_by_zone)
    if easy is None:
        return None
    return easy + JOG_PACE_OFFSET_SEC


def segment_pace_sec(segment: RecipeSegment,
                     pace_by_zone: dict[str, float]) -> float | None:
    """Темп куска работы.

    У трусцы свой темп (восстановление), у лёгкого бега — лёгкий, у
    остальных зон — темп зоны. Темп и дистанция куска должны
    сходиться: «200 м @ 6:05» — это 73 секунды, а не 65 по табличному «E».
    """
    if segment.pause == PAUSE_JOG:
        return (jog_pace_sec(pace_by_zone)
                or EASY_PACE_SEC_PER_KM + JOG_PACE_OFFSET_SEC)
    if segment.zone == ZONE_EASY:
        return easy_pace_sec(pace_by_zone) or EASY_PACE_SEC_PER_KM
    return pace_by_zone.get(segment.zone)


# Значения по форме VDOT 48 — для мест, где форма ещё не подставлена.
# Постоянные используются только как справочные: план и карточка
# профиля считают темп от текущей формы (см. `easy_pace_sec`).
EASY_PACE_SEC_PER_KM = 340.0

# Разминка и заминка качественной работы — километрами, в лёгком темпе.
#
# Правило Дэниэлса: «Перед каждой работой — разминка минимум 3 км,
# после — заминка минимум 1 км». Работа — всё, кроме лёгкого и
# длинного бега: лёгкий бег сам по себе и есть разминка, а длинный
# бег — тоже лёгкая работа.
#
# В справочнике разминка и заминка были прописаны только у недели 7 —
# единственной, которую переписывали вручную. У остальных 23 недель
# стояли нули, и качественные работы шли без них (ТЗ Кирилла,
# 29.11.2026). Поэтому правило живёт здесь, в домене, а не в данных:
# забыть его в одной неделе больше нельзя.
QUALITY_WARMUP_KM = 3.0
QUALITY_COOLDOWN_KM = 1.0
EASY_PACE_MIN_PER_KM = "5:40"

ZONE_NAMES = {
    ZONE_EASY: "Л",
    ZONE_MARATHON: "М",
    ZONE_THRESHOLD: "П",
    ZONE_INTERVAL: "И",
    ZONE_REPETITION: "Пв",
}

ZONE_FULL = {
    ZONE_EASY: "лёгкий темп",
    ZONE_MARATHON: "марафонский темп",
    ZONE_THRESHOLD: "пороговый темп",
    ZONE_INTERVAL: "интервальный темпе",
    ZONE_REPETITION: "повторный темп",
}

# Диапазон пульса зоны правила, в % от HRmax атлета.
#
# Источник: Дэниэлс, главы 4-10: E 65-78 % HRmax, T 88-90 % HRmax,
# I 95-100 % HRmax. Марафонский темп — между E и T: по %VO2max 79-85 %,
# что по пульсу даёт 78-84 % HRmax. У повторного темпа пульсового
# соответствия нет: он быстрее максимума пульса, поэтому работа в нём
# задаётся темпом, а не пульсом.
ZONE_HR_PCT = {
    ZONE_EASY: (65.0, 78.0),
    ZONE_MARATHON: (78.0, 84.0),
    ZONE_THRESHOLD: (88.0, 90.0),
    ZONE_INTERVAL: (95.0, 100.0),
}

# Зона правила → зона пульса атлета. По мосту зон Дэниэлса: E → Z1-Z2,
# M → Z3-Z4, T → Z5, I → Z7. У повторного темпа зоны атлета нет.
ZONE_ATHLETE_ZONE = {
    ZONE_EASY: "Z2",
    ZONE_MARATHON: "Z3",
    ZONE_THRESHOLD: "Z5",
    ZONE_INTERVAL: "Z7",
}


# ------------------------------------------------------------------ типы правил


@dataclass(frozen=True)
class PaceRow:
    """Строка таблицы темпов: VDOT → темпы зон, сек/км."""

    vdot: int
    paces_sec_per_km: dict[str, float]


@dataclass(frozen=True)
class DanielsPaces:
    """Таблица темпов Дэниэлса: VDOT → темпы зон.

    Справочник, а не профиль: меняется только при смене издания.
    """

    rows: tuple[PaceRow, ...] = ()

    def pace_sec_per_km(self, zone: str, vdot: float) -> float | None:
        """Темп зоны для VDOT. Между строками — интерполяция, не округление вниз.

        Округление вниз делает атлета быстрее, чем он есть.

        Интерполяция идёт по непрерывным величинам, а печатные значения
        округлены: между VDOT 48 и 49 темп может совпасть. Поэтому при
        точном попадании в строку берётся её значение, а при дробном VDOT —
        линейная интерполяция между строками, и уже она округляется до
        целой секунды (темпы в книге — целые секунды на километр).
        """
        if not self.rows:
            return None
        exact = next((r for r in self.rows if r.vdot == int(vdot)), None)
        if exact is not None and float(vdot) == int(vdot):
            return exact.paces_sec_per_km.get(zone)
        lower = next((r for r in self.rows if r.vdot <= vdot), None)
        higher = next((r for r in self.rows if r.vdot > vdot), None)
        if lower is None:
            return self.rows[0].paces_sec_per_km.get(zone)
        if higher is None or higher.vdot == lower.vdot:
            return lower.paces_sec_per_km.get(zone)
        fraction = (vdot - lower.vdot) / (higher.vdot - lower.vdot)
        low_pace = lower.paces_sec_per_km.get(zone)
        high_pace = higher.paces_sec_per_km.get(zone)
        if low_pace is None or high_pace is None:
            return low_pace if low_pace is not None else high_pace
        return low_pace + (high_pace - low_pace) * fraction

    def pace_by_zone(self, vdot: float) -> dict[str, float]:
        """Все зоны для VDOT — то, что нужно планировщику."""
        paces: dict[str, float] = {}
        for zone in ZONE_NAMES:
            value = self.pace_sec_per_km(zone, vdot)
            if value is not None:
                paces[zone] = value
        return paces


@dataclass(frozen=True)
class RecipeSegment:
    """Кусок работы в одной зоне: объём или время.

    `alternatives` — равнозначные способы задать тот же кусок («3 мин в
    И-темпе или 800 м в И-темпе»). Берётся первый.

    `pace_offset_sec` — смещение темпа зоны в секундах на километр. Нужно для
    прогрессии: «бег с ускорением — темп растёт на 5 с на 400 м». Само
    смещение хранится в правилах, а не в домене: правило говорит «5 с на
    400 м», перевод в секунды на километр — дело движка.

    `pause` — вид паузы (`jog` — трусца, `rest` — отдых без бега). Зона у
    паузы всегда лёгкая, а вид решает, считается ли пауза бегом: трусца —
    да и по стадионной таблице, отдых — нет.
    """

    zone: str
    distance_m: float | None = None
    minutes: float | None = None
    seconds: float | None = None
    alternatives: tuple[RecipeSegment, ...] = ()
    pace_offset_sec: float = 0.0
    pause: str | None = None

    def label(self) -> str:
        """«200м Пв» / «2мин И» / «200м трусца»."""
        if self.distance_m:
            amount = f"{int(self.distance_m)}м"
        elif self.minutes:
            amount = f"{int(self.minutes)}мин"
        elif self.seconds:
            amount = f"{int(self.seconds)}с"
        else:
            amount = "?"
        if self.pause == PAUSE_JOG:
            return f"{amount} трусца"
        if self.pause == PAUSE_REST:
            return f"{amount} отдых"
        return f"{amount} {ZONE_NAMES.get(self.zone, self.zone)}"


@dataclass(frozen=True)
class RecipeSet:
    """Набор с повторами: сколько раз повторить последовательность сегментов."""

    reps_min: int
    reps_max: int
    segments: tuple[RecipeSegment, ...]
    label: str = ""


@dataclass(frozen=True)
class WorkoutRecipe:
    """Рецепт одной тренировки из правил методологии."""

    kind: str
    label: str
    sets: tuple[RecipeSet, ...] = ()
    flat: tuple[RecipeSegment, ...] = ()
    note: str = ""
    distance_m: float = 0.0
    pace_growth_sec_per_400m: float = 0.0
    final_zone: str = ""
    # Разминка перед работой и заминка после — километрами, в лёгком
    # темпе. Правило недели: «перед этом разминка минимум 3 км, в конце
    # заминка минимум 1 км».
    #
    # Они **вне** наборов работы: разминка — это шаг тренировки, а не
    # кусок серии, и в объём серии не входит.
    warmup_km: float = 0.0
    cooldown_km: float = 0.0
    # Число повторов считается по объёму недели, а не задано в
    # справочнике.
    #
    # Правило (Кирилл, 19.11.2026): «количество серий определяется так,
    # чтобы общий объём в повторном темпе был примерно 5 % недельного
    # километража или чуть больше». Серия в справочнике — это **вид**,
    # а сколько раз её повторить — следствие объёма недели.
    #
    # Для таких рецептов `sets[].reps_min` в справочнике — значение по
    # умолчанию; планировщик пересчитывает его под недельный километраж.
    reps_by_volume: bool = False

    @property
    def is_quality(self) -> bool:
        """Качественная работа — всё, кроме лёгкого бега и гонки.

        `STRIDE` — не качественная работа: это короткие быстрые отрезки
        **внутри** лёгкой пробежки («6-8 отрезков к четырём Л-забегам»),
        а не отдельная работа. Разминка и заминка у такой пробежки не
        нужны: она и есть лёгкая работа.
        """
        return self.kind not in ("FILL", "LONG", "RACE", "STRIDE")


@dataclass(frozen=True)
class ZoneCap:
    """Ограничение недели: сколько работы в зоне можно.

    `fraction_of_week` — доля недельного объёма. `ceiling_km` — потолок
    в километрах, если он есть («8 % недельного километража или 10 км — что
    меньше»). Потолок в 10 км — правило «I-темп: не больше 10 км», а не
    доля: без него атлет с большим объёмом набирал бы неограниченно много
    интервальной работы.

    **Основа доли** (`basis`): `distance` — доля недельного километража,
    `time` — доля недельного времени бега. Разные зоны считаются по
    разному: предел повторного темпа — доля километров, а предел
    порогового — доля времени, иначе «40 мин П-темпа» (это 16 %
    недельных километров) никогда бы не влезло в 10 % и работа
    выпадала из недели.
    """

    zone: str
    fraction_of_week: float
    ceiling_km: float | None = None
    # Допуск к пределу: во сколько раз предел может быть превышен.
    #
    # Правило программы — «не более 5 % недельного километража», а
    # рабочее правило (Кирилл, 19.11.2026) — «примерно 5 % или чуть
    # больше»: число серий подбирается под объём, и он может чуть
    # выйти за долю. Без допуска работа выбрасывалась целиком — а
    # выкинуть тренировку из-за 300 лишних метров хуже, чем выйти за
    # долю на 12 %.
    #
    # 1.0 — жёсткий предел, как в книге.
    tolerance: float = 1.0
    # Основа доли: «distance» (по умолчанию) или «time».
    basis: str = "distance"

    def limit_km(self, week_km: float) -> float:
        """Предел километров в зоне для недели заданного объёма.

        С допуском: `fraction_of_week` — доля, `tolerance` — во сколько
        раз её можно превысить.
        """
        limit = week_km * self.fraction_of_week * self.tolerance
        if self.ceiling_km is not None:
            limit = min(limit, self.ceiling_km)
        return limit

    def limit_m(self, week_km: float, week_min: float = 0.0,
                pace_sec_per_km: float | None = None) -> float:
        """Предел объёма в зоне в метрах.

        По километрам недели — для зон, где предел задан расстоянием.
        По времени недели — для зон, где предел задан временем: доля
        минут переводится в метры по темпу зоны, иначе «10 % недельного
        времени» не с чем сравнивать.
        """
        if self.basis == "time":
            if week_min <= 0 or not pace_sec_per_km:
                return 0.0
            minutes = week_min * self.fraction_of_week * self.tolerance
            return minutes * 60.0 / pace_sec_per_km * 1000.0
        return self.limit_km(week_km) * 1000.0


@dataclass(frozen=True)
class PhaseShape:
    """Форма недели фазы: сколько тренировок и с какой структурой.

    Правило Дэниэлса для фазы I читается так: 7 тренировок в неделю в
    лёгкой зоне, к четырём из них (не к длинной) — короткие быстрые
    отрезки, к трём из семи — ОФП в конце.

    Это **форма**, а не содержание: сколько именно километражей — из
    макро-плана сезона, а форма задаёт правила сборки недели.
    """

    phase: int
    # Сколько пробежек в неделе (длинная входит в это число).
    runs_per_week: int = 0
    # Зона лёгкой пробежки.
    easy_zone: str = ZONE_EASY
    # С какой недели программы появляется длинный бег.
    long_from_week: int = 1
    # Отрезки: сколько пробежек недели с отрезками, сколько отрезков,
    # какой длины и с каким отдыхом, с какой недели программы появляются.
    stride_runs: int = 0
    stride_reps_min: int = 0
    stride_reps_max: int = 0
    stride_distance_m: int = 100
    stride_recovery_m: int = 100
    stride_zone: str = ZONE_REPETITION
    stride_from_week: int = 1
    # ОФП в конце пробежки: сколько тренировок недели и по сколько минут.
    ofp_runs: int = 0
    ofp_minutes: int = 0
    # Недельный километраж: ниже — не дотягиваем, выше — не превышаем.
    weekly_km_min: float = 0.0
    weekly_km_max: float = 0.0

    def has_long(self, program_week: int) -> bool:
        """Длинный бег в этой неделе программы есть."""
        return program_week >= self.long_from_week

    def has_strides(self, program_week: int) -> bool:
        """Отрезки в этой неделе программы есть."""
        return program_week >= self.stride_from_week

    def clamp_km(self, km: float) -> float:
        """Километраж недели — в границах формы."""
        if self.weekly_km_min and km < self.weekly_km_min:
            return self.weekly_km_min
        if self.weekly_km_max and km > self.weekly_km_max:
            return self.weekly_km_max
        return km


@dataclass(frozen=True)
class PhaseWeek:
    """Неделя программы: какие тренировки и какие ограничения."""

    phase: int
    week: int
    recipes: tuple[WorkoutRecipe, ...] = ()
    caps: tuple[ZoneCap, ...] = ()

    def cap_for(self, zone: str) -> ZoneCap | None:
        for cap in self.caps:
            if cap.zone == zone:
                return cap
        return None


@dataclass(frozen=True)
class WeekSchedule:
    """Распределение недель по фазам программы.

    `weeks` — сколько недель до старта. `phases` — какие недели
    **программы** попадают в каждую фазу при таком сроке.

    Недели перечислены явно, а не заданы количеством: при сжатии программы
    недели перетасовываются между фазами, и одна и та же неделя программы
    в разных сроках попадает в разные фазы. Считать «6 недель первой фазы»
    нельзя — это другая неделя программы.

    `plans` — из какой недели программы берётся план тренировки для
    каждой недели. Для обычных недели это сама неделя; для лишних —
    неделя с того края фазы, куда вставлена лишняя неделя (см.
    `MethodPlan.extra_plans`).
    """

    weeks: int
    phases: dict[int, tuple[int, ...]] = field(default_factory=dict)
    plans: dict[int, int] = field(default_factory=dict)

    def total(self) -> int:
        return sum(len(weeks) for weeks in self.phases.values())

    def weeks_for(self, phase: int) -> tuple[int, ...]:
        """Недели программы, попадающие в фазу."""
        return self.phases.get(phase, ())

    def plan_for(self, program_week: int) -> int:
        """Неделя программы, из которой берётся план тренировки."""
        return self.plans.get(program_week, program_week)

    def phase_of(self, program_week: int) -> int | None:
        """Фаза, в которую попадает неделя программы."""
        for phase, weeks in self.phases.items():
            if program_week in weeks:
                return phase
        return None


@dataclass(frozen=True)
class MethodPlan:
    """Программа тренировок целиком: недели, распределение по срокам."""

    weeks: tuple[PhaseWeek, ...] = ()
    schedules: tuple[WeekSchedule, ...] = ()
    base_schedule: WeekSchedule | None = None
    extra_phases: tuple[int, ...] = ()
    extra_plans: dict[int, tuple[int, ...]] = field(default_factory=dict)
    front_phases: tuple[int, ...] = ()
    program_weeks: dict[int, tuple[int, ...]] = field(default_factory=dict)
    # Форма недели по фазам: сколько тренировок и с какой структурой.
    phase_shapes: dict[int, PhaseShape] = field(default_factory=dict)

    def shape_for(self, phase: int) -> PhaseShape | None:
        """Форма фазы — по номеру фазы программы."""
        return self.phase_shapes.get(phase)

    def week(self, phase: int, week: int) -> PhaseWeek | None:
        for entry in self.weeks:
            if entry.phase == phase and entry.week == week:
                return entry
        return None

    def schedule_for(self, weeks_to_race: int) -> WeekSchedule | None:
        """Распределение недель по фазам для заданного срока до старта.

        Явное правило для этого срока — если оно есть. Иначе считается от
        базовой таблицы: короче — обрезка, длиннее — лишние недели по кругу
        через фазы `extra_phases`.
        """
        for schedule in self.schedules:
            if schedule.weeks == weeks_to_race:
                return schedule
        if self.base_schedule is None:
            return None
        return self._schedule_for_base(weeks_to_race)

    def _schedule_for_base(self, weeks_to_race: int) -> WeekSchedule:
        """Распределение от базовой таблицы для произвольного срока.

        Короче базы: недели программы сверх срока отпадают — неделя
        программы попадает в свою фазу, пока срок её не съел.

        Длиннее базы: фазы собираются из своих недель программы **подряд**
        (I — недели 1-6, II — 7-12, III — 13-18, IV — 19-24), а лишние
        недели программы (25, 26, …) идут по кругу через фазы
        `extra_phases`. Фаза I не растёт: это база, а не тренировка.

        Лишняя неделя встаёт в **конец** своей фазы, а в фазах из
        `front_phases` — в **начало**: фаза IV растёт вперёд, чтобы
        соревновательные недели программы (23, 24) не отодвигались от
        гонки. Например, при 29 неделях 5 лишних дают 2 в фазу II,
        2 в фазу III и 1 в фазу IV.

        План тренировки для лишней недели — с того края фазы, куда
        вставлена лишняя неделя, всегда **по кругу из двух недель края**
        (`extra_plans`). Отдельного правила для одной лишней недели нет:
        одна лишняя неделя фазы 2 берёт 11-ю, фазы 3 — 17-ю, фазы 4 — 19-ю.
        """
        base = self.base_schedule
        assert base is not None
        base_weeks = base.weeks

        if weeks_to_race <= base_weeks:
            phases = {
                phase: tuple(w for w in weeks if w <= weeks_to_race)
                for phase, weeks in base.phases.items()
            }
            return WeekSchedule(
                weeks=weeks_to_race,
                phases={p: w for p, w in phases.items() if w},
            )

        phases = {phase: tuple(weeks) for phase, weeks in base.phases.items()}
        # Фазы при длинном сроке собираются из своих недель программы
        # подряд: I — недели 1-6, II — 7-12, III — 13-18, IV — 19-24.
        # Базовая таблица (24 недели) — это перетасовка, и для длинного
        # срока она не годится: неделя 11 обязана быть одиннадцатой
        # неделей программы, а не «неделей фазы II».
        for phase, own in self.program_weeks.items():
            phases[phase] = tuple(own)

        plans: dict[int, int] = {}
        cycle = self.extra_phases or tuple(sorted(base.phases))
        # Лишние недели сначала раскладываются по фазам, потом встают на
        # своё место в фазе: в конец или (для фаз из `front_phases`) в
        # начало. Порядок лишних недель внутри фазы — по порядку их
        # появления, поэтому при нескольких лишних неделях фазы их планы
        # идут по кругу с начала.
        extras_by_phase: dict[int, list[int]] = {}
        for index, program_week in enumerate(
            range(base_weeks + 1, weeks_to_race + 1)
        ):
            phase = cycle[index % len(cycle)]
            extras_by_phase.setdefault(phase, []).append(program_week)

        for phase, extras in extras_by_phase.items():
            if phase in self.front_phases:
                phases[phase] = (*extras, *phases.get(phase, ()))
            else:
                phases[phase] = (*phases.get(phase, ()), *extras)

        # План лишней недели — с того края фазы, куда она вставлена.
        # Отдельного правила для одной лишней недели нет: план всегда
        # идёт по кругу из двух недель края (Кирилл), поэтому одна
        # лишняя неделя фазы 2 берёт 11-ю, фазы 3 — 17-ю, фазы 4 — 19-ю.
        for phase, extras in extras_by_phase.items():
            tail = self._tail_for(phase)
            for position, program_week in enumerate(extras):
                plans[program_week] = tail[position % len(tail)]
        return WeekSchedule(weeks=weeks_to_race, phases=phases, plans=plans)

    def _tail_for(self, phase: int) -> tuple[int, ...]:
        """Край фазы — источник планов для лишних недель.

        Фазы 2 и 3 растут в конец — их край это последние две недели
        фазы (11, 12 и 17, 18). Фаза 4 растёт в начало — её край это
        первые две недели фазы (19, 20).
        """
        tail = self.extra_plans.get(phase) or ()
        if tail:
            return tail
        # Запасной путь: недели фазы с края, куда вставлена лишняя неделя.
        weeks = self.base_schedule.phases.get(phase, ()) if self.base_schedule else ()
        if not weeks:
            return ()
        if phase in self.front_phases:
            return weeks[:2]
        return weeks[-2:]

    def program_week(self, weeks_to_race: int, offset: int) -> tuple[int, int] | None:
        """Неделя программы для недели сезона.

        `offset` — номер недели от начала плана с нуля. Фазы занимают
       timeline по порядку, и на каждую фазу отводится столько недель,
        сколько она содержит. Внутри фазы недели программы идут в том
        порядке, в каком перечислены в правиле.

        Возвращается (фаза, неделя программы). None — неделя за пределами
        программы (гонка, доведение).

        Важно: неделя программы определяется правилом распределения, а не
        порядковым номером недели сезона. При 24 неделях до старта первая
        неделя сезона — это неделя 1 программы, а седьмая — неделя 10
        программы (фаза II): недели программы перетасовываются между фазами.
        """
        schedule = self.schedule_for(weeks_to_race)
        if schedule is None:
            return None
        remaining = offset
        for phase in sorted(schedule.phases):
            weeks = schedule.weeks_for(phase)
            if remaining < len(weeks):
                return (phase, weeks[remaining])
            remaining -= len(weeks)
        return None

    def plan_week(self, weeks_to_race: int, offset: int) -> tuple[int, int, int] | None:
        """Фаза, неделя программы и неделя плана для недели сезона.

        Для обычной недели неделя плана равна неделе программы. Для лишней
        недели (срок больше базы) план берётся из хвоста своей фазы.
        """
        located = self.program_week(weeks_to_race, offset)
        if located is None:
            return None
        phase, program_week = located
        schedule = self.schedule_for(weeks_to_race)
        if schedule is None:
            return None
        return (phase, program_week, schedule.plan_for(program_week))


# ------------------------------------------------------------------ вычисления


def format_pace(sec_per_km: float) -> str:
    """Секунды на километр → «4:24»."""
    total = int(round(sec_per_km))
    minutes, seconds = divmod(total, 60)
    return f"{minutes}:{seconds:02d}"


def zone_hr_target(zone: str, athlete: Athlete) -> int | None:
    """Целевой пульс зоны правила — по HRmax атлета.

    None, если у зоны нет пульсового соответствия (повторный темп: он
    быстрее максимума пульса).
    """
    percent_range = ZONE_HR_PCT.get(zone)
    if percent_range is None or athlete.hr_max <= 0:
        return None
    middle = (percent_range[0] + percent_range[1]) / 2.0
    return int(round(athlete.hr_max * middle / 100.0))


def athlete_zone_for(zone: str, athlete: Athlete) -> str | None:
    """Зона пульса атлета для зоны правила.

    По середине пульсового диапазона зоны правила ищется зона атлета, в
    которую он попадает. Нет — None: тогда шаг задаётся темпом.
    """
    known = ZONE_ATHLETE_ZONE.get(zone)
    if known and known in athlete.hr_zones:
        return known
    target = zone_hr_target(zone, athlete)
    if target is None:
        return None
    for name, (low, high) in athlete.hr_zones.items():
        if low <= target <= high:
            return name
    return None


def segment_duration_min(segment: RecipeSegment,
                         pace_by_zone: dict[str, float]) -> float:
    """Длительность куска работы в минутах.

    Объём → по темпу куска (у трусцы он свой). Время — как есть.
    """
    if segment.minutes:
        return float(segment.minutes)
    if segment.seconds:
        return float(segment.seconds) / 60.0
    distance_m = segment.distance_m
    if not distance_m:
        return 0.0
    pace = segment_pace_sec(segment, pace_by_zone)
    if not pace:
        return 0.0
    return (distance_m / 1000.0) * pace / 60.0


def jog_distance_m(minutes: float) -> float:
    """Стадионная дистанция трусцы по времени.

    Трусца внутри работы — это бег на месте: сколько метров набежал за
    паузу, решает не темп, а время. Ориентир — стадион: полминуты — сто
    метров, минута-две — двести, три минуты — четыреста, четыре — шесть
    сотен (Кирилл, 12.12.2026). Вне таблицы — по 200 м на минуту, с
    округлением до сотни метров.
    """
    table = {0.5: 100.0, 1.0: 200.0, 2.0: 200.0, 3.0: 400.0, 4.0: 600.0}
    if minutes in table:
        return table[minutes]
    return round(minutes * 200.0 / 100.0) * 100.0


def segment_distance_m(segment: RecipeSegment,
                       pace_by_zone: dict[str, float]) -> float:
    """Сколько метров даёт кусок работы.

    Куски бывают двух видов: заданные расстоянием (200 м) и заданные
    временем (2 мин в интервальном темпе). Вторые переводятся в метры
    по темпу своей зоны — иначе объём зоны считается неполным, а
    ограничение «интервального — не больше 8 % недели» остаётся
    декорацией: смотреть не на что.

    **Время важнее записанной дистанции.** Куски вида «20 мин в
    П-темпе (= 6400 м)» — это двадцать минут по П-темпу, а 6400 м —
    пересчёт книги для элитного бегуна. По дистанции книги объём
    завышается на треть, и работа выпадает из недели целиком.

    **У паузы свой счёт.** Трусца (`jog`) — это бег: заданная дистанция
    берётся как есть, а заданное время переводится в стадионную
    дистанцию. Отдых без бега (`rest`) — не бег вовсе, его дистанция
    ноль. Лёгкий бег (`E`) считается по темпу E, как и раньше.
    """
    if segment.pause == PAUSE_REST:
        return 0.0
    minutes = 0.0
    if segment.minutes:
        minutes = float(segment.minutes)
    elif segment.seconds:
        minutes = float(segment.seconds) / 60.0
    if segment.pause == PAUSE_JOG:
        if segment.distance_m:
            return float(segment.distance_m)
        if minutes <= 0:
            return 0.0
        return jog_distance_m(minutes)
    if minutes <= 0:
        return float(segment.distance_m or 0.0)
    pace = pace_by_zone.get(segment.zone)
    if not pace:
        return float(segment.distance_m or 0.0)
    # Минуты → секунды → километры (темп в секундах на километр) → метры.
    return minutes * 60.0 / pace * 1000.0


def recipe_zone_volume_m(recipe: WorkoutRecipe,
                         pace_by_zone: dict[str, float] | None = None,
                         ) -> dict[str, float]:
    """Сколько метров рецепт даёт в каждой зоне.

    Считается по минимальному числу повторов: объём недели планируется по
    нижней границе, а не по верхней.

    `pace_by_zone` нужен для кусков, заданных временем: без темпов их
    объём не переводится в метры и зона выпадает из подсчёта.
    """
    volumes: dict[str, float] = {}

    def add(segment: RecipeSegment, reps: int) -> None:
        meters = segment_distance_m(segment, pace_by_zone or {})
        if meters <= 0:
            return
        volumes[segment.zone] = volumes.get(segment.zone, 0.0) + meters * reps

    for recipe_set in recipe.sets:
        for segment in recipe_set.segments:
            add(segment, recipe_set.reps_min)
    for segment in recipe.flat:
        add(segment, 1)
    return volumes


def apply_week_caps(recipes: list[WorkoutRecipe],
                    caps: tuple[ZoneCap, ...],
                    week_km: float,
                    pace_by_zone: dict[str, float] | None = None,
                    week_min: float = 0.0,
                    ) -> list[WorkoutRecipe]:
    """Подчинить тренировки недели ограничениям по объёму.

    Предел задан на **неделю**, а не на тренировку: «R-темп — не более 5 %
    недельного километража» считает всё, что пробежано в этой зоне за
    неделю. Поэтому сначала считается сумма по зоне, и если она выше
    предела, лишнее снимается с самой объёмной работы.

    `pace_by_zone` нужен, чтобы объём зоны считался полностью: куски,
    заданные временем (2 мин в интервальном темпе), без темпов в метры
    не переводятся.

    `week_min` — время бега недели: по нему считаются пределы, заданные
    долей времени («П-темп — не более 10 % недельного времени»).

    Если работу урезать нельзя, она остаётся: пустая тренировка в плане
    хуже, чем тренировка сверх предела.
    """
    if not caps or week_km <= 0:
        return recipes

    result = list(recipes)
    for cap in caps:
        pace = (pace_by_zone or {}).get(cap.zone)
        limit_m = cap.limit_m(week_km, week_min, pace)
        if limit_m <= 0:
            continue
        # Страховка от зацикливания: каждый проход обязан уменьшить объём.
        for _ in range(len(result) * 4 + 4):
            current = _zone_volume(result, cap.zone, pace_by_zone)
            if current <= limit_m:
                break
            excess = current - limit_m
            index = _largest_in_zone(result, cap.zone, pace_by_zone)
            if index is None:
                break
            reduced = _shrink_recipe(result[index], cap.zone, excess,
                                     pace_by_zone)
            if reduced is None:
                result.pop(index)
                continue
            if _zone_volume([reduced], cap.zone, pace_by_zone) >= \
                    _zone_volume([result[index]], cap.zone, pace_by_zone):
                # Урезание ничего не дало — дальше крутить бессмысленно.
                break
            result[index] = reduced
    return result


def _zone_volume(recipes: list[WorkoutRecipe], zone: str,
                 pace_by_zone: dict[str, float] | None = None) -> float:
    """Суммарный объём в зоне по списку рецептов."""
    total = 0.0
    for recipe in recipes:
        total += recipe_zone_volume_m(recipe, pace_by_zone).get(zone, 0.0)
    return total


def _largest_in_zone(recipes: list[WorkoutRecipe], zone: str,
                     pace_by_zone: dict[str, float] | None = None) -> int | None:
    """Индекс самого объёмного рецепта в зоне."""
    best: int | None = None
    best_volume = 0.0
    for index, recipe in enumerate(recipes):
        volume = recipe_zone_volume_m(recipe, pace_by_zone).get(zone, 0.0)
        if volume > best_volume:
            best = index
            best_volume = volume
    return best


def label_with_reps(label: str, reps: int) -> str:
    """Название набора — с настоящим числом повторов.

    Название из справочника («4×(200м Пв + 200м Л)») описывает книжную
    серию. Когда число повторов меняется под объём недели, название
    обязано меняться вместе с ним: иначе клиент покажет «4×» над двумя
    кругами, и работа выглядит не такой, как она есть.
    """
    match = re.match(r"^\d+(?:-\d+)?×", label)
    if not match:
        return label
    return f"{reps}×" + label[match.end():]


def _set_zone_volume(recipe_set: RecipeSet, zone: str,
                     pace_by_zone: dict[str, float] | None) -> float:
    """Объём набора в зоне — с учётом повторов."""
    per_rep = sum(
        segment_distance_m(s, pace_by_zone or {})
        for s in recipe_set.segments if s.zone == zone
    )
    return per_rep * recipe_set.reps_min


def _sets_zone_volume(sets: list[RecipeSet], zone: str,
                      pace_by_zone: dict[str, float] | None) -> float:
    """Объём наборов в зоне."""
    return sum(_set_zone_volume(s, zone, pace_by_zone) for s in sets)


def _shrink_recipe(recipe: WorkoutRecipe, zone: str,
                   excess_m: float,
                   pace_by_zone: dict[str, float] | None = None
                   ) -> WorkoutRecipe | None:
    """Снять с рецепта до `excess_m` метров работы в зоне.

    Сначала сокращаются **повторы**, и пропорционально: все наборы
    остаются на месте, у каждого уменьшается число повторов. Выкинуть
    голову пирамиды («4 × 200 м» из «4 × 200 + 2 × 400 + 800 + 2 × 400 +
    4 × 200») — значит выкинуть часть тренировки, а не сократить её.

    Если сокращать нечего (один повтор — это весь объём), набор уходит
    целиком. Если не осталось ничего — рецепт уходит из недели: пустая
    тренировка в плане хуже, чем её отсутствие.

    None — из рецепта в этой зоне ничего не осталось.
    """
    current = recipe_zone_volume_m(recipe, pace_by_zone).get(zone, 0.0)
    if current <= 0:
        return None
    limit = max(current - excess_m, 0.0)

    new_sets = list(recipe.sets)
    scale = limit / current
    for index, recipe_set in enumerate(new_sets):
        set_volume = _set_zone_volume(recipe_set, zone, pace_by_zone)
        if set_volume <= 0:
            continue
        keep = max(1, int(recipe_set.reps_min * scale))
        if keep < recipe_set.reps_min:
            new_sets[index] = RecipeSet(
                reps_min=keep,
                reps_max=min(recipe_set.reps_max, keep),
                segments=recipe_set.segments,
                label=label_with_reps(recipe_set.label, keep),
            )
    # Добираем округлением: у самого объёмного набора убирается по одному
    # повтору, пока объём не влезет в предел.
    while _sets_zone_volume(new_sets, zone, pace_by_zone) > limit + 0.5:
        target = -1
        target_volume = 0.0
        for index, recipe_set in enumerate(new_sets):
            if recipe_set.reps_min <= 1:
                continue
            volume = _set_zone_volume(recipe_set, zone, pace_by_zone)
            if volume > target_volume:
                target = index
                target_volume = volume
        if target < 0:
            break
        recipe_set = new_sets[target]
        keep = recipe_set.reps_min - 1
        new_sets[target] = RecipeSet(
            reps_min=keep,
            reps_max=min(recipe_set.reps_max, keep),
            segments=recipe_set.segments,
            label=label_with_reps(recipe_set.label, keep),
        )

    # Плоский список (куски без повторов) не сокращается: если объём в
    # зоне остался и в нём, и в наборах — рецепт целиком не годится.
    flat_volume = sum(
        segment_distance_m(s, pace_by_zone or {})
        for s in recipe.flat if s.zone == zone
    )
    sets_volume = _sets_zone_volume(new_sets, zone, pace_by_zone)
    if flat_volume > 0 and sets_volume > 0:
        return None
    # Набор, который не сокращается (один повтор — это весь объём),
    # уходит целиком: иначе цикл урезания не сходится.
    for index, recipe_set in enumerate(new_sets):
        if recipe_set.reps_min > 1:
            continue
        if _set_zone_volume(recipe_set, zone, pace_by_zone) > limit + 0.5:
            new_sets.pop(index)
            break

    if not new_sets and not recipe.flat:
        return None
    return WorkoutRecipe(
        kind=recipe.kind,
        label=recipe.label,
        sets=tuple(new_sets),
        flat=recipe.flat,
        note=recipe.note,
    )


def scale_recipe(recipe: WorkoutRecipe, zone: str,
                 max_volume_m: float) -> WorkoutRecipe:
    """Сократить повторы так, чтобы в зоне уложиться в предел.

    Сокращается набор с наибольшим объёмом в этой зоне: одна тренировка
    теряет часть повторов, остальные не трогаются. Если предел не
    достижим даже одним повтором — набор уходит целиком, и это видно по
    объёму: план покажет меньше, чем правило разрешает.
    """
    volumes = recipe_zone_volume_m(recipe)
    if volumes.get(zone, 0.0) <= max_volume_m:
        return recipe

    new_sets = list(recipe.sets)
    for index, recipe_set in enumerate(recipe.sets):
        set_volume = sum(
            (s.distance_m or 0.0) for s in recipe_set.segments if s.zone == zone
        ) * recipe_set.reps_min
        if set_volume <= 0:
            continue
        allowed_reps = int(max_volume_m // set_volume) if set_volume else 0
        if allowed_reps >= recipe_set.reps_min:
            continue
        if allowed_reps <= 0:
            new_sets.pop(index)
            break
        new_sets[index] = RecipeSet(
            reps_min=allowed_reps,
            reps_max=min(recipe_set.reps_max, allowed_reps),
            segments=recipe_set.segments,
            label=recipe_set.label,
        )
        break
    return WorkoutRecipe(
        kind=recipe.kind,
        label=recipe.label,
        sets=tuple(new_sets),
        flat=recipe.flat,
        note=recipe.note,
    )


def build_steps(recipe: WorkoutRecipe,
                pace_by_zone: dict[str, float],
                athlete: Athlete) -> list[Step]:
    """Шаги тренировки по рецепту.

    Плоский список: прогрессия и повторы — отдельные шаги. Набор помечен
    группой и номером повтора, чтобы клиент собрал сет обратно.
    """
    steps: list[Step] = []
    index = 0

    def easy_step(km: float, role: StepRole, step_id: str) -> Step:
        """Шаг в лёгком темпе на заданное расстояние.

        Разминка и заминка — расстоянием, а не временем: недельный
        километраж считается в километрах, и время без темпа в километры
        не переводится.
        """
        nonlocal index
        index += 1
        pace = easy_pace_sec(pace_by_zone)
        if pace is None:
            pace = EASY_PACE_SEC_PER_KM
        return Step(
            id=f"{step_id}-{index}",
            role=role,
            sport=Sport.RUN,
            target_type=TargetType.DISTANCE,
            target_value=round(km * 1000.0, 1),
            focus=FocusType.HR,
            focus_value={
                "zone": athlete_zone_for(ZONE_EASY, athlete) or "Z2",
                "pace_min_per_km": format_pace(pace),
            },
            duration_min=round(km * pace / 60.0, 2),
        )

    def add_segment(segment: RecipeSegment, group: str | None,
                    round_number: int | None, role: StepRole,
                    reps: int | None = None,
                    pace_offset_sec: float = 0.0,
                    block_index: int | None = None,
                    blocks_per_round: int | None = None,
                    set_index: int | None = None) -> None:
        nonlocal index
        index += 1
        duration = segment_duration_min(segment, pace_by_zone)
        # Время важнее записанной дистанции: «20 мин в П-темпе (= 6400 м)»
        # — это двадцать минут по П-темпу, а 6400 м — пересчёт книги для
        # элитного бегуна. Шаг должен совпадать с объёмом зоны, иначе
        # работа посчитана по одним числам, а показана по другим.
        if segment.minutes or segment.seconds:
            target_type = TargetType.TIME
            if segment.minutes:
                target_value = float(segment.minutes)
            else:
                target_value = float(segment.seconds or 0.0) / 60.0
        elif segment.distance_m:
            target_type = TargetType.DISTANCE
            target_value = float(segment.distance_m)
        else:
            target_type = TargetType.OPEN
            target_value = duration

        focus_value: dict[str, Any] = {}
        athlete_zone = athlete_zone_for(segment.zone, athlete)
        # Темп куска — по его виду: лёгкий бег всегда 5:30, а не «E» из
        # таблицы Дэниэлса («E» для этого VDOT — верх лёгкой зоны, и
        # бег в нём перестаёт быть лёгким), трусца — ещё медленнее.
        # Правило одно на все места, где встречается лёгкий бег:
        # восстановление между отрезками, основная часть пробежки,
        # длинный бег.
        pace = segment_pace_sec(segment, pace_by_zone)
        if pace is not None:
            pace = pace + pace_offset_sec
        if segment.pause:
            # Вид паузы — отдельное слово, а не зона: трусца и отдых
            # считаются по-разному, и на экране видно, что это пауза.
            focus_value["pause"] = segment.pause
            focus_value["pause_label"] = PAUSE_LABELS[segment.pause]
        if segment.pause == PAUSE_REST:
            # Отдых без бега: ни зоны, ни пульса, ни темпа — стоя.
            focus = FocusType.NONE
        elif athlete_zone:
            focus = FocusType.HR
            focus_value["zone"] = athlete_zone
            hr_target = zone_hr_target(segment.zone, athlete)
            if hr_target:
                focus_value["hr_target"] = hr_target
            if pace:
                focus_value["pace_min_per_km"] = format_pace(pace)
        else:
            focus = FocusType.PACE
            if pace:
                focus_value["pace_min_per_km"] = format_pace(pace)

        if reps:
            focus_value["set_reps"] = reps
        if block_index is not None:
            focus_value["set_block"] = block_index
        if blocks_per_round is not None:
            focus_value["set_blocks"] = blocks_per_round
        if set_index is not None:
            # Номер набора внутри рецепта: в одной тренировке могут быть
            # несколько наборов с разными повторами (План Б: порог, интервалы
            # и повторы в одной сессии), и подписи нужны свои у каждого.
            focus_value["set_index"] = set_index
        focus_value["daniels_zone"] = segment.zone

        steps.append(Step(
            id=f"s{index}",
            role=role,
            sport=Sport.RUN,
            target_type=target_type,
            target_value=target_value,
            focus=focus,
            focus_value=focus_value,
            group=group,
            round=round_number,
            duration_min=round(duration, 2),
        ))

    # Разминка — до работы. Она **вне** наборов: это не кусок серии,
    # и в объём серии не входит.
    #
    # Объём — из справочника, а если его там нет, то по правилу
    # (QUALITY_WARMUP_KM). Правило применяется только к качественной
    # работе: лёгкий и длинный бег разминки не имеют.
    warmup_km = recipe.warmup_km
    if warmup_km <= 0 and recipe.is_quality:
        warmup_km = QUALITY_WARMUP_KM
    if warmup_km > 0:
        steps.append(easy_step(warmup_km, StepRole.WARMUP, "warmup"))

    for set_index, recipe_set in enumerate(recipe.sets):
        # Блок круга: работа и отдых — два блока. Метка нужна клиенту,
        # чтобы показать круг блоками, а не плоским списком шагов.
        blocks_per_round = len(recipe_set.segments)
        for position in range(1, recipe_set.reps_min + 1):
            for block_index, segment in enumerate(recipe_set.segments, start=1):
                role = StepRole.REST if segment.zone == ZONE_EASY else StepRole.WORK
                add_segment(segment, recipe_set.label or recipe.label,
                            position, role, reps=recipe_set.reps_min,
                            block_index=block_index,
                            blocks_per_round=blocks_per_round,
                            set_index=set_index)

    for segment in recipe.flat:
        role = StepRole.REST if segment.zone == ZONE_EASY else StepRole.WORK
        add_segment(segment, None, None, role)

    # Заминка — после работы, тоже вне наборов.
    cooldown_km = recipe.cooldown_km
    if cooldown_km <= 0 and recipe.is_quality:
        cooldown_km = QUALITY_COOLDOWN_KM
    if cooldown_km > 0:
        steps.append(easy_step(cooldown_km, StepRole.COOLDOWN, "cooldown"))

    return steps


def build_ofp_steps(minutes: int, athlete: Athlete) -> list[Step]:
    """Шаги ОФП в конце пробежки.

    Правило Дэниэлса для фазы I: к трём из семи тренировок — ОФП в
    конце. ОФП — это упражнения, а не зоны пульса, поэтому шаг несёт
    название упражнения и повторы.

    Шаги ОФП — **внутри** тренировки, а не отдельная тренировка:
    «к трём из семи тренировок добавить в конце ОФП» — это продолжение
    пробежки, а не восьмая тренировка.
    """
    if minutes <= 0:
        return []

    warmup = min(3.0, minutes / 3.0)
    cooldown = min(3.0, minutes / 3.0)
    main = max(minutes - warmup - cooldown, 0.0)

    exercises = (
        ("Планка", "3×45с", "Отдых 30с."),
        ("Медведи на коленях", "2×12/стор", "Отдых 30с."),
        ("Bird-dog", "3×10/стор", "Отдых 30с."),
        ("Glute bridge", "3×15", "Отдых 30с."),
        ("Гиперэкстензия на полу", "2×15", "Отдых 30с."),
    )
    each = main / len(exercises) if exercises else 0.0

    steps: list[Step] = [
        Step(
            id="ofp-s0",
            role=StepRole.WARMUP,
            sport=Sport.RUN,
            target_type=TargetType.OPEN,
            target_value=round(warmup, 2),
            focus=FocusType.NONE,
            focus_value={"ofp": True},
            label="Мобилилити: hip openers, glute bridge 2×15.",
            notes="Активация ядр и таза.",
            duration_min=round(warmup, 2),
        ),
    ]
    for index, (name, reps, notes) in enumerate(exercises, 1):
        steps.append(Step(
            id=f"ofp-s1-{index}",
            role=StepRole.WORK,
            sport=Sport.RUN,
            target_type=TargetType.REPS,
            target_value=float(index),
            focus=FocusType.STRENGTH_PATTERN,
            focus_value={"reps": reps, "ofp": True},
            group="Core circuit",
            round=index,
            label=name,
            notes=notes,
            duration_min=round(each, 2),
        ))
    steps.append(Step(
        id="ofp-s2",
        role=StepRole.COOLDOWN,
        sport=Sport.RUN,
        target_type=TargetType.OPEN,
        target_value=round(cooldown, 2),
        focus=FocusType.NONE,
        focus_value={"ofp": True},
        label="Растяжка.",
        notes="Без агрессии на грушевидную.",
        duration_min=round(cooldown, 2),
    ))
    return steps


def build_stride_steps(
    shape: PhaseShape,
    pace_by_zone: dict[str, float],
    athlete: Athlete,
    reps: int,
) -> list[Step]:
    """Шаги коротких быстрых отрезков: 100 м через 100 м бега трусцой.

    Правило Дэниэлса для фазы I: «6-8 коротких быстрых отрезков в неделю
    по меньшей мере к четырём Л-забегам». Отрезок идёт в повторном темпе,
    отдых между ними — бег трусцой, то есть в лёгкой зоне.

    Отрезки — **шаги тренировки**, а не отдельные тренировки: они идут
    внутри пробежки, и карточка должна показывать структуру, а не
    «8 тренировок по 100 метров».
    """
    if reps <= 0 or not pace_by_zone:
        return []

    stride = RecipeSegment(zone=shape.stride_zone,
                           distance_m=float(shape.stride_distance_m))
    recovery = RecipeSegment(zone=ZONE_EASY,
                             distance_m=float(shape.stride_recovery_m))
    label = f"{reps}×{shape.stride_distance_m}м через {shape.stride_recovery_m}м"
    recipe = WorkoutRecipe(
        kind="STRIDE",
        label=label,
        sets=(RecipeSet(reps_min=reps, reps_max=reps,
                        segments=(stride, recovery), label=label),),
    )
    steps = build_steps(recipe, pace_by_zone, athlete)
    # Отрезки помечены явно: они **добавка** к основной работе, а сама
    # работа (серия в повторном или интервальном темпе) — нет. По
    # `set_reps` их не отличить: он есть и там, и там.
    for step in steps:
        focus = dict(step.focus_value or {})
        focus["strides"] = True
        object.__setattr__(step, "focus_value", focus)
    return steps


def build_progression_steps(recipe: WorkoutRecipe,
                            pace_by_zone: dict[str, float],
                            athlete: Athlete,
                            total_distance_m: float,
                            pace_growth_sec_per_400m: float,
                            final_zone: str = ZONE_INTERVAL,
                            ) -> list[Step]:
    """Шаги прогрессии: «бег с ускорением».

    Правило Дэниэлса: «бег с ускорением начинается очень медленно, постепенно
    темп увеличивается на 5 с на 400 м, последние 400 м — примерно в
    интервальном темпе».

    Разбивка — на отрезки по 400 м: каждый следующий быстрее предыдущего на
    заданное число секунд. Первый отрезок — легкий темп, последние 400 м —
    интервальный.
    """
    if total_distance_m <= 0 or not pace_by_zone:
        return []

    steps: list[Step] = []
    lap_m = 400.0
    laps = max(int(total_distance_m // lap_m), 1)

    easy_pace = pace_by_zone.get(ZONE_EASY)
    interval_pace = pace_by_zone.get(final_zone, easy_pace)
    if easy_pace is None or interval_pace is None:
        return []

    # Темп последнего отрезка — интервальный, предыдущие — плавно быстрее.
    for index in range(laps):
        fraction = (index + 1) / laps
        pace = easy_pace + (interval_pace - easy_pace) * fraction
        duration = (lap_m / 1000.0) * pace / 60.0
        zone = final_zone if index == laps - 1 else ZONE_EASY
        steps.append(Step(
            id=f"acc{index + 1}",
            role=StepRole.WORK,
            sport=Sport.RUN,
            target_type=TargetType.DISTANCE,
            target_value=lap_m,
            focus=FocusType.HR if athlete_zone_for(zone, athlete) else FocusType.PACE,
            focus_value={
                "zone": athlete_zone_for(zone, athlete) or "",
                "pace_min_per_km": format_pace(pace),
                "daniels_zone": zone,
                "pace_offset_sec": round(pace - easy_pace, 1),
                "progression_sec_per_400m": pace_growth_sec_per_400m,
            },
            group=recipe.label or "Бег с ускорением",
            round=index + 1,
            duration_min=round(duration, 2),
        ))
    return steps


def form_paces(athlete: Athlete,
               paces: DanielsPaces | None) -> dict[str, str]:
    """Темпы зон методики на текущей форме атлета.

    Ключ — зона методики (`E`, `M`, `T`, `I`, `R`), значение — темп
    «мм:сс» на километр.

    Лёгкий бег — **«E» текущей формы плюс 12 секунд**, а не «E» из
    таблицы: «E» — верх лёгкой зоны, и план бежит лёгкий медленнее
    него. Карточка профиля обязана показывать тот же темп, что и план,
    иначе экран врал бы относительно плана.

    Нет формы или нет справочника — темпов нет. Это «не задано», а не
    ноль: выдуманный темп хуже пустоты.
    """
    if paces is None or not paces.rows or athlete.vdot <= 0:
        return {}

    result: dict[str, str] = {}
    for zone in (ZONE_EASY, ZONE_MARATHON, ZONE_THRESHOLD,
                 ZONE_INTERVAL, ZONE_REPETITION):
        value = paces.pace_sec_per_km(zone, athlete.vdot)
        if value is None:
            continue
        if zone == ZONE_EASY:
            value = easy_pace_sec(paces.pace_by_zone(athlete.vdot))
            if value is None:
                continue
        result[zone] = format_pace(value)
    return result


# Названия зон методики для карточки профиля — по-русски.
#
# Коды «E», «T», «I» — внутренний язык методики: на экране они ничего
# не значат. Свои названия нужны и отличаются от коротких `ZONE_NAMES`:
# там «Л», «М», «П» — это коды шага в тренировке, здесь — человеческое
# название зоны в карточке.
ZONE_DISPLAY_NAMES = {
    ZONE_EASY: "Лёгкий бег",
    ZONE_MARATHON: "Марафонский темп",
    ZONE_THRESHOLD: "Пороговый темп",
    ZONE_INTERVAL: "Интервальный темп",
    ZONE_REPETITION: "Повторный темп",
}


def pace_zone_rows(athlete: Athlete,
                   paces: DanielsPaces | None) -> list[dict[str, str]]:
    """Строки карточки «Темпы на текущей форме».

    Каждая строка: `zone` (код зоны методики), `name` (по-русски),
    `pace` («мм:сс» на километр). Порядок — от лёгкой зоны к самой
    быстрой: так его читают сверху вниз.

    Пусто без темпов: карточка не рисует список зон, для которых
    нет ни одной величины.
    """
    paces_by_zone = form_paces(athlete, paces)
    rows: list[dict[str, str]] = []
    for zone in (ZONE_EASY, ZONE_MARATHON, ZONE_THRESHOLD,
                 ZONE_INTERVAL, ZONE_REPETITION):
        pace = paces_by_zone.get(zone)
        if pace is None:
            continue
        rows.append({
            "zone": zone,
            "name": ZONE_DISPLAY_NAMES[zone],
            "pace": pace,
        })
    return rows


__all__ = [
    "DanielsPaces",
    "MethodPlan",
    "PaceRow",
    "PhaseWeek",
    "RecipeSegment",
    "RecipeSet",
    "WeekSchedule",
    "WorkoutRecipe",
    "ZoneCap",
    "athlete_zone_for",
    "build_steps",
    "format_pace",
    "easy_pace_sec",
    "form_paces",
    "pace_zone_rows",
    "recipe_zone_volume_m",
    "scale_recipe",
    "segment_duration_min",
    "zone_hr_target",
]
