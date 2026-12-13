"""Порты — контракты внешнего мира.

Домен и сервисы знают только эти интерфейсы. Реализации — в `app/adapters/`.

Ни один метод не упоминает формат хранения: нет параметров `path`, `table`,
`collection`, `query`. Всё — на языке домена.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Protocol

from app.domain.composition import WorkoutIntent
from app.domain.entities import (
    ActualSession,
    Athlete,
    Command,
    PlanModel,
    Season,
    Week,
    WorkoutDetail,
)
from app.domain.enums import Sport
from app.domain.methodology import DanielsPaces, MethodPlan


class FormatContract(Protocol):
    """Контракт формата: JSON Schema, по которой принимается файл.

    Схема — отдельный артефакт репозитория: по ней пишет JSON другая
    модель, а приложение проверяет файл **до** разбора. Порт отдаёт
    список нарушений, а не текст: что именно не так — решает вызывающий.
    """

    def errors(self, payload: Any) -> list[str]:
        """Нарушения формата — по одному на каждое, понятным текстом."""
        ...


class SeasonRepo(Protocol):
    """Состояние сезона: план, фазы, недели."""

    def load(self) -> Season:
        """Весь сезон."""
        ...

    def save(self, season: Season, expected_version: int) -> int:
        """Сохранить сезон. Возвращает новую версию.

        `expected_version` не совпал с текущим → отказ (см. `VersionConflictError`).
        """
        ...

    def week(self, season_week: int) -> Week | None:
        """Одна неделя по номеру. Нет — None, не исключение."""
        ...

    def weeks(self) -> list[Week]:
        """Все сохранённые недели сезона — по номеру, по возрастанию."""
        ...

    def put_week(self, week: Week, expected_version: int) -> int:
        """Сохранить неделю. Возвращает новую версию."""
        ...


class FactRepo(Protocol):
    """Факт: выполненные тренировки."""

    def list_for_week(self, season_week: int) -> list[ActualSession]:
        """Факт недели."""
        ...

    def list_in_range(self, start: date, end: date) -> list[ActualSession]:
        """Факт за период. Границы включительные."""
        ...

    def get(self, actual_id: str) -> ActualSession | None:
        """Одна сессия. Нет — None."""
        ...

    def upsert(self, session: ActualSession) -> ActualSession:
        """Добавить или обновить. Дубликат `external_id` → отказ."""
        ...

    def link(self, actual_id: str, workout_id: str | None) -> None:
        """Связать факт с тренировкой или разорвать связь (None)."""
        ...


class DetailRepo(Protocol):
    """Подробный разбор выполненной тренировки."""

    def detail(self, actual_id: str) -> WorkoutDetail | None:
        """Разбор тренировки по id факта. Нет — None."""
        ...

    def save_detail(self, detail: WorkoutDetail) -> None:
        """Сохранить разбор."""
        ...


class AthleteRepo(Protocol):
    """Профиль атлета."""

    def get(self) -> Athlete:
        """Профиль. Нет профиля — пустой профиль, не ошибка."""
        ...

    def update(self, athlete: Athlete) -> None:
        """Сохранить профиль."""
        ...


class MethodologyRepo(Protocol):
    """Правила методологии: модели, шаблоны, шкала зон."""

    def plan_models(self) -> list[PlanModel]:
        """Набор моделей плана."""
        ...

    def load_model(self) -> LoadModelProtocol:
        """Правило нагрузки."""
        ...

    def workout_templates(self) -> dict[str, object]:
        """Шаблоны тренировок по (goal, scale)."""
        ...

    def training_paces(self) -> DanielsPaces:
        """Таблица темпов: VDOT → темпы зон.

        Справочник, а не профиль: атлет читает из него темпы для своего VDOT.
        """
        ...

    def method_plan(self) -> MethodPlan:
        """Программа тренировок: недели по фазам, ограничения недели,
        распределение недель по сроку до старта."""
        ...


class LoadModelProtocol(Protocol):
    """Правило нагрузки — минимальный контракт для планировщика."""

    intensity_factor: dict[str, float]
    adaptation_rate: dict[str, float]
    budget: dict[str, object]


class CommandLog(Protocol):
    """Журнал команд: идемпотентность.

    Результат хранится словарём — формат ответа команды формируется в API,
    журналу нужен только факт «эта команда уже выполнена» и её итог.
    """

    def get(self, command_id: str) -> dict[str, object] | None:
        """Результат ранее выполненной команды. Нет — None."""
        ...

    def append(self, command: Command, result: dict[str, object]) -> None:
        """Записать команду и её результат."""
        ...


class ActivityPort(Protocol):
    """Внешний источник активностей."""

    def pull(self, start: date, end: date, sport: str | None = None) -> list[ActualSession]:
        """Вытянуть активности за период.

        Источник недоступен → исключение `ExternalSourceError` (вызывающий
        превращает в `degraded`), а не молчаливый пустой список.
        """
        ...


class FitPort(Protocol):
    """Источник FIT-файлов активностей.

    Файл лежит там, куда его положила выкачка: путь известен из
    индекса активностей. Если файла нет — разбор невозможен, и это
    `None`, а не пустой разбор.
    """

    def fit_path_for(self, external_id: str) -> Path | None:
        """Путь к FIT-файлу активности по её внешнему id."""
        ...


class CalendarPort(Protocol):
    """Внешний источник окон тренировок."""

    def windows(self, start: date, end: date) -> list[object]:
        """Окна за период."""
        ...


class NarratorPort(Protocol):
    """Текст, объяснения, варианты. Не считает и не применяет."""

    def explain(self, about: str, diff: list[dict[str, object]] | None = None) -> str:
        """Пояснить план или diff."""
        ...


class ComposeContext:
    """То, что модель должна знать о спортсмене.

    Без контекста «интенсивная» — это чья интенсивность: у другого
    спортсмена «порог» — это другой пульс и другой темп. Модель говорит
    **намерение** («порог»), а числа домен подставляет сам.

    `pace_by_zone` — темпы по зонам правила, секунды на километр: нужны,
    чтобы оценить, влезает ли тренировка в неделю.
    """

    def __init__(
        self,
        athlete_name: str = "",
        vdot: float | None = None,
        hr_zones: dict[str, tuple[int, int]] | None = None,
        hr_max: int = 0,
        week_load_km: float = 0.0,
        week_load_hours: float = 0.0,
        pace_by_zone: dict[str, float] | None = None,
    ) -> None:
        self.athlete_name = athlete_name
        self.vdot = vdot
        self.hr_zones = hr_zones or {}
        self.hr_max = hr_max
        self.week_load_km = week_load_km
        self.week_load_hours = week_load_hours
        self.pace_by_zone = pace_by_zone or {}

    def as_dict(self) -> dict[str, object]:
        return {
            "athlete_name": self.athlete_name,
            "vdot": self.vdot,
            "hr_zones": {
                name: {"low": low, "high": high}
                for name, (low, high) in self.hr_zones.items()
            },
            "hr_max": self.hr_max,
            "week_load_km": self.week_load_km,
            "week_load_hours": self.week_load_hours,
        }


class ComposedPlan(Protocol):
    """Намерения тренировки, разобранные из текста."""

    @property
    def name(self) -> str:
        """Название тренировки."""
        ...

    @property
    def sport(self) -> Sport:
        """Вид спорта."""
        ...

    @property
    def intents(self) -> list[WorkoutIntent]:
        """Намерения по шагам."""
        ...

    @property
    def assumptions(self) -> list[str]:
        """Что модель додумала."""
        ...


class WorkoutComposerPort(Protocol):
    """Разбор текста пожеланий в структуру тренировки.

    Порт не знает, кто разбирает: модель, человек или заглушка в тестах.
    Главное — наружу выходит структура, а не текст.

    Источник недоступен → исключение `ExternalSourceError`: вызывающий
    превращает в `degraded`, и обычное планирование не ломается.
    """

    def compose(self, text: str, context: ComposeContext) -> ComposedPlan:
        """Текст пожеланий → намерения по шагам."""
        ...


class Clock(Protocol):
    """Текущее время. В тестах — фиксированное."""

    def now(self) -> date:
        ...


class IdGen(Protocol):
    """Генерация идентификаторов."""

    def new_id(self, prefix: str = "") -> str:
        ...


class ExternalSourceError(Exception):
    """Внешний источник недоступен. Не ошибка домена."""

    def __init__(self, source: str, message: str) -> None:
        super().__init__(f"{source}: {message}")
        self.source = source
        self.message = message


class VersionConflictError(Exception):
    """Состояние изменилось: команда отклонена, версия не совпала."""

    def __init__(self, expected: int, actual: int) -> None:
        super().__init__(f"ожидалась версия {expected}, фактически {actual}")
        self.expected = expected
        self.actual = actual


class StorageBusyError(Exception):
    """Хранилище занято: другая запись идёт."""


class DuplicateExternalIdError(Exception):
    """Дубликат `external_id` — факт с таким id уже есть."""


__all__ = [
    "ActivityPort",
    "AthleteRepo",
    "ComposedPlan",
    "ComposeContext",
    "DetailRepo",
    "StorageBusyError",
    "CalendarPort",
    "Clock",
    "CommandLog",
    "DuplicateExternalIdError",
    "ExternalSourceError",
    "FactRepo",
    "IdGen",
    "LoadModelProtocol",
    "MethodologyRepo",
    "NarratorPort",
    "SeasonRepo",
    "VersionConflictError",
    "WorkoutComposerPort",
]
