#!/usr/bin/env python3
"""
build.py — пересобрать все артефакты Coach App из источников правды.

Запуск:
    python3 tools/build/build.py

Источники правды (MD + данные + SVG):
  specs/domain/DOMAIN-SPEC.md        доменная модель
  specs/logical/LOGICAL.md            логический уровень
  specs/design/*.md                   дизайн контрактного и физического уровней

Производные (HTML):
  DOMAIN-SPEC.html                    рисуется из specs/domain/
  LOGICAL.html                        рисуется из specs/logical/
  DESIGN.html                         рисуется из specs/design/

Здесь только сборка. Проверки живут в `tools/check_all.py` — список проверок
должен быть в одном месте, иначе он разъедется с CI.
"""
from __future__ import annotations

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

STEPS = [
    ("логический уровень (MD)", ["tools/build/build_logical_md.py"]),
    ("дизайн (MD)", ["tools/build/build_design_md.py"]),
    ("доменная модель", ["tools/build/render_spec.py",
                          "specs/domain/DOMAIN-SPEC.md", "DOMAIN-SPEC.html"]),
    ("логический уровень", ["tools/build/render_logical.py",
                             "specs/logical/LOGICAL.md", "LOGICAL.html"]),
    ("дизайн", ["tools/build/render_design.py",
                "specs/design", "DESIGN.html"]),
    ("карта проекта", ["tools/build/render_context.py"]),
]


def run(args: list[str]) -> bool:
    r = subprocess.run([sys.executable] + args, cwd=ROOT, capture_output=True, text=True)
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    if out:
        print(out)
    if r.returncode != 0:
        print(f"  ОШИБКА: {' '.join(args)}\n{err}")
        return False
    return True


def main() -> int:
    print("== сборка HTML из MD ==")
    for label, args in STEPS:
        print(f"-- {label}")
        if not run(args):
            return 1

    print("\nготово")
    return 0


if __name__ == "__main__":
    sys.exit(main())
