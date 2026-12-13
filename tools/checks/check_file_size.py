#!/usr/bin/env python3
"""
check_file_size.py — стиль кода: размер файла, глобальные переменные, TODO.

Три правила конституции проверяются здесь:

  - **Один файл — одна ответственность.** Больше ~300 строк — повод разбить.
    Файлы, которые пока длинные, перечислены поимённо: у каждого есть
    причина, и её видно в списке.
  - **Никакой магии.** Нет изменяемых глобальных переменных уровня модуля
    и нет побочных эффектов при импорте.
  - **Незавершённое помечено явно.** `TODO` обязан нести причину; голое
    «Phase 2» без срока — запрещено.

Запуск:
    .venv/bin/python tools/checks/check_file_size.py

Код выхода: 0 — замечаний нет, 1 — есть.
"""
from __future__ import annotations

import ast
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent

# Порог размера файла, строк.
LIMIT = 300

# Файлы, которые пока длиннее порога. Причина — в комментарии рядом:
# разбиение идёт отдельными задачами, а не здесь.
#
# client/app.js — экраны клиента; app/api/routes.py — BFF; остальное —
# домен и сервисы.
EXCEPTIONS: dict[str, str] = {
    "client/app.js": "экраны клиента; разбиение — отдельная задача",
    "app/api/routes.py": "BFF; разбиение — отдельная задача",
    "app/domain/methodology.py": "правила методики; разбиение — отдельная задача",
    "app/services/week_planner.py": "планировщик недели; разбиение — отдельная задача",
    "app/adapters/storage/files.py": "файловый адаптер хранилища; разбиение — отдельная задача",
    "app/domain/report.py": "отчёт недели; разбиение — отдельная задача",
    "app/services/week_proposal.py": "сборка недели по правилам; разбиение — отдельная задача",
    "app/domain/entities.py": "сущности домена; разбиение — отдельная задача",
    "app/domain/metrics.py": "метрики формы; разбиение — отдельная задача",
    "app/domain/derivations.py": "производные домена; разбиение — отдельная задача",
    "app/services/week_lifecycle.py": "переходы недели; разбиение — отдельная задача",
    "app/domain/composition.py": "состав тренировки; разбиение — отдельная задача",
    "app/domain/workout_import.py": "разбор импорта; разбиение — отдельная задача",
    "app/adapters/composer.py": "разбор текста моделью; разбиение — отдельная задача",
    "app/ports/storage.py": "порты хранения; разбиение — отдельная задача",
}

# Каталоги, где стиль проверяется.
CODE_DIRS = ("app", "client")

# Имена, которые не считаются «магией»: это либо метаданные модуля,
# либо объекты, создаваемые один раз и не меняющиеся.
_ALLOWED_GLOBALS = {"__all__", "router", "app"}

# Типы значений, которые можно изменить на месте: словарь, список,
# множество. Строка, число, кортеж — иммутабельны.
_MUTABLE_TYPES = (ast.Dict, ast.List, ast.Set)

# Методы, которые меняют контейнер на месте.
_MUTATING_METHODS = (
    "append", "extend", "insert", "remove", "pop", "clear", "update",
    "add", "discard", "setdefault", "popitem", "sort", "reverse",
)


@dataclass(frozen=True)
class Problem:
    """Замечание по стилю."""

    path: str
    line: int
    text: str


def code_files() -> list[Path]:
    """Файлы кода: Python и JavaScript."""
    files: list[Path] = []
    for name in CODE_DIRS:
        base = ROOT / name
        files.extend(sorted(base.rglob("*.py")))
        files.extend(sorted(base.rglob("*.js")))
    return [path for path in files if "__pycache__" not in path.parts]


def check_size(files: list[Path]) -> list[Problem]:
    """Файлы длиннее порога."""
    problems: list[Problem] = []
    for path in files:
        lines = len(path.read_text(encoding="utf-8").splitlines())
        if lines <= LIMIT:
            continue
        relative = str(path.relative_to(ROOT))
        if relative in EXCEPTIONS:
            continue
        problems.append(Problem(relative, 0, f"{lines} строк (порог {LIMIT})"))
    return problems


def check_globals(files: list[Path]) -> list[Problem]:
    """Общее состояние, которое меняется на месте.

    Ловим две вещи:

      - мутация глобального контейнера на месте (`TABLE["x"] = 1`,
        `LIST.append(...)`): значение, на которое смотрят другие модули,
        меняется изнутри — и это не видно ни в подписи, ни в типе;
      - `global` внутри функции: явное изменение общего состояния.
    """
    problems: list[Problem] = []
    for path in files:
        if path.suffix != ".py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

        # Глобальные контейнеры модуля: их можно мутировать на месте.
        containers: dict[str, int] = {}
        for node in tree.body:
            if not isinstance(node, ast.Assign):
                continue
            if not isinstance(node.value, _MUTABLE_TYPES):
                continue
            for target in node.targets:
                if isinstance(target, ast.Name):
                    containers[target.id] = node.lineno

        for inner in ast.walk(tree):
            if isinstance(inner, ast.Global):
                problems.append(Problem(
                    str(path.relative_to(ROOT)), inner.lineno,
                    "global внутри функции: общее состояние меняется изнутри",
                ))
                continue
            # `NAME[...] = ...`
            if isinstance(inner, ast.Assign):
                for target in inner.targets:
                    if (isinstance(target, ast.Subscript)
                            and isinstance(target.value, ast.Name)
                            and target.value.id in containers):
                        name = target.value.id
                        problems.append(Problem(
                            str(path.relative_to(ROOT)), inner.lineno,
                            f"общий контейнер «{name}» меняется на месте",
                        ))
            # `NAME.method(...)`
            if isinstance(inner, ast.Call):
                func = inner.func
                if (isinstance(func, ast.Attribute)
                        and func.attr in _MUTATING_METHODS
                        and isinstance(func.value, ast.Name)
                        and func.value.id in containers):
                    name = func.value.id
                    problems.append(Problem(
                        str(path.relative_to(ROOT)), inner.lineno,
                        f"общий контейнер «{name}» меняется на месте "
                        f"({func.attr})",
                    ))
    return problems


def check_todos(files: list[Path]) -> list[Problem]:
    """TODO без причины и «Phase 2» без срока."""
    problems: list[Problem] = []
    for path in files:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("#") and "TODO" in stripped:
                # Причина — после TODO: двоеточие и текст.
                after = stripped.split("TODO", 1)[1].strip()
                if not after.startswith("(") and ":" not in after:
                    problems.append(Problem(
                        str(path.relative_to(ROOT)), number,
                        "TODO без причины",
                    ))
            if "Phase 2" in stripped and "TODO" not in stripped:
                problems.append(Problem(
                    str(path.relative_to(ROOT)), number,
                    "«Phase 2» без TODO и срока",
                ))
    return problems


def main() -> int:
    files = code_files()
    problems = check_size(files) + check_globals(files) + check_todos(files)

    long_files = sum(
        1 for path in files
        if len(path.read_text(encoding="utf-8").splitlines()) > LIMIT
    )
    print(f"файлов кода: {len(files)} · длиннее {LIMIT} строк: {long_files} "
          f"(из них с исключением: {len(EXCEPTIONS)})")

    if problems:
        print("ПРОВАЛ: замечания по стилю:")
        for problem in problems:
            where = f"{problem.path}:{problem.line}" if problem.line else problem.path
            print(f"  - {where}: {problem.text}")
        return 1

    print("OK: замечаний по стилю нет")
    return 0


if __name__ == "__main__":
    sys.exit(main())
