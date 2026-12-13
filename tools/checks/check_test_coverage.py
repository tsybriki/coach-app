#!/usr/bin/env python3
"""
check_test_coverage.py — достаточность тестов.

Проблема: агент закрывает задачу по ощущению, и покрытие тихо разъезжается
с кодом. Никто не замечает, пока не сломается.

Что проверяется:

  1. **Каждый модуль домена, сервисов и адаптеров покрыт тестом** — по
     имени модуля в тестах.
  2. **Каждый клиентский модуль покрыт** — по имени файла в тестах.
  3. **Изменённые файлы покрыты** — если в рабочем дереве есть
     незакоммиченные изменения в коде, для них должен быть тест.
  4. **Каждый порт покрыт контрактным тестом** — контракт хранилища и
     контракт импорта проверяются отдельно от реализации.

Запуск:
    .venv/bin/python tools/checks/check_test_coverage.py

Код возврата: 0 — покрытия достаточно, 1 — есть пробелы.
"""
from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
APP = ROOT / "app"
CLIENT = ROOT / "client"
TESTS = ROOT / "tests"

# Каталоги приложения, где каждый модуль обязан быть покрыт тестом.
COVERED_DIRS = ("domain", "services", "adapters")

# Порты, у которых есть контрактный тест: контракт проверяется отдельно
# от реализации, иначе тест повторяет код.
#
# Значение — файл и слово, по которому порт в нём опознаётся. Слово не
# обязано совпадать с именем порта: контракт может проверяться через
# реализацию (адаптер — это и есть контракт для вызывающего).
CONTRACT_TESTS: dict[str, tuple[str, str]] = {
    "SeasonRepo": ("tests/contract/test_storage_contract.py", "SeasonRepo"),
    "FactRepo": ("tests/contract/test_storage_contract.py", "FactRepo"),
    "AthleteRepo": ("tests/contract/test_storage_contract.py", "AthleteRepo"),
    "MethodologyRepo": ("tests/contract/test_storage_contract.py", "MethodologyRepo"),
    "CommandLog": ("tests/contract/test_storage_contract.py", "CommandLog"),
    "DetailRepo": ("tests/contract/test_storage_contract.py", "DetailRepo"),
    # Контракт формата проверяется через порт: файл сверяется со схемой
    # до разбора. Схема ↔ домен — отдельный контракт, он в contract/.
    "FormatContract": ("tests/unit/test_import_contract.py", "SchemaContractAdapter"),
}


@dataclass(frozen=True)
class Gap:
    """Пробел в покрытии."""

    subject: str
    reason: str


def test_files() -> list[Path]:
    """Все файлы тестов."""
    return sorted(
        path for path in TESTS.rglob("*")
        if path.is_file() and path.suffix in (".py", ".mjs")
    )


def test_blob() -> str:
    """Всё содержимое тестов — одной строкой, чтобы искать по имени."""
    return "\n".join(path.read_text(encoding="utf-8") for path in test_files())


def python_modules() -> list[Path]:
    """Модули приложения, каждый из которых обязан быть покрыт."""
    modules: list[Path] = []
    for name in COVERED_DIRS:
        modules.extend(sorted((APP / name).glob("*.py")))
    return [path for path in modules if path.name != "__init__.py"]


def client_modules() -> list[Path]:
    """Клиентские модули."""
    return sorted(path for path in CLIENT.glob("*.js") if path.name != "sw.js")


def uncovered_modules(blob: str) -> list[Gap]:
    """Модули, которых нет в тестах."""
    gaps: list[Gap] = []
    for path in python_modules():
        stem = path.stem
        if stem not in blob:
            gaps.append(Gap(f"app/{path.parent.name}/{path.name}",
                            "модуль не упоминается в тестах"))
    for path in client_modules():
        if path.name not in blob:
            gaps.append(Gap(f"client/{path.name}", "файл не упоминается в тестах"))
    return gaps


def uncovered_contracts() -> list[Gap]:
    """Порты без контрактного теста."""
    gaps: list[Gap] = []
    for port, (contract, marker) in CONTRACT_TESTS.items():
        path = ROOT / contract
        if not path.exists():
            gaps.append(Gap(port, f"нет файла контракта {contract}"))
            continue
        text = path.read_text(encoding="utf-8")
        if marker not in text:
            gaps.append(Gap(port, f"порт не опознан в {contract} (ищем «{marker}»)"))
    return gaps


def changed_files() -> list[str]:
    """Незакоммиченные изменённые файлы кода."""
    result = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=ROOT, capture_output=True, text=True,
    )
    if result.returncode != 0:
        return []
    changed: list[str] = []
    for line in result.stdout.splitlines():
        if not line.strip():
            continue
        path = line[3:].strip()
        if path.startswith(("app/", "client/")) and (
            path.endswith(".py") or path.endswith(".js")
        ):
            changed.append(path)
    return changed


def uncovered_changes(blob: str) -> list[Gap]:
    """Изменённые файлы кода, для которых нет теста."""
    gaps: list[Gap] = []
    for path in changed_files():
        stem = Path(path).stem
        if stem not in blob:
            gaps.append(Gap(path, "изменён, но теста с таким именем нет"))
    return gaps


def main() -> int:
    blob = test_blob()
    gaps: list[Gap] = []
    gaps.extend(uncovered_modules(blob))
    gaps.extend(uncovered_contracts())
    gaps.extend(uncovered_changes(blob))

    total_modules = len(python_modules()) + len(client_modules())
    print(f"модулей под покрытием: {total_modules} · "
          f"портов с контрактом: {len(CONTRACT_TESTS)} · "
          f"изменённых файлов: {len(changed_files())}")

    if gaps:
        print("ПРОВАЛ: покрытия не хватает:")
        for gap in gaps:
            print(f"  - {gap.subject}: {gap.reason}")
        return 1

    print("OK: покрытия достаточно")
    return 0


if __name__ == "__main__":
    sys.exit(main())
