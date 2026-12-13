"""Контракт внешнего мира.

Внешние источники — Garmin, LLM, справочник методики — живут в
`app/adapters/`. Здесь описано, что от них требуется, чтобы вызов нельзя
было сделать неправильно.

**Таймаут задан по умолчанию, а не передаётся аргументом.** Раньше каждый
адаптер передавал `timeout=` сам: в трёх местах, разными числами, и легко
забыть. Теперь забыть нельзя — таймаут часть контракта.

**Ретраев нет.** Правило «внешний мир» требовало «timeout, retry, понятная
ошибка», но ретраев в коде не было ни одного: правило враньё. Ретраить всё
опаснее, чем не ретраить ничего — повтор на записи состояния портит данные.
Поэтому контракт требует таймаута и понятной ошибки, а не ретрая.

**Деградация вместо отказа.** Источник, который не ответил, ограничивает
приложение, но не роняет его: вызывающий превращает `ExternalSourceError`
в `degraded`.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Protocol

from app.domain.entities import WorkoutDetail

# Таймаут внешнего вызова по умолчанию, секунды. Разбор FIT-файла —
# самый долгий вызов, ему нужен свой (см. `app/adapters/fit.py`).
DEFAULT_TIMEOUT_S = 60.0

# Таймаут разбора FIT: файл большой, разбор идёт через подпроцесс.
FIT_TIMEOUT_S = 300.0


class ExternalSourceError(Exception):
    """Внешний источник не ответил.

    Вызывающий превращает это в `degraded`: приложение ограничено, но живо.
    """

    def __init__(self, source: str, message: str) -> None:
        super().__init__(f"{source}: {message}")
        self.source = source
        self.message = message


class FitParserPort(Protocol):
    """Разбор FIT-файла в детали тренировки.

    Отдельный контракт от `FitPort`: тот ищет файл, этот — разбирает его.
    Сервис не знает, чем разбор сделан: адаптером или чем-то другим.
    """

    def parse(
        self,
        fit_path: Path,
        hr_max: int,
        zones: dict[str, tuple[int, int]] | None,
    ) -> WorkoutDetail:
        """FIT-файл → детали тренировки.

        Источник недоступен или файл не разобран → `ExternalSourceError`.
        """
        ...


class ExternalCall:
    """Базовый класс внешнего вызова.

    Наследник получает таймаут по умолчанию и понятную ошибку вместо
    сырого исключения подпроцесса. Забыть таймаут нельзя: он уже задан.

    Подкласс вызывает `self.run(...)` — и получает либо stdout, либо
    `ExternalSourceError` с понятным текстом.
    """

    source: str = "external"
    timeout_s: float = DEFAULT_TIMEOUT_S

    def run(
        self,
        args: list[str],
        *,
        cwd: Path | None = None,
        timeout_s: float | None = None,
    ) -> str:
        """Запустить внешнюю команду и вернуть её stdout.

        Таймаут берётся у класса, если не задан явно. Команда не ответила
        или упала → `ExternalSourceError`.
        """
        timeout = self.timeout_s if timeout_s is None else timeout_s
        try:
            result = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=str(cwd) if cwd is not None else None,
            )
        except subprocess.TimeoutExpired as error:
            raise ExternalSourceError(
                self.source,
                f"превышен таймаут {timeout:g} с: {args[0] if args else 'команда'}",
            ) from error
        except OSError as error:
            raise ExternalSourceError(
                self.source, f"не удалось запустить: {error}"
            ) from error

        if result.returncode != 0:
            tail = (result.stderr or "").strip()[-200:]
            raise ExternalSourceError(
                self.source, f"команда не удалась: {tail or 'без вывода'}"
            )
        return result.stdout


__all__ = [
    "DEFAULT_TIMEOUT_S",
    "FIT_TIMEOUT_S",
    "ExternalCall",
    "ExternalSourceError",
    "FitParserPort",
]
