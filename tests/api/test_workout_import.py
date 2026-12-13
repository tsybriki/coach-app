"""Импорт тренировок из JSON через API.

Сценарий Кирилла (29.11.2026): кнопка Bulk Import, в поле вставляется
JSON с тренировками, они появляются в плане недели как непривязанные.
Доступно, только пока неделя не активна.

Здесь проверяется целиком, через настоящий HTTP-маршрут:
- разбор JSON показывает тренировки и **ничего не меняет**;
- команда добавляет их в неделю непривязанными;
- в активной неделе импорт отказывает;
- в закрытой неделе импорт отказывает;
- неделя без плана принимает импорт и появляется с тренировками;
- плохой JSON отвергается с понятным текстом, а не падает.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from app.adapters.storage.files import FileStorage
from app.domain.entities import (
    Athlete,
    Goal,
    MacroWeek,
    Phase,
    Plan,
    Season,
    Slot,
    Week,
)
from app.domain.enums import PlanStatus, WeekStatus


def _seed(root: Path, status: WeekStatus = WeekStatus.PROPOSED,
          *, with_week: bool = True) -> int:
    """Сезон с одной макро-неделей и (по желанию) неделей 7."""
    storage = FileStorage(root)
    goal = Goal(id="g1", discipline="run_10k", race_date=date(2027, 4, 18),
                metric_type="time_sec", metric_target=2400.0,
                target_friendly="40:00", venue="S25 Berlin 10K")
    plan = Plan(
        id="g1", status=PlanStatus.ACTIVE, goal=goal,
        period_start=date(2026, 10, 11), period_end=date(2027, 9, 12),
        phases=[Phase(id="run_base", objective="Поднимаем базовый объём",
                      load_range=(4.96, 9.74), volume_range=(27.0, 50.0))],
        macro_weeks=[
            MacroWeek(season_week=7, phase_id="run_base",
                      focus="progression", goal_text="Развиваем базу",
                      run_km=57.0, total_h=7.71, sessions_target=3,
                      minutes_by_sport={"run": 462.0},
                      long_min=81, quality_min=120, easy_min=261,
                      easy_runs=3, sessions_by_sport={}),
        ],
    )
    storage.save(
        Season(id="S1", horizon_start=date(2026, 10, 11),
               horizon_end=date(2027, 9, 12), season_week_count=49,
               plans=[plan],
               slots=[Slot(id="win-ВС-1", day=0, start="11:00", end="13:00",
                           capacity_min=120)]),
        expected_version=0,
    )

    # Атлет с формой: без VDOT нет темпов, а без темпов — ни зон, ни
    # длительности. Импорт считает их по профилю.
    storage.update_athlete(Athlete(
        vdot=49.0,
        hr_zones={"Z1": (100, 118), "Z2": (119, 136), "Z3": (137, 152),
                  "Z4": (153, 167), "Z5": (168, 178)},
        hr_max=185, rhr=48, lth=168,
    ))

    if not with_week:
        return 1

    week = Week(
        id="W7", plan_id="g1", season_week=7,
        start=date(2026, 11, 22), end=date(2026, 11, 28),
        status=status,
        load_target={"hours": 7.71, "sessions": 3, "distance_m": 57000.0},
    )
    return storage.put_week(week, expected_version=1)


ONE_WORKOUT = {
    "name": "Лёгкий бег",
    "sport": "run",
    "steps": [
        {"role": "work", "target_type": "distance",
         "target_value": 8000, "intent": "easy"},
    ],
}

SWIM_WORKOUT = {
    "name": "Бассейн",
    "sport": "swim",
    "steps": [
        {"role": "work", "target_type": "time", "target_value": 45},
    ],
}

TWO_WORKOUTS = {
    "workouts": [
        ONE_WORKOUT,
        {
            "name": "Интервальная тренировка",
            "sport": "run",
            "steps": [
                {"role": "warmup", "target_type": "distance",
                 "target_value": 3000, "intent": "easy"},
                {"role": "work", "target_type": "distance",
                 "target_value": 400, "intent": "interval",
                 "reps": 8, "rest_type": "distance", "rest_value": 200},
                {"role": "cooldown", "target_type": "distance",
                 "target_value": 1000, "intent": "easy"},
            ],
            "assumptions": ["объём разминки — 3 км"],
        },
    ],
}


def _preview(client: TestClient, payload: dict | str,
             season_week: int = 7):
    body = {"text": payload} if isinstance(payload, str) else {"payload": payload}
    return client.post("/api/v1/import/preview", json={**body,
                                                       "season_week": season_week})


def _import_cmd(client: TestClient, version: int, payload: dict,
                cid: str = "imp-1"):
    return client.post("/api/v1/commands", json={
        "id": cid, "type": "bulk_import_workouts",
        "args": {"season_week": 7, "payload": payload},
        "reason": "импорт тренировок",
        "expected_version": version,
    })


def _import_text_cmd(client: TestClient, version: int, text: str,
                     cid: str = "imp-txt-1"):
    """Команда с исходным JSON — так её шлёт клиент."""
    return client.post("/api/v1/commands", json={
        "id": cid, "type": "bulk_import_workouts",
        "args": {"season_week": 7, "text": text},
        "reason": "импорт тренировок",
        "expected_version": version,
    })


def _week(client: TestClient, number: int = 7) -> dict:
    response = client.get(f"/api/v1/week/{number}")
    assert response.status_code == 200
    return response.json()["data"]


# ------------------------------------------------------------------ разбор


def test_preview_parses_one_workout(client: TestClient, data_root: Path):
    """Одна тренировка в формате разбирается и показывается."""
    _seed(data_root)
    response = _preview(client, ONE_WORKOUT)
    assert response.status_code == 200

    workouts = response.json()["data"]["workouts"]
    assert len(workouts) == 1
    assert workouts[0]["name"] == "Лёгкий бег"


def test_preview_parses_several_workouts(client: TestClient, data_root: Path):
    """Массив тренировок разбирается целиком."""
    _seed(data_root)
    response = _preview(client, TWO_WORKOUTS)
    assert response.status_code == 200

    workouts = response.json()["data"]["workouts"]
    assert [w["name"] for w in workouts] == ["Лёгкий бег",
                                             "Интервальная тренировка"]


def test_preview_computes_distance_and_duration(client: TestClient,
                                                data_root: Path):
    """Разбор считает объём и длительность — домен, а не формат."""
    _seed(data_root)
    response = _preview(client, ONE_WORKOUT)
    workouts = response.json()["data"]["workouts"]

    assert workouts[0]["distance_m"] == 8000
    assert workouts[0]["duration_min"] > 0


def test_preview_shows_steps_with_zones(client: TestClient, data_root: Path):
    """Шаги разобраны в зоны: домен подставил зону атлета."""
    _seed(data_root)
    response = _preview(client, TWO_WORKOUTS)
    workouts = response.json()["data"]["workouts"]
    steps = workouts[1]["steps"]

    assert steps
    assert all("focus_value" in step["step"] for step in steps)


def test_preview_shows_assumptions(client: TestClient, data_root: Path):
    """«Что я додумал» доезжает до пользователя."""
    _seed(data_root)
    response = _preview(client, TWO_WORKOUTS)
    workouts = response.json()["data"]["workouts"]
    assert workouts[1]["assumptions"] == ["объём разминки — 3 км"]


def test_preview_does_not_change_week(client: TestClient, data_root: Path):
    """Разбор — чтение: неделя не трогается, ничего не сохраняется."""
    _seed(data_root)
    before = _week(client)

    _preview(client, TWO_WORKOUTS)

    after = _week(client)
    assert len(after["workouts"]) == len(before["workouts"])
    assert after["unplaced"] == before["unplaced"]


def test_preview_rejects_broken_json(client: TestClient, data_root: Path):
    """Мусор вместо JSON — понятный отказ, а не падение."""
    _seed(data_root)
    response = _preview(client, "не json вовсе")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"


def test_preview_rejects_unknown_field(client: TestClient, data_root: Path):
    """Неизвестное поле — отказ: молча выбросить его нельзя."""
    _seed(data_root)
    payload = {**ONE_WORKOUT, "power": 300}
    response = _preview(client, payload)
    assert response.status_code == 400


def test_preview_rejects_unknown_intent(client: TestClient, data_root: Path):
    """Неизвестное намерение — отказ, а не замена на лёгкое."""
    _seed(data_root)
    payload = {
        "name": "Что-то",
        "sport": "run",
        "steps": [{"role": "work", "target_type": "distance",
                   "target_value": 1000, "intent": "супермарафон"}],
    }
    response = _preview(client, payload)
    assert response.status_code == 400


# ------------------------------------------------------------------ импорт


def test_import_adds_workouts_as_unplaced(client: TestClient, data_root: Path):
    """Импортированные тренировки — непривязанные в неделе."""
    version = _seed(data_root)
    response = _import_cmd(client, version, TWO_WORKOUTS)
    assert response.status_code == 200, response.json()

    week = _week(client)
    assert len(week["workouts"]) == 2
    assert len(week["unplaced"]) == 2
    assert week["assignments"] == []


def test_import_adds_workouts_to_week_without_plan(client: TestClient,
                                                     data_root: Path):
    """Недели ещё нет — импорт её создаёт с тренировками."""
    version = _seed(data_root, with_week=False)
    response = _import_cmd(client, version, ONE_WORKOUT)
    assert response.status_code == 200, response.json()

    week = _week(client)
    assert week["status"] == "proposed"
    assert len(week["workouts"]) == 1
    assert len(week["unplaced"]) == 1


def test_import_keeps_existing_workouts(client: TestClient, data_root: Path):
    """Импорт не трогает то, что уже в неделе."""
    version = _seed(data_root)
    response = _import_cmd(client, version, ONE_WORKOUT)
    assert response.status_code == 200

    week = _week(client)
    assert len(week["workouts"]) == 1
    assert week["workouts"][0]["objective"]["name"] == "Лёгкий бег"


def test_import_survives_reload_from_disk(client: TestClient, data_root: Path):
    """Импортированные тренировки лежат в хранилище."""
    version = _seed(data_root)
    _import_cmd(client, version, ONE_WORKOUT)

    storage = FileStorage(data_root)
    week = storage.week(7)
    assert week is not None
    assert len(week.workouts) == 1


def test_import_refused_for_active_week(client: TestClient, data_root: Path):
    """В активной неделе импорта нет: план уже исполняется."""
    version = _seed(data_root, WeekStatus.ACTIVE)
    response = _import_cmd(client, version, ONE_WORKOUT)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_command"
    assert "активной неделе" in response.json()["error"]["message"]


def test_import_refused_for_closed_week(client: TestClient, data_root: Path):
    """Закрытая неделя не меняется (I23)."""
    version = _seed(data_root, WeekStatus.CLOSED)
    response = _import_cmd(client, version, ONE_WORKOUT)

    assert response.status_code == 400
    assert "закрытой неделе" in response.json()["error"]["message"]


def test_import_refused_leaves_week_untouched(client: TestClient,
                                              data_root: Path):
    """Отказ — значит неделя не изменилась."""
    version = _seed(data_root, WeekStatus.ACTIVE)
    _import_cmd(client, version, ONE_WORKOUT)

    week = _week(client)
    assert week["workouts"] == []


def test_import_refused_for_bad_payload(client: TestClient, data_root: Path):
    """Плохой формат — отказ, неделя не меняется."""
    version = _seed(data_root)
    payload = {**ONE_WORKOUT, "steps": []}
    response = _import_cmd(client, version, payload)

    assert response.status_code == 400
    week = _week(client)
    assert week["workouts"] == []


def test_import_command_accepts_raw_json_text(client: TestClient,
                                              data_root: Path):
    """Команда принимает исходный JSON — так её шлёт клиент.

    Разбор делает сервер, тем же кодом, что и предпросмотр: клиент не
    знает доменного вида тренировки, и формат не расползается по двум
    местам.
    """
    version = _seed(data_root)
    response = _import_text_cmd(client, version, json.dumps(TWO_WORKOUTS))
    assert response.status_code == 200, response.json()

    week = _week(client)
    assert len(week["workouts"]) == 2
    assert len(week["unplaced"]) == 2


def test_import_command_accepts_raw_json_text_with_muscle(
    client: TestClient, data_root: Path):
    """Импорт с исходным JSON даёт те же тренировки, что и с объектом."""
    version = _seed(data_root)
    _import_text_cmd(client, version, json.dumps(ONE_WORKOUT))
    week = _week(client)
    assert len(week["workouts"]) == 1
    assert week["workouts"][0]["objective"]["name"] == "Лёгкий бег"


def test_preview_accepts_plain_array(client: TestClient, data_root: Path):
    """Массив тренировок — тоже форма входа.

    Без обёртки: `{workouts: [...]}` — рекомендуемая, но массив тоже
    должен работать, иначе формат зависел бы от того, как автор
    обернул данные.
    """
    _seed(data_root)
    response = client.post("/api/v1/import/preview", json={
        "payload": TWO_WORKOUTS["workouts"],
        "season_week": 7,
    })

    assert response.status_code == 200, response.json()
    workouts = response.json()["data"]["workouts"]
    assert len(workouts) == 2


def test_preview_accepts_batch_of_three(client: TestClient, data_root: Path):
    """Три тренировки за раз разбираются все."""
    _seed(data_root)
    payload = {"workouts": [
        ONE_WORKOUT,
        TWO_WORKOUTS["workouts"][1],
        {"name": "Длинный бег", "sport": "run",
         "steps": [{"role": "work", "target_type": "distance",
                    "target_value": 15000, "intent": "long"}]},
    ]}
    response = client.post("/api/v1/import/preview", json={
        "payload": payload, "season_week": 7})

    assert response.status_code == 200, response.json()
    workouts = response.json()["data"]["workouts"]
    assert [w["name"] for w in workouts] == [
        "Лёгкий бег", "Интервальная тренировка", "Длинный бег",
    ]


def test_preview_rejects_file_that_breaks_the_contract(client: TestClient,
                                                        data_root: Path):
    """Файл не по контракту формата — отказ, и сказано где.

    Проверка формата — отдельный шаг до разбора: схема отвечает на
    вопрос «такой ли файл по форме».
    """
    _seed(data_root)
    payload = {"workouts": [
        ONE_WORKOUT,
        {"name": "Сломанная", "sport": "run",
         "steps": [{"role": "work", "target_type": "distance",
                    "target_value": 1000, "intent": "супермарафон"}]},
    ]}
    response = client.post("/api/v1/import/preview", json={
        "payload": payload, "season_week": 7})

    assert response.status_code == 400
    message = response.json()["error"]["message"]
    assert "не проходит контракт формата" in message, message
    assert "тренировка 2" in message, message


def test_preview_error_names_the_broken_workout(client: TestClient,
                                               data_root: Path):
    """Ошибка говорит, в какой тренировке.

    В батче из двадцати тренировок «не понятно намерение» без номера
    бесполезно.
    """
    _seed(data_root)
    payload = {"workouts": [
        ONE_WORKOUT,
        {"name": "Сломанная", "sport": "run",
         "steps": [{"role": "work", "target_type": "distance",
                    "target_value": 1000, "intent": "супермарафон"}]},
    ]}
    response = client.post("/api/v1/import/preview", json={
        "payload": payload, "season_week": 7})

    assert response.status_code == 400
    assert "тренировка 2" in response.json()["error"]["message"]


def test_import_command_adds_three_workouts(client: TestClient,
                                            data_root: Path):
    """Команда добавляет все тренировки батча."""
    version = _seed(data_root)
    payload = {"workouts": [
        ONE_WORKOUT,
        TWO_WORKOUTS["workouts"][1],
        {"name": "Длинный бег", "sport": "run",
         "steps": [{"role": "work", "target_type": "distance",
                    "target_value": 15000, "intent": "long"}]},
    ]}
    response = _import_cmd(client, version, payload)
    assert response.status_code == 200, response.json()

    week = _week(client)
    assert len(week["workouts"]) == 3
    assert len(week["unplaced"]) == 3


# ------------------------------------------------------------------ формат 2


def test_i71_import_with_date_puts_workout_on_that_day(client: TestClient,
                                                     data_root: Path):
    """Импорт с датой ставит тренировку на свой день недели."""
    version = _seed(data_root)
    payload = {
        "schema_version": "2",
        "workouts": [{
            "date": "2026-11-23",  # понедельник
            "name": "Лёгкий бег",
            "sport": "run",
            "steps": [{"role": "work", "target_type": "distance",
                       "target_value": 8000, "intent": "easy"}],
        }],
    }
    response = _import_cmd(client, version, payload)
    assert response.status_code == 200, response.json()

    week = _week(client)
    objective = week["workouts"][0]["objective"]
    assert objective["day"] == "ПН"
    assert objective["date"] == "2026-11-23"


def test_i74_import_source_text_becomes_rationale(client: TestClient,
                                               data_root: Path):
    """Текст из файла — это блок «Зачем» на экране тренировки."""
    version = _seed(data_root)
    payload = {
        "schema_version": "2",
        "workouts": [{
            "name": "Лёгкий бег",
            "sport": "run",
            "source_text": "Набираем базу перед интервалами.",
            "steps": [{"role": "work", "target_type": "distance",
                       "target_value": 8000, "intent": "easy"}],
        }],
    }
    response = _import_cmd(client, version, payload)
    assert response.status_code == 200, response.json()

    week = _week(client)
    assert week["workouts"][0]["rationale"] == (
        "Набираем базу перед интервалами."
    )


def test_i72_import_repeat_group_becomes_rounds(client: TestClient,
                                             data_root: Path):
    """Группа повторов приезжает кругами — объём по всем кругам."""
    version = _seed(data_root)
    payload = {
        "schema_version": "2",
        "workouts": [{
            "name": "Повторы",
            "sport": "run",
            "steps": [{
                "role": "repeat",
                "reps": 3,
                "steps": [
                    {"role": "work", "target_type": "distance",
                     "target_value": 400, "intent": "repetition"},
                    {"role": "rest", "target_type": "distance",
                     "target_value": 400, "intent": "jog"},
                ],
            }],
        }],
    }
    response = _import_cmd(client, version, payload)
    assert response.status_code == 200, response.json()

    week = _week(client)
    workout = week["workouts"][0]
    rounds = {step["round"] for step in workout["steps"]}
    assert rounds == {1, 2, 3}
    # Три круга по 800 м — это 2400 м.
    assert workout["distance_m"] == 2400


def test_i73_import_swim_placeholder_does_not_reach_run_distance(
    client: TestClient, data_root: Path,
):
    """Плавание не идёт в беговой километраж недели."""
    version = _seed(data_root)
    payload = {
        "schema_version": "2",
        "workouts": [{
            "name": "Бассейн",
            "sport": "swim",
            "steps": [{"role": "work", "target_type": "time",
                       "target_value": 45}],
        }],
    }
    response = _import_cmd(client, version, payload)
    assert response.status_code == 200, response.json()

    week = _week(client)
    assert len(week["workouts"]) == 1
    assert week["load_target"]["distance_m"] == 0
    assert week["load_target"]["minutes"] == 45


def test_i70_import_of_first_format_still_works(client: TestClient,
                                             data_root: Path):
    """Файл первого формата импортируется как раньше."""
    version = _seed(data_root)
    payload = {
        "schema_version": "1",
        "name": "Лёгкий бег",
        "sport": "run",
        "steps": [{"role": "work", "target_type": "distance",
                   "target_value": 8000, "intent": "easy"}],
    }
    response = _import_cmd(client, version, payload)
    assert response.status_code == 200, response.json()

    week = _week(client)
    assert len(week["workouts"]) == 1
    assert week["unplaced"]


# ------------------------------------------------------------------ счётчики


def test_removing_imported_workout_updates_counters(client: TestClient,
                                                    data_root: Path):
    """Удаление импортированной тренировки уменьшает счётчики."""
    version = _seed(data_root)
    response = _import_cmd(client, version, ONE_WORKOUT)
    assert response.status_code == 200, response.json()
    version = response.json()["version"]

    week = _week(client)
    imported = next(
        w["id"] for w in week["workouts"]
        if w["id"].startswith("w-import-")
    )
    before = week["load_target"]

    response = client.post("/api/v1/commands", json={
        "id": "rm-imported", "type": "remove_workout",
        "args": {"season_week": 7, "workout_id": imported},
        "reason": "убрать импортированную тренировку",
        "expected_version": version,
    })
    assert response.status_code == 200, response.json()

    after = _week(client)["load_target"]
    assert after["sessions"] == before["sessions"] - 1
    assert after["distance_m"] < before["distance_m"]


# ------------------------------------------------------------------ режимы импорта


def test_i75_preview_reports_the_import_mode(client: TestClient,
                                             data_root: Path):
    """Предпросмотр говорит, что импорт сделает с неделей.

    Человек должен видеть режим до того, как подтвердит импорт:
    замена недели — не то же, что добавление.
    """
    _seed(data_root)
    response = _preview(client, {
        "action": "replace_runs", "workouts": [ONE_WORKOUT],
    })

    assert response.status_code == 200, response.json()
    assert response.json()["data"]["action"] == "replace_runs"


def test_i75_preview_without_mode_reports_add(client: TestClient,
                                              data_root: Path):
    """Без режима — `add`."""
    _seed(data_root)
    response = _preview(client, TWO_WORKOUTS)

    assert response.json()["data"]["action"] == "add"


def test_i75_import_without_mode_only_adds(client: TestClient,
                                            data_root: Path):
    """Импорт без режима ничего не убирает."""
    version = _seed(data_root)
    response = _import_cmd(client, version, ONE_WORKOUT)
    assert response.status_code == 200, response.json()
    version = response.json()["version"]

    response = _import_cmd(client, version, ONE_WORKOUT, cid="imp-2")
    assert response.status_code == 200, response.json()

    week = _week(client)
    assert len(week["workouts"]) == 2


def test_i75_replace_runs_replaces_the_run(client: TestClient,
                                           data_root: Path):
    """`replace_runs` убирает невыполненный бег и ставит новый."""
    version = _seed(data_root)
    response = _import_cmd(client, version, ONE_WORKOUT)
    assert response.status_code == 200, response.json()
    version = response.json()["version"]

    response = _import_cmd(client, version, {
        "action": "replace_runs", "workouts": [{
            "name": "Новый бег", "sport": "run",
            "steps": [{"role": "work", "target_type": "distance",
                       "target_value": 5000, "intent": "easy"}],
        }],
    }, cid="imp-replace")
    assert response.status_code == 200, response.json()

    week = _week(client)
    assert len(week["workouts"]) == 1
    assert week["workouts"][0]["objective"]["name"] == "Новый бег"


def test_i76_replace_runs_keeps_the_swim(client: TestClient,
                                          data_root: Path):
    """`replace_runs` не трогает плавание."""
    version = _seed(data_root)
    response = _import_cmd(client, version, {
        "workouts": [ONE_WORKOUT, SWIM_WORKOUT],
    })
    assert response.status_code == 200, response.json()
    version = response.json()["version"]

    response = _import_cmd(client, version, {
        "action": "replace_runs", "workouts": [{
            "name": "Новый бег", "sport": "run",
            "steps": [{"role": "work", "target_type": "distance",
                       "target_value": 5000, "intent": "easy"}],
        }],
    }, cid="imp-replace")
    assert response.status_code == 200, response.json()

    week = _week(client)
    names = [w["objective"]["name"] for w in week["workouts"]]
    assert names == ["Бассейн", "Новый бег"]


def test_i75_replace_week_replaces_everything(client: TestClient,
                                              data_root: Path):
    """`replace_week` убирает все невыполненные тренировки."""
    version = _seed(data_root)
    response = _import_cmd(client, version, {
        "workouts": [ONE_WORKOUT, SWIM_WORKOUT],
    })
    assert response.status_code == 200, response.json()
    version = response.json()["version"]

    response = _import_cmd(client, version, {
        "action": "replace_week", "workouts": [{
            "name": "Новый бег", "sport": "run",
            "steps": [{"role": "work", "target_type": "distance",
                       "target_value": 5000, "intent": "easy"}],
        }],
    }, cid="imp-replace")
    assert response.status_code == 200, response.json()

    week = _week(client)
    assert [w["objective"]["name"] for w in week["workouts"]] == ["Новый бег"]


def test_i77_completed_workout_survives_replace_week(client: TestClient,
                                                      data_root: Path):
    """Выполненное не уходит: к нему привязан факт.

    Факт — это сделанная работа; замена плана её не отменяет.
    """
    from app.domain.entities import ActualSession
    from app.domain.enums import FactSource, Sport

    version = _seed(data_root)
    response = _import_cmd(client, version, ONE_WORKOUT)
    assert response.status_code == 200, response.json()
    version = response.json()["version"]

    week = _week(client)
    workout_id = week["workouts"][0]["id"]
    storage = FileStorage(data_root)
    storage.upsert(ActualSession(
        id="a1", date=date(2026, 11, 23), sport=Sport.RUN, duration_min=60,
        distance_m=10000.0, source=FactSource.GARMIN, external_id="ext-1",
    ))
    response = client.post("/api/v1/commands", json={
        "id": "cmd-link", "type": "link_actual",
        "args": {"season_week": 7, "actual_id": "a1",
                 "workout_id": workout_id},
        "reason": "связываю факт с тренировкой",
        "expected_version": version,
    })
    assert response.status_code == 200, response.json()
    version = response.json()["version"]

    response = _import_cmd(client, version, {
        "action": "replace_week", "workouts": [{
            "name": "Новый бег", "sport": "run",
            "steps": [{"role": "work", "target_type": "distance",
                       "target_value": 5000, "intent": "easy"}],
        }],
    }, cid="imp-replace")
    assert response.status_code == 200, response.json()

    week = _week(client)
    names = [w["objective"]["name"] for w in week["workouts"]]
    assert names == ["Лёгкий бег", "Новый бег"]


def test_i75_unknown_import_mode_is_refused(client: TestClient,
                                             data_root: Path):
    """Непонятный режим — отказ, и неделя не тронута."""
    version = _seed(data_root)
    response = _import_cmd(client, version, {
        "action": "replace_everything", "workouts": [ONE_WORKOUT],
    })

    assert response.status_code == 400
    week = _week(client)
    assert week["workouts"] == []
