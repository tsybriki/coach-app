"""Метрики формы: сбор по неделе и по тренировке.

`MetricsCollector` — сервис, который берёт разбор и факт из портов и
считает метрики. Здесь проверяется его собственная логика:

  - тренировка без разбора даёт метрики из факта, а не из пустоты;
  - неделя считается по **всем** активностям, а не только по связанным:
    выполненный забег вкладывается в форму независимо от того, связал
    его пользователь с тренировкой или нет;
  - тренировка без разбора в неделю не считается;
  - темп по VDOT приходит снаружи и не считается самим сервисом.
"""
from __future__ import annotations

from datetime import date

from app.domain.entities import ActualSession, Athlete, WorkoutDetail
from app.domain.enums import FactSource, Sport
from app.services.form_metrics import MetricsCollector


class StubDetailRepo:
    """Порт разборов: отдаёт то, что положили."""

    def __init__(self, details: dict[str, WorkoutDetail]) -> None:
        self._details = details

    def detail(self, actual_id: str) -> WorkoutDetail | None:
        return self._details.get(actual_id)

    def save_detail(self, detail: WorkoutDetail) -> None:
        self._details[detail.actual_id] = detail


class StubFactRepo:
    """Порт факта: отдаёт то, что положили."""

    def __init__(self, sessions: dict[str, ActualSession]) -> None:
        self._sessions = sessions

    def get(self, actual_id: str) -> ActualSession | None:
        return self._sessions.get(actual_id)

    def upsert(self, session: ActualSession) -> ActualSession:
        self._sessions[session.id] = session
        return session

    def link(self, actual_id: str, workout_id: str | None) -> None:
        session = self._sessions.get(actual_id)
        if session is not None:
            session.linked_workout_id = workout_id


class StubAthleteRepo:
    """Порт профиля: всегда один и тот же атлет."""

    def __init__(self, athlete: Athlete) -> None:
        self._athlete = athlete

    def get(self) -> Athlete:
        return self._athlete

    def update(self, athlete: Athlete) -> None:
        self._athlete = athlete


def make_athlete() -> Athlete:
    """Профиль атлета с VDOT и FTP."""
    return Athlete(
        vdot=46.4,
        hr_zones={"Z2": (118, 135), "Z3": (135, 150)},
        hr_max=182,
        rhr=54,
        lth=164,
        ftp_w=250.0,
    )


def make_session(sid: str, vo2max: float | None = None) -> ActualSession:
    """Факт тренировки."""
    return ActualSession(
        id=sid,
        date=date(2026, 10, 14),
        sport=Sport.RUN,
        duration_min=60,
        distance_m=10000.0,
        hr_avg=150,
        vo2max=vo2max,
        source=FactSource.GARMIN,
        external_id=f"ext-{sid}",
    )


def make_detail(actual_id: str, distance_m: float = 10000.0) -> WorkoutDetail:
    """Разбор тренировки."""
    return WorkoutDetail(
        actual_id=actual_id,
        duration_s=3600.0,
        distance_m=distance_m,
        avg_hr=150,
        max_hr=178,
        hr_zone_minutes={"Z2": 30.0, "Z3": 10.0},
    )


def make_collector(
    details: dict[str, WorkoutDetail] | None = None,
    sessions: dict[str, ActualSession] | None = None,
    vdot_pace: float | None = 300.0,
) -> MetricsCollector:
    """Сборщик метрик на заглушках."""
    return MetricsCollector(
        detail_repo=StubDetailRepo(details or {}),
        fact_repo=StubFactRepo(sessions or {}),
        athlete_repo=StubAthleteRepo(make_athlete()),
        vdot_pace_lookup=(lambda _vdot: vdot_pace) if vdot_pace else None,
    )


def test_workout_metrics_from_detail_and_fact():
    """Метрики тренировки — из разбора и факта."""
    collector = make_collector(
        details={"a1": make_detail("a1")},
        sessions={"a1": make_session("a1")},
    )

    metrics = collector.workout("a1")

    assert metrics.actual_id == "a1"
    assert metrics.workout_counted is True
    assert metrics.z2_min == 30.0
    assert metrics.z3_min == 10.0
    assert metrics.duration_min == 60.0
    assert metrics.distance_m == 10000.0


def test_workout_without_detail_gives_fact_only():
    """Нет разбора → метрики из факта, а не пустые."""
    collector = make_collector(sessions={"a1": make_session("a1", vo2max=52.0)})

    metrics = collector.workout("a1")

    assert metrics.actual_id == "a1"
    assert metrics.workout_counted is False
    assert metrics.vo2max == 52.0
    assert metrics.duration_min == 60.0
    assert metrics.z2_min is None


def test_missing_everything_gives_empty_metrics():
    """Нет ни факта, ни разбора → метрики пустые, без исключения."""
    collector = make_collector()

    metrics = collector.workout("нет")

    assert metrics.workout_counted is False
    assert metrics.actual_id == ""


def test_week_counts_all_sessions_not_only_linked():
    """Неделя считается по всем активностям, а не только по связанным.

    Выполненный забег вкладывается в форму независимо от того, связал
    его пользователь с тренировкой или нет.
    """
    collector = make_collector(
        details={"a1": make_detail("a1"), "a2": make_detail("a2", 8000.0)},
        sessions={"a1": make_session("a1"), "a2": make_session("a2")},
    )
    week = _week()

    metrics = collector.week(week, [make_session("a1"), make_session("a2")])

    assert metrics.workouts_counted == 2
    assert metrics.z2_min == 60.0
    assert metrics.z3_min == 20.0


def test_week_skips_session_without_detail():
    """Тренировка без разбора в неделю не считается."""
    collector = make_collector(
        details={"a1": make_detail("a1")},
        sessions={"a1": make_session("a1"), "a2": make_session("a2")},
    )

    metrics = collector.week(_week(), [make_session("a1"), make_session("a2")])

    assert metrics.workouts_counted == 1
    assert metrics.z2_min == 30.0


def test_week_takes_vo2max_from_sessions():
    """VO2max недели — из факта."""
    collector = make_collector(
        details={"a1": make_detail("a1")},
        sessions={"a1": make_session("a1", vo2max=51.5)},
    )

    metrics = collector.week(_week(), [make_session("a1", vo2max=51.5)])

    assert metrics.vo2max == 51.5


def test_vdot_pace_comes_from_outside():
    """Темп по VDOT приходит снаружи: сервис его не считает."""
    collector = make_collector(
        details={"a1": make_detail("a1")},
        sessions={"a1": make_session("a1")},
        vdot_pace=310.0,
    )

    metrics = collector.workout("a1")

    assert metrics.form_pace_sec_per_km == 310.0


def test_without_vdot_lookup_pace_is_none():
    """Без справочника темп по форме неизвестен — честное «нет данных»."""
    collector = make_collector(
        details={"a1": make_detail("a1")},
        sessions={"a1": make_session("a1")},
        vdot_pace=None,
    )

    metrics = collector.workout("a1")

    assert metrics.form_pace_sec_per_km is None


def _week():
    """Неделя-заглушка: нужны только id и даты."""
    from app.domain.entities import Week
    from app.domain.enums import WeekStatus

    return Week(
        id="W1",
        plan_id="p1",
        season_week=1,
        start=date(2026, 10, 11),
        end=date(2026, 10, 17),
        status=WeekStatus.ACTIVE,
    )
