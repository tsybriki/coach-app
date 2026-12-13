#!/usr/bin/env python3
"""
layer_graph.py — зависимости между слоями идут только вниз.

Проверяет не текст правила, а сам граф импортов: строит его из кода и ищет
рёбра, которые запрещены. Правило в конституции — короткая строка, ссылающаяся
на этот файл; здесь живёт истина.

Слои, снизу вверх:

    domain  ←  ports  ←  services  ←  api

`adapters` — реализации портов: они смотрят вниз (в порты и домен) и не
знают про верхние слои.

Запрещённые рёбра:

  domain    → ports, services, adapters, api
  ports     → services, adapters, api
  services  → adapters, api
  adapters  → services, api

Разрешённые:

  api       → services, ports, domain, adapters
             (api — корень сборки: он и создаёт адаптеры, и говорит на
              языке домена в ответах; это осознанное решение, а не утечка)

Запуск:
    .venv/bin/python tools/checks/layer_graph.py

Код выхода: 0 — рёбер вверх нет, 1 — есть.
"""
from __future__ import annotations

import ast
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
APP = ROOT / "app"

# Слой пакета внутри app/ → имя слоя.
LAYERS = ("domain", "ports", "services", "adapters", "api")

# Куда какой слой может смотреть. «api» внизу списка — самый верх.
ALLOWED: dict[str, frozenset[str]] = {
    "domain": frozenset({"domain"}),
    "ports": frozenset({"ports", "domain"}),
    "services": frozenset({"services", "ports", "domain"}),
    "adapters": frozenset({"adapters", "ports", "domain"}),
    "api": frozenset({"api", "services", "ports", "domain", "adapters"}),
}

# Модули верхнего слоя (api/main.py) — вне списка слоёв.
TOP_LEVEL = {"main"}


def layer_of(path: Path) -> str | None:
    """Слой модуля по его пути внутри app/."""
    parts = path.relative_to(APP).parts
    if not parts:
        return None
    first = parts[0]
    if first in LAYERS:
        return first
    if parts[0].removesuffix(".py") in TOP_LEVEL:
        return "api"
    return None


def imported_modules(tree: ast.AST) -> set[str]:
    """Модули app.*, на которые ссылается файл."""
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.module and node.module.startswith("app"):
                found.add(node.module)
                for alias in node.names:
                    # `from app.adapters.fit import parse_fit` → app.adapters.fit
                    found.add(f"{node.module}.{alias.name}")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("app"):
                    found.add(alias.name)
    return found


def target_layer(module: str, source_layer: str) -> str | None:
    """Слой, в который попадает импорт."""
    parts = module.split(".")
    if len(parts) < 2:
        return None
    candidate = parts[1]
    if candidate in LAYERS:
        return candidate
    if parts[0] == "app" and len(parts) >= 2 and parts[1].removesuffix(".py") in TOP_LEVEL:
        return "api"
    return None


def collect_edges() -> list[tuple[str, str, Path, str]]:
    """Рёбра графа: (слой-источник, слой-цель, файл, строка импорта)."""
    edges: list[tuple[str, str, Path, str]] = []
    for path in sorted(APP.rglob("*.py")):
        source_layer = layer_of(path)
        if source_layer is None:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for module in sorted(imported_modules(tree)):
            dest = target_layer(module, source_layer)
            if dest is None or dest == source_layer:
                continue
            edges.append((source_layer, dest, path, module))
    return edges


def forbidden_edges(
    edges: list[tuple[str, str, Path, str]],
) -> list[tuple[str, str, Path, str]]:
    """Рёбра, которые идут вверх или вбок."""
    return [
        edge for edge in edges if edge[1] not in ALLOWED[edge[0]]
    ]


def main() -> int:
    edges = collect_edges()
    bad = forbidden_edges(edges)

    by_layer: dict[tuple[str, str], int] = defaultdict(int)
    for source, dest, _, _ in edges:
        by_layer[(source, dest)] += 1

    print("граф зависимостей:")
    for (source, dest), count in sorted(by_layer.items()):
        mark = "  ←" if dest not in ALLOWED[source] else ""
        print(f"  {source:10} → {dest:10} {count:3}{mark}")

    if bad:
        print("\nПРОВАЛ: зависимости идут не вниз:")
        for source, dest, path, module in bad:
            relative = path.relative_to(ROOT)
            print(f"  - {source} → {dest}: {relative} импортирует {module}")
        print("\nКак чинить: верхний слой не знает о нижнем.")
        print("  - services не импортируют adapters: нужен порт вместо адаптера;")
        print("  - ports и domain не знают ни о каких хранилищах;")
        print("  - adapters не знают про services и api.")
        return 1

    print("\nOK: зависимости идут только вниз")
    return 0


if __name__ == "__main__":
    sys.exit(main())
