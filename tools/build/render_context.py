#!/usr/bin/env python3
"""
render_context.py — собрать CONTEXT.md: карта проекта из кода.

Карта меняется вместе с кодом. Написанная руками, она протухает молча:
агент читает «здесь 15 модулей», а их уже 17. Поэтому карта генерируется: её
нельзя расхватить с кодом, потому что её собирает сам код.

Что в карте:

  - что это за проект и что за контур данных;
  - слои кода и что в каждом;
  - где спецификации и что из них собирается;
  - где проверки и что каждая проверяет;
  - команды: гейт, сборка, тесты, запуск.

Запуск:
    .venv/bin/python tools/build/render_context.py

Пишет: CONTEXT.md в корне репозитория.
"""
from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = Path(os.path.dirname(os.path.dirname(HERE)))

# Слои приложения: каталог → описание.
LAYERS = (
    ("domain", "Сущности, правила, производные. Ноль I/O: ни файлов, ни сети, ни времени."),
    ("ports", "Контракты внешнего мира: хранилище, активности, нарратор, часы."),
    ("services", "Сценарии: связывают правила и контракты. Считают, решают, применяют команды."),
    ("adapters", "Реализации контрактов. Здесь живёт знание о форматах: файлы, сеть, ответы Garmin."),
    ("api", "BFF: маршруты, форматы ответов, команды, SSE. Собирает зависимости."),
)

# Что лежит в каталогах верхнего уровня.
TOP_DIRS = (
    ("app", "Код приложения."),
    ("client", "PWA-клиент: экраны, офлайн-кэш, очередь команд."),
    ("tests", "Тесты: unit, api, contract, client."),
    ("specs", "Источники правды: домен, логика, дизайн."),
    ("tools", "Гейт, сборка, проверки, одноразовые скрипты."),
    ("reference/daniels", "Справочник методики: таблицы Дэниэлса и программа тренировок."),
    ("deploy", "Юнит systemd для боевого сервиса."),
    ("legacy", "Черновики прошлых редакций — для истории."),
)


def module_names(directory: Path) -> list[str]:
    """Модули каталога (без `__init__`)."""
    if not directory.is_dir():
        return []
    return sorted(
        path.stem for path in directory.glob("*.py") if path.stem != "__init__"
    )


def count_lines(path: Path) -> int:
    """Строк в файле."""
    try:
        return len(path.read_text(encoding="utf-8").splitlines())
    except OSError:
        return 0


def layer_section() -> str:
    """Раздел про слои кода."""
    lines: list[str] = ["## Слои кода", ""]
    lines.append("Зависимости идут только вниз: `api → services → ports → domain`.")
    lines.append("Адаптеры реализуют порты. Проверяет `tools/checks/layer_graph.py`.")
    lines.append("")
    for name, description in LAYERS:
        modules = module_names(ROOT / "app" / name)
        lines.append(f"### `app/{name}/` — {description}")
        lines.append("")
        if not modules:
            lines.append("_пусто_")
            lines.append("")
            continue
        for module in modules:
            path = ROOT / "app" / name / f"{module}.py"
            lines.append(f"- `{module}.py` — {count_lines(path)} строк")
        lines.append("")
    return "\n".join(lines)


def specs_section() -> str:
    """Раздел про спецификации."""
    lines = [
        "## Спецификации",
        "",
        "Источник правды — MD. HTML — производная, собирается из MD.",
        "",
    ]
    design = ROOT / "specs" / "design"
    for path in sorted(design.glob("*.md")):
        if path.name == "DESIGN.md":
            continue
        lines.append(f"- `specs/design/{path.name}`")
    lines.append("- `specs/domain/DOMAIN-SPEC.md` — доменная модель, источник правды о сущностях и инвариантах")
    lines.append("- `specs/logical/logical.json` — логический уровень: подсистемы, взаимодействия, развилки")
    lines.append("")
    lines.append("Собирается:")
    lines.append("")
    lines.append("```")
    lines.append(".venv/bin/python tools/build/build.py")
    lines.append("```")
    lines.append("")
    lines.append("Даёт `DOMAIN-SPEC.html`, `LOGICAL.html`, `DESIGN.html`.")
    lines.append("")
    return "\n".join(lines)


