#!/usr/bin/env python3
"""
check_rules.py — у каждого правила проекта есть проверка, и наоборот.

Проблема: правило, написанное текстом, не исполняется. Оно остаётся в
конституции, пока про него помнят, и тихо протухает — как числа в
документах.

Здесь две проверки:

  1. Каждое правило `.hermes.md` либо обеспечено конструкцией (помечено
     так), либо на него есть проверка в `tools/checks/`.
  2. Каждая проверка в `tools/checks/` отвечает на правило конституции.
     Проверка без правила — тоже расхождение: она защищает то, чего
     проект не обещал.

Формат в `.hermes.md`:

    1. **Слои не смотрят друг на друга выше.** ...
       *Проверка:* tools/checks/layer_graph.py

    7. **Тест сначала красный.** ...
       *Обеспечено:* конструкцией — тест обязан падать, иначе он не проверяет.

Запуск:
    .venv/bin/python tools/checks/check_rules.py

Код выхода: 0 — расхождений нет, 1 — есть.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
CONSTITUTION = ROOT / ".hermes.md"
CHECKS_DIR = ROOT / "tools" / "checks"

# Правило в конституции: номер, заголовок, строки после него.
RULE_PATTERN = re.compile(r"^(\d+)\. \*\*(.+?)\*\*", re.M)
CHECK_LINE = re.compile(r"^\s*\*Проверка:\*\s*(\S+)", re.M)
CONSTRUCTION_LINE = re.compile(r"^\s*\*Обеспечено:\*", re.M)


@dataclass(frozen=True)
class Rule:
    """Правило конституции."""

    number: int
    title: str
    check: str | None
    construction: bool


def parse_constitution(text: str) -> list[Rule]:
    """Правила конституции: номер, заголовок, проверка, обеспечение."""
    matches = list(RULE_PATTERN.finditer(text))
    rules: list[Rule] = []
    for index, match in enumerate(matches):
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[start:end]
        check = CHECK_LINE.search(body)
        rules.append(Rule(
            number=int(match.group(1)),
            title=match.group(2),
            check=check.group(1) if check else None,
            construction=bool(CONSTRUCTION_LINE.search(body)),
        ))
    return rules


def check_files() -> set[str]:
    """Проверки в tools/checks/ — относительные пути от корня."""
    return {
        f"tools/checks/{path.name}"
        for path in CHECKS_DIR.glob("*.py")
        if not path.name.startswith("_")
    }


def main() -> int:
    if not CONSTITUTION.exists():
        print(f"нет файла: {CONSTITUTION}", file=sys.stderr)
        return 2

    rules = parse_constitution(CONSTITUTION.read_text(encoding="utf-8"))
    if not rules:
        print("в конституции не найдено ни одного правила", file=sys.stderr)
        return 2

    available = check_files()
    problems: list[str] = []
    claimed: set[str] = set()

    for rule in rules:
        number = rule.number
        title = rule.title
        check = rule.check
        construction = rule.construction

        if check and construction:
            problems.append(
                f"правило {number} («{title}»): указано и проверка, и обеспечение "
                "конструкцией — что-то одно"
            )
            continue
        if not check and not construction:
            problems.append(
                f"правило {number} («{title}»): нет ни проверки, ни обеспечения "
                "конструкцией — правило без механизма"
            )
            continue
        if check:
            claimed.add(check)
            if check not in available:
                problems.append(
                    f"правило {number} («{title}»): проверка {check} не найдена "
                    f"в tools/checks/"
                )

    for orphan in sorted(available - claimed):
        problems.append(f"проверка {orphan} не отвечает ни на одно правило")

    print(f"правил: {len(rules)} · проверок в tools/checks: {len(available)}")
    if problems:
        print("ПРОВАЛ: правила и проверки расходятся:")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    print("OK: у каждого правила есть механизм, у каждой проверки — правило")
    return 0


if __name__ == "__main__":
    sys.exit(main())
