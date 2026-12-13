# CONTEXT.md — карта проекта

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

## Каталоги

- `app/` — Код приложения.
- `client/` — PWA-клиент: экраны, офлайн-кэш, очередь команд.
- `tests/` — Тесты: unit, api, contract, client.
- `specs/` — Источники правды: домен, логика, дизайн.
- `tools/` — Гейт, сборка, проверки, одноразовые скрипты.
- `reference/daniels/` — Справочник методики: таблицы Дэниэлса и программа тренировок.
- `deploy/` — Юнит systemd для боевого сервиса.
- `legacy/` — Черновики прошлых редакций — для истории.

## Слои кода

Зависимости идут только вниз: `api → services → ports → domain`.
Адаптеры реализуют порты. Проверяет `tools/checks/layer_graph.py`.

### `app/domain/` — Сущности, правила, производные. Ноль I/O: ни файлов, ни сети, ни времени.

- `composition.py` — 594 строк
- `derivations.py` — 626 строк
- `entities.py` — 703 строк
- `enums.py` — 168 строк
- `feedback.py` — 293 строк
- `key_work.py` — 282 строк
- `methodology.py` — 1482 строк
- `metrics.py` — 653 строк
- `report.py` — 819 строк
- `session_name.py` — 221 строк
- `slot_rules.py` — 73 строк
- `workout_import.py` — 395 строк
- `workout_import_batch.py` — 156 строк
- `workout_types.py` — 243 строк

### `app/ports/` — Контракты внешнего мира: хранилище, активности, нарратор, часы.

- `external.py` — 126 строк
- `storage.py` — 344 строк

### `app/services/` — Сценарии: связывают правила и контракты. Считают, решают, применяют команды.

- `assessment.py` — 165 строк
- `composer.py` — 148 строк
- `detail_import.py` — 89 строк
- `form_metrics.py` — 112 строк
- `goal_feasibility.py` — 183 строк
- `import_replace.py` — 84 строк
- `week_lifecycle.py` — 605 строк
- `week_planner.py` — 1431 строк
- `week_proposal.py` — 810 строк
- `workout_import_service.py` — 233 строк

### `app/adapters/` — Реализации контрактов. Здесь живёт знание о форматах: файлы, сеть, ответы Garmin.

- `composer.py` — 385 строк
- `contract.py` — 157 строк
- `daniels.py` — 219 строк
- `fit.py` — 287 строк
- `garmin.py` — 163 строк

### `app/api/` — BFF: маршруты, форматы ответов, команды, SSE. Собирает зависимости.

- `dependencies.py` — 250 строк
- `install.py` — 46 строк
- `routes.py` — 1939 строк

## Спецификации

Источник правды — MD. HTML — производная, собирается из MD.

- `specs/design/00-index.md`
- `specs/design/01-контракты.md`
- `specs/design/02-хранилище.md`
- `specs/design/03-BFF.md`
- `specs/design/04-хостинг.md`
- `specs/design/05-клиент.md`
- `specs/design/06-адаптеры.md`
- `specs/design/07-реализация.md`
- `specs/design/08-развилки.md`
- `specs/design/09-импорт-тренировок.md`
- `specs/domain/DOMAIN-SPEC.md` — доменная модель, источник правды о сущностях и инвариантах
- `specs/logical/logical.json` — логический уровень: подсистемы, взаимодействия, развилки

Собирается:

```
.venv/bin/python tools/build/build.py
```

Даёт `DOMAIN-SPEC.html`, `LOGICAL.html`, `DESIGN.html`.

## Проверки

Единый гейт — одна команда:

```
.venv/bin/python tools/check_all.py
```

Список проверок живёт в `tools/check_all.py`: он не расходится с CI —
тот зовёт ту же команду.

| Проверка | Что проверяет |
|---|---|
| `tools/checks/check_docs_vs_code.py` | документы не врут о коде |
| `tools/checks/check_file_size.py` | размер файла, общие контейнеры, незавершённое помечено |
| `tools/checks/check_invariant_coverage.py` | каждый инвариант спецификации покрыт тестом |
| `tools/checks/check_live_write.py` | запись в живое хранилище — только по явному флагу |
| `tools/checks/check_no_future.py` | в репозитории нет планов и обещаний |
| `tools/checks/check_rules.py` | у каждого правила есть механизм, у каждой проверки — правило |
| `tools/checks/check_storage_leaks.py` | знание о физическом хранилище — только у адаптера |
| `tools/checks/check_test_coverage.py` | модули и изменённые файлы покрыты тестами |
| `tools/checks/count_spec.py` | счётчики спецификации совпадают с фактическими |
| `tools/checks/layer_graph.py` | зависимости между слоями идут только вниз |

## Команды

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
COACH_APP_DATA=~/.local/share/coach-app \
  .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8443 \
  --ssl-keyfile ~/.local/share/coach-app/tls/key.pem \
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