def checks_section() -> str:
    """Раздел про проверки: какая что проверяет."""
    lines = [
        "## Проверки",
        "",
        "Единый гейт — одна команда:",
        "",
        "```",
        ".venv/bin/python tools/check_all.py",
        "```",
        "",
        "Список проверок живёт в `tools/check_all.py`: он не расходится с CI —",
        "тот зовёт ту же команду.",
        "",
        "| Проверка | Что проверяет |",
        "|---|---|",
    ]
    descriptions = {
        "check_rules.py": "у каждого правила есть механизм, у каждой проверки — правило",
        "layer_graph.py": "зависимости между слоями идут только вниз",
        "check_storage_leaks.py": "знание о физическом хранилище — только у адаптера",
        "check_invariant_coverage.py": "каждый инвариант спецификации покрыт тестом",
        "check_docs_vs_code.py": "документы не врут о коде",
        "check_test_coverage.py": "модули и изменённые файлы покрыты тестами",
        "check_file_size.py": "размер файла, общие контейнеры, незавершённое помечено",
        "check_live_write.py": "запись в живое хранилище — только по явному флагу",
        "check_no_future.py": "в репозитории нет планов и обещаний",
        "count_spec.py": "счётчики спецификации совпадают с фактическими",
    }
    checks_dir = ROOT / "tools" / "checks"
    for path in sorted(checks_dir.glob("*.py")):
        if path.name.startswith("_"):
            continue
        description = descriptions.get(path.name, "")
        lines.append(f"| `tools/checks/{path.name}` | {description} |")
    lines.append("")
    return "\n".join(lines)


def dirs_section() -> str:
    """Раздел про каталоги верхнего уровня."""
    lines = ["## Каталоги", ""]
    for name, description in TOP_DIRS:
        path = ROOT / name
        if not path.exists():
            continue
        lines.append(f"- `{name}/` — {description}")
    lines.append("")
    return "\n".join(lines)


def commands_section() -> str:
    """Раздел с командами."""
    return """## Команды

```
.venv/bin/python tools/check_all.py      # гейт: всё сразу
.venv/bin/python -m pytest                # тесты Python
npm test                                   # тесты клиента
.venv/bin/python -m mypy app tools/checks # типы, strict
.venv/bin/python -m ruff check app tests tools/checks
.venv/bin/python tools/build/build.py     # сборка артефактов
```

Запуск сервиса:

```
COACH_APP_DATA=~/.local/share/coach-app \\
  .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8443 \\
  --ssl-keyfile ~/.local/share/coach-app/tls/key.pem \\
  --ssl-certfile ~/.local/share/coach-app/tls/cert.pem
```

## Границы

- **Живое хранилище** `~/.local/share/coach-app` — состояние сезона. Пишет
  только по флагу `--apply`.
- **Пайплайн** `~/coach` и **`~/projects/garmin_tools`** — отдельные
  репозитории, сюда не пишем.
- **Ключи и сертификаты** — в каталоге данных, не в репозитории.
- **Боевой сервис** работает прямо из рабочего дерева: рестарт — только по
  команде Кирилла.
"""


def main() -> int:
    header = f"""# CONTEXT.md — карта проекта

Файл, который читает агент, впервые открывший репозиторий. Отвечает на
вопросы «что это», «где что лежит», «как проверить» и «что менять нельзя».

**Карта генерируется**: `.venv/bin/python tools/build/render_context.py`.
Поэтому она не может разойтись с кодом — её собирает сам код.

## Что это

Coach App — приложение-тренер: операционный контур тренировочного
процесса. Домен и правила — в `specs/`, код — в `app/`, клиент — в
`client/`.

Состояние приложения — в `~/.local/share/coach-app`, не в репозитории.
Данные лежат в файловом адаптере; знание о формате хранения — только у
него.

Правила проекта — в `.hermes.md`. Порядок работы для агента — в
`AGENTS.md`. Принятые решения и грабли — в `.hermes/project-memory.md`.
"""

    body = "\n".join([
        header,
        dirs_section(),
        layer_section(),
        specs_section(),
        checks_section(),
        commands_section(),
    ])

    out = ROOT / "CONTEXT.md"
    out.write_text(body, encoding="utf-8")
    print(f"written: {out} ({len(body)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
