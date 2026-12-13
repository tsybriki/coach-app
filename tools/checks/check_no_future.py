#!/usr/bin/env python3
"""
check_no_future.py — в репозитории нет планов и обещаний.

Проблема: план работ, «готово, когда», списки несуществующих команд и отложенные
решения протухают быстрее, чем их читают. Через полгода файл врёт: он говорит,
что чего-то нет, хотя это уже есть, или обещает то, чего не будет.

Правило простое: в репозитории описывают **то, что есть**. Планы живут в
задачах, а не в файлах.

Что проверяется:

  1. **Нет плана работ** — заголовков «план работ», «порядок работ» и
     разделов «Этап N ·» в документах.
  2. **Нет критериев готовности** — строк «готово, когда».
  3. **Нет отложенного** — «отложено», «когда понадобится», «вернётся позже».
  4. **Нет несуществующих команд** — упоминаний команд, которых нет в
     `CommandType`.

Запуск:
    .venv/bin/python tools/checks/check_no_future.py

Код выхода: 0 — будущего в репозитории нет, 1 — есть.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent

# Документы, где ищем следы будущего.
#
# Производные файлы (DESIGN.md, *.html) не проверяем: их собирает
# `tools/build/build.py` из исходников, и правка исходника убирает след
# оттуда сама.
DOC_DIRS = (ROOT / "specs" / "design", ROOT / "specs" / "domain",
            ROOT / "specs" / "logical")
DOC_FILES = (
    ROOT / "README.md",
    ROOT / ".hermes.md",
    ROOT / "AGENTS.md",
    ROOT / "CONTEXT.md",
    ROOT / ".hermes" / "project-memory.md",
)

# Следы будущего: шаблон → что это значит.
#
# Шаблоны должны быть точными: слово «осталось» в рассказе о меню — не
# будущее, а описание того, как выглядит меню. Поэтому ищем не отдельные
# слова, а конструкции, которые обещают работу.
FUTURE_MARKERS: tuple[tuple[str, str], ...] = (
    (r"\*\*Готово,\s*когда", "критерий готовности"),
    (r"^#{1,3}\s*Этап\s+\d", "этап плана"),
    (r"^\s*#{1,3}\s*Этап\s+\d", "этап плана"),
    (r"^#\s*\d+\s*·\s*План\s+работ", "план работ"),
    (r"^#{1,3}\s*Порядок\s+работ\s+и\s+зависимости", "порядок работ"),
    (r"^#{1,3}\s*Что\s+(осталось\s+)?отложено", "отложенное решение"),
    (r"^\|\s*Отложено\s*\|", "отложенное решение"),
    (r"\*\*Когда\s+вернуться\s+к\s+вопросу", "обещание вернуться"),
    (r"Когда\s+появится\s+внешний\s+доступ", "обещание вернуться"),
    (r"Когда\s+понадобится\s+доступ", "обещание вернуться"),
    (r"когда\s+понадобится\s+доступ\s+извне", "обещание вернуться"),
    (r"^\*\*Что\s+оставляем\s+на\s+будущее", "будущее"),
    (r"^\*\*Что\s+осталось\s+за\s+рамками", "недоделанное"),
    (r"^-\s*Осталось:", "недоделанное"),
    (r"^#{1,3}\s*Что\s+осталось\s+открытым", "недоделанное"),
    (r"Отдельная\s+задача,\s+когда\s+понадобится", "будущее"),
)

# Слова, которые в этих файлах законны: они описывают устройство, а не
# обещание работы.
ALLOWED: dict[Path, tuple[str, ...]] = {}


@dataclass(frozen=True)
class Finding:
    """След будущего в документе."""

    path: str
    line: int
    text: str
    kind: str


# Производные файлы: их собирает tools/build/build.py из исходников.
# Правка исходника убирает след оттуда сама — проверять нечего.
DERIVED = {
    "DESIGN.md",
    "LOGICAL.md",
    "DOMAIN.md",
}


def doc_files() -> list[Path]:
    """Все документы под проверкой."""
    files: list[Path] = []
    for path in DOC_FILES:
        if path.exists():
            files.append(path)
    for directory in DOC_DIRS:
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*.md")):
            if path.name in DERIVED:
                continue
            files.append(path)
    return files


def check_future_markers(files: list[Path]) -> list[Finding]:
    """Следы будущего в тексте."""
    findings: list[Finding] = []
    for path in files:
        if path.suffix != ".md":
            continue
        allowed = ALLOWED.get(path, ())
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for pattern, kind in FUTURE_MARKERS:
                if not re.search(pattern, line, re.M | re.I):
                    continue
                if any(word in line for word in allowed):
                    continue
                findings.append(Finding(
                    str(path.relative_to(ROOT)), number, line.strip()[:90], kind
                ))
                break
    return findings


def command_types() -> set[str]:
    """Команды, объявленные в домене."""
    enums = ROOT / "app" / "domain" / "enums.py"
    if not enums.exists():
        return set()
    text = enums.read_text(encoding="utf-8")
    block = re.search(r"class CommandType\(StrEnum\):(.*?)(?=\n\nclass |\Z)", text, re.S)
    if not block:
        return set()
    return set(re.findall(r'=\s*"([a-z_]+)"', block.group(1)))


def check_missing_commands(files: list[Path]) -> list[Finding]:
    """Упоминания команд, которых нет в `CommandType`."""
    types = command_types()
    if not types:
        return []
    findings: list[Finding] = []
    # Ищем только команды BFF: у них есть префиксы set_/decide_/place_/edit_/
    # unplace_/update_/override_. Доменные set_reps и set_blocks — не
    # команды, поэтому их имена в список не попадают.
    pattern = re.compile(
        r"`(set_(slots|plan|goal|equipment|gate_result)|decide_gate|place_unplaced|"
        r"edit_actual|unplace_request|update_athlete|override_slots|import_state)`"
    )
    for path in files:
        if path.suffix != ".md":
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in pattern.finditer(line):
                name = match.group(1)
                if name not in types:
                    findings.append(Finding(
                        str(path.relative_to(ROOT)), number, name,
                        "команда не объявлена в CommandType",
                    ))
    return findings


def main() -> int:
    files = doc_files()
    findings = check_future_markers(files) + check_missing_commands(files)

    print(f"документов под проверкой: {len(files)} · "
          f"команд в домене: {len(command_types())}")

    if findings:
        print("ПРОВАЛ: в репозитории осталось будущее:")
        for finding in findings:
            print(f"  - {finding.path}:{finding.line} [{finding.kind}] {finding.text}")
        print("\nВ репозитории описывают то, что есть. Планы живут в задачах.")
        return 1

    print("OK: будущего в репозитории нет")
    return 0


if __name__ == "__main__":
    sys.exit(main())
