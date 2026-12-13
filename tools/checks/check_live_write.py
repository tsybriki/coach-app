#!/usr/bin/env python3
"""
check_live_write.py — инструмент, пишущий в живое состояние, требует флага.

Проблема: `tools/scripts/import_pipeline.py` по умолчанию пишет в боевое
хранилище `~/.local/share/coach-app`. Агент выполнит команду из README и
испортит сезон. Нигде это не написано.

Здесь правило становится проверкой: инструмент, который пишет в живое
хранилище, обязан требовать явного флага. Без флага — только dry-run.

Как определяется «пишет в живое»:

  - инструмент упоминает путь живого хранилища (`~/.local/share/coach-app`);
  - и при этом **не работает на копии**.

Работа на копии — это когда боевой каталог копируется во временный
(`copytree` + `mkdtemp`/`TemporaryDirectory`): живое хранилище при этом
только читается, а пишется в мусорку. Такие инструменты безопасны.

Флаги, которые считаются явным разрешением: `--apply`, `--live`.

Запуск:
    .venv/bin/python tools/checks/check_live_write.py

Код выхода: 0 — все опасные инструменты защищены, 1 — есть дыра.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
SCRIPTS = ROOT / "tools" / "scripts"

# Путь живого хранилища: инструмент с ним в коде — опасный. Путь может
# быть записан слитно («share/coach-app») или по сегментам
# (Path.home() / ".local" / "share" / "coach-app") — ловим оба.
LIVE_TOKENS = ("share", "coach-app")

# Флаги, которыми пользователь разрешает запись.
ALLOW_FLAGS = ("apply", "live")


def is_live_marker(text: str) -> bool:
    """Упоминает ли файл путь живого хранилища."""
    compact = text.replace('"', "").replace("'", "").replace(" ", "")
    joined = compact.replace("/\\", "/")
    if "share/coach-app" in joined:
        return True
    # Путь по сегментам: все куски пути присутствуют рядом в коде.
    return all(token in text for token in LIVE_TOKENS)


def flag_names(tree: ast.AST) -> set[str]:
    """Длинные флаги, объявленные через argparse."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute):
            continue
        if func.attr not in ("add_argument", "argument"):
            continue
        for argument in node.args:
            if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                names.add(argument.value.lstrip("-").replace("-", "_"))
    return names


def has_allow_flag(tree: ast.AST) -> bool:
    """Есть ли флаг, разрешающий запись."""
    return bool(flag_names(tree) & set(ALLOW_FLAGS))


def works_on_copy(text: str) -> bool:
    """Работает ли инструмент на копии боевого хранилища.

    Копия делается так: боевой каталог копируется во временный, и дальше
    работа идёт с копией. Живое хранилище при этом только читается.
    """
    copies = "copytree" in text
    temporary = "mkdtemp" in text or "TemporaryDirectory" in text
    return copies and temporary


def main() -> int:
    if not SCRIPTS.exists():
        print(f"нет каталога: {SCRIPTS}", file=sys.stderr)
        return 2

    dangerous: list[tuple[Path, str]] = []
    unguarded: list[tuple[Path, str]] = []
    guarded: list[tuple[Path, str]] = []

    for path in sorted(SCRIPTS.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        if not is_live_marker(text):
            continue
        tree = ast.parse(text, filename=str(path))
        flags = " ".join(sorted(flag_names(tree)))
        if has_allow_flag(tree):
            # Явный флаг есть — запись разрешена намеренно.
            guarded.append((path, flags))
            continue
        if works_on_copy(text):
            # Флага нет, но инструмент работает на копии: живое не пишет.
            guarded.append((path, flags or "нет флагов, работа на копии"))
            continue
        dangerous.append((path, flags))
        unguarded.append((path, flags or "нет флагов"))

    print(f"инструментов в tools/scripts: {len(list(SCRIPTS.glob('*.py')))} · "
          f"защищены: {len(guarded)} · дыры: {len(unguarded)}")
    for path, flags in guarded:
        print(f"  ✓ {path.name}: {flags}")
    for path, flags in dangerous:
        print(f"  ✗ {path.name}: флаги {flags or 'нет'}")

    if unguarded:
        print("\nПРОВАЛ: инструмент пишет в живое состояние без явного флага:")
        for path, flags in unguarded:
            print(f"  - {path.name}: {flags}")
        print("\nКак чинить: запись в живое хранилище — только по флагу")
        print("  (--apply), иначе dry-run с отчётом.")
        return 1

    print("\nOK: запись в живое состояние требует явного флага")
    return 0


if __name__ == "__main__":
    sys.exit(main())
