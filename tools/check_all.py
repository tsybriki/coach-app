#!/usr/bin/env python3
"""
check_all.py — единый гейт проекта: все проверки одной командой.

Один список проверок живёт здесь, а не расходится между CI и инструкцией
для агента. Иначе список проверок приходится править в трёх местах, и однажды
в одном из них забудут — и красный прогон пройдёт незамеченным.

Запуск:
    .venv/bin/python tools/check_all.py

Что проверяется:
  - стиль (ruff);
  - типы (mypy, strict);
  - тесты Python;
  - тесты клиента;
  - сборка артефактов из источников правды;
  - правила проекта: у каждого либо есть проверка, либо оно обеспечено
    конструкцией;
  - зависимости между слоями;
  - знание о физическом хранилище — только у адаптера;
  - покрытие инвариантов спецификации тестами;
  - документы не врут о коде;
  - достаточность тестов;
  - стиль кода: размер файла, общие контейнеры, незавершённое помечено;
  - инструменты, пишущие в живое состояние, требуют явного флага;
  - в репозитории нет планов и обещаний: документы описывают то, что есть.

Проверки детерминированы и быстрые: без сети и без «сейчас».

Интерпретатор берётся из `sys.executable`: локально это venv проекта, в CI —
системный Python. Путь к venv жёстко не пишем: на CI такого пути нет.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Интерпретатор, которым запущен гейт: и Python-проверки, и модули гейта.
PY = sys.executable


@dataclass(frozen=True)
class Step:
    """Одна проверка гейта: подпись, команда, пояснение при провале."""

    label: str
    command: tuple[str, ...]
    hint: str = ""


def _python_checks() -> tuple[Step, ...]:
    """Проверки Python: команда и её описание."""
    return (
        Step("стиль", (PY, "-m", "ruff", "check", "app", "tests", "tools/checks")),
        Step("типы", (PY, "-m", "mypy", "app", "tools/checks")),
        Step("тесты Python", (PY, "-m", "pytest", "-q")),
    )


def _node_checks() -> tuple[Step, ...]:
    """Проверки Node: команда и её описание."""
    return (Step("тесты клиента", ("npm", "test", "--silent")),)


def _project_checks() -> tuple[Step, ...]:
    """Проверки проекта: скрипты из tools/checks."""
    return (
        Step("правила проекта", (PY, "tools/checks/check_rules.py")),
        Step("зависимости между слоями", (PY, "tools/checks/layer_graph.py")),
        Step("утечки знания о хранилище",
             (PY, "tools/checks/check_storage_leaks.py")),
        Step("покрытие инвариантов",
             (PY, "tools/checks/check_invariant_coverage.py")),
        Step("документы против кода", (PY, "tools/checks/check_docs_vs_code.py")),
        Step("достаточность тестов", (PY, "tools/checks/check_test_coverage.py")),
        Step("стиль кода", (PY, "tools/checks/check_file_size.py")),
        Step("запись в живое состояние", (PY, "tools/checks/check_live_write.py")),
        Step("будущего нет", (PY, "tools/checks/check_no_future.py")),
    )


def _build_steps() -> tuple[Step, ...]:
    """Сборка артефактов из источников правды."""
    return (
        Step("сборка артефактов", (PY, "tools/build/build.py")),
    )


def all_steps() -> tuple[Step, ...]:
    """Полный список проверок гейта — в одном месте."""
    return _python_checks() + _node_checks() + _build_steps() + _project_checks()


def _missing_command(command: tuple[str, ...]) -> str | None:
    """Имя отсутствующей команды — если её нет в PATH."""
    program = command[0]
    if Path(program).is_absolute() or program == PY:
        return None
    if shutil.which(program) is None:
        return program
    return None


def run_step(step: Step) -> bool:
    """Одна проверка. Печатает подпись, результат и подсказку при провале."""
    missing = _missing_command(step.command)
    if missing is not None:
        print(f"  ✗ {step.label}: команда {missing!r} не найдена в PATH")
        print(f"    поставь {missing} и запусти гейт снова")
        return False

    result = subprocess.run(
        list(step.command), cwd=ROOT, capture_output=True, text=True
    )
    if result.returncode == 0:
        print(f"  ✓ {step.label}")
        return True

    print(f"  ✗ {step.label}")
    output = (result.stdout or "").strip()
    errors = (result.stderr or "").strip()
    if output:
        print(indent(output))
    if errors:
        print(indent(errors))
    if step.hint:
        print(f"    {step.hint}")
    return False


def indent(text: str) -> str:
    """Вывод проверки — с отступом, чтобы читался под списком."""
    return "\n".join(f"    {line}" for line in text.splitlines())


def main() -> int:
    print(f"== гейт Coach App ({ROOT}) ==")
    steps = all_steps()
    failed: list[str] = []

    for step in steps:
        if not run_step(step):
            failed.append(step.label)

    print()
    if failed:
        print(f"ПРОВАЛ: {len(failed)} из {len(steps)} проверок не прошли:")
        for label in failed:
            print(f"  - {label}")
        return 1

    print(f"ОК: все {len(steps)} проверок зелёные")
    return 0


if __name__ == "__main__":
    sys.exit(main())
