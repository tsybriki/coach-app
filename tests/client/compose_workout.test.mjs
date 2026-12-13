/* «Предложить тренировку»: ввод текста, разбор, добавление в неделю.
 *
 * И удаление тренировки — доступное только пока неделя не активна.
 *
 * Импортируется настоящий `client/app.js` — с его рендером и обработчиками
 * клика. Вместо сети и IndexedDB подставляются заглушки (см. helpers/).
 */
import {test, beforeEach} from 'node:test';
import assert from 'node:assert/strict';

import {JSDOM} from 'jsdom';

/* ------------------------------------------------------------------ фикстуры */

function makeWorkout(extra = {}) {
  return {
    id: 'w1',
    request_id: 'r1',
    sport: 'run',
    kind: 'easy',
    focus: 'Лёгкий бег',
    objective: {name: 'Лёгкий бег', day: 'ВС', date: '2026-11-08',
      slot_id: 'slot-1'},
    time: '11:00',
    duration_min: 55,
    distance_m: 7600,
    status: 'planned',
    actual_id: null,
    steps: [],
    ...extra,
  };
}

function makeWeek(status = 'proposed', extra = {}) {
  return {
    id: 'W5',
    season_week: 5,
    start: '2026-11-08',
    end: '2026-11-14',
    status,
    focus: 'Набираем 57 км',
    load_target: {hours: 7.7, sessions: 9, distance_m: 57000},
    requests: [],
    assignments: [],
    unplaced: [],
    workouts: [makeWorkout()],
    can_activate: true,
    activate_blocked_by: null,
    compose_available: true,
    ...extra,
  };
}

const SNAPSHOT = {
  season: {horizon: {start: '2026-10-11', end: '2027-09-18', season_week_count: 49}},
  athlete: {vdot: 51, hr_max: 182, lth: 164, hr_zones: {}},
};

/* ------------------------------------------------------------------ dom */

let dom;

function setupDom() {
  dom = new JSDOM('<!doctype html><html><body>'
    + '<div id="appbar"></div><div id="picker"></div>'
    + '<div id="cardWrap" class="hidden"><div id="cardHost"></div></div>'
    + '<div id="detailWrap" class="hidden"><div id="detailHost"></div></div>'
    + '<div class="menulayer hidden" id="menuLayer"><div class="menu-panel" id="menuHost"></div></div>'
    + '<nav id="nav"></nav></body></html>',
    {url: 'http://localhost/'});

  const put = (key, value) => Object.defineProperty(globalThis, key, {
    value, configurable: true, writable: true,
  });
  put('window', dom.window);
  put('document', dom.window.document);
  put('navigator', dom.window.navigator);
  put('location', dom.window.location);
  put('localStorage', dom.window.localStorage);
  put('history', dom.window.history);
  put('HTMLElement', dom.window.HTMLElement);
  put('Element', dom.window.Element);
  put('Node', dom.window.Node);
  put('CustomEvent', dom.window.CustomEvent);
  put('Event', dom.window.Event);
  put('MouseEvent', dom.window.MouseEvent);
  put('getComputedStyle', dom.window.getComputedStyle.bind(dom.window));
  return dom;
}

async function waitFor(predicate, timeout = 3000) {
  const started = Date.now();
  while (Date.now() - started < timeout) {
    if (predicate()) return true;
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  return false;
}

function click(element) {
  element.dispatchEvent(new global.window.MouseEvent('click', {
    bubbles: true, cancelable: true,
  }));
}

/* Открыть меню действий недели (без перехода в подэкран). */
async function openWeekMenu() {
  const menuButton = document.querySelector('#week-menu');
  assert.ok(menuButton, 'нет кнопки меню действий недели');
  menuButton.dispatchEvent(new global.window.MouseEvent('click', {
    bubbles: true, cancelable: true,
  }));
  await waitFor(() => {
    const layer = document.getElementById('menuLayer');
    return layer && !layer.classList.contains('hidden');
  });
}

/* Открыть экран «Предложить тренировку» из меню действий недели.
 *
 * Кнопки планирования уехали в меню (ТЗ Кирилла, 04.12.2026): отдельная
 * плашка с кнопками перебивала карточку фокуса.
 */
async function openCompose() {
  const menuButton = document.querySelector('#week-menu');
  assert.ok(menuButton, 'нет кнопки меню действий недели');
  menuButton.dispatchEvent(new global.window.MouseEvent('click', {
    bubbles: true, cancelable: true,
  }));
  await waitFor(() => {
    const layer = document.getElementById('menuLayer');
    return layer && !layer.classList.contains('hidden');
  });
  const item = document.querySelector('[data-menu-item="compose-workout"]');
  assert.ok(item, 'в меню нет «Предложить тренировку»');
  click(item);
  await waitFor(() => document.querySelector('#compose-text'));
}


async function loadApp({week, onCommand, onCompose, composeResult} = {}) {
  setupDom();
  globalThis.__fixture = {
    version: 42,
    seasonWeek: 5,
    currentWeek: 5,
    snapshot: SNAPSHOT,
    // null — недели нет в хранилище: экран «ещё не спланирована».
    week: week === null ? null : (week || makeWeek()),
    actual: [],
    weeks: [],
    details: {},
    seasonPlan: {
      id: 'S1',
      horizon: {start: '2026-10-11', end: '2027-09-18', season_week_count: 49},
      plans: [], phases: [],
      macro_weeks: [
        {season_week: 5, phase_id: 'p', focus: 'base', goal_text: 'База',
         run_km: 57, total_h: 7.7, sessions_target: 9, deload: false,
         status: 'proposed', has_fact: false,
         start: '2026-11-08', end: '2026-11-14'},
        {season_week: 6, phase_id: 'p', focus: 'base', goal_text: 'База',
         run_km: 57, total_h: 7.6, sessions_target: 9, deload: false,
         status: null, has_fact: false,
         start: '2026-11-15', end: '2026-11-21'},
      ],
    },
    onCommand,
    onCompose,
    composeResult,
  };
  const url = new URL('../../client/app.js', import.meta.url).href;
  await import(`${url}?t=${Date.now()}${Math.random()}`);
  await waitFor(() => document.getElementById('nav').children.length > 0);
}

function sentCommands() {
  return globalThis.__fixture.sent || [];
}

beforeEach(() => {
  globalThis.__fixture = undefined;
});

/* ------------------------------------------------------------------ тесты */

test('у неактивной недели в меню есть «Предложить тренировку»', async () => {
  await loadApp();
  await openWeekMenu();

  assert.ok(document.querySelector('[data-menu-item="compose-workout"]'),
    'в меню нет пункта «Предложить тренировку»');
});

test('в активной неделе в меню нет пункта предложения', async () => {
  await loadApp({week: makeWeek('active')});
  await openWeekMenu();

  assert.ok(!document.querySelector('[data-menu-item="compose-workout"]'),
    'в активной неделе предложение не нужно');
});

test('если разбор недоступен, пункта нет', async () => {
  await loadApp({week: makeWeek('proposed', {compose_available: false})});
  await openWeekMenu();

  assert.ok(!document.querySelector('[data-menu-item="compose-workout"]'),
    'без ключа модели пункт показывать нельзя');
});

test('в ещё не спланированной неделе кнопка тоже есть', async () => {
  // Недели нет в хранилище: экран «Неделя ещё не спланирована».
  await loadApp({week: null});

  assert.match(document.getElementById('picker').textContent,
    /ещё не спланирована/);
  assert.ok(document.querySelector('#compose-open'),
    'в неспланированной неделе предложить тренировку тоже можно');
});

test('кнопка открывает поле ввода текста', async () => {
  await loadApp();

  await openCompose();

  assert.ok(document.querySelector('#compose-text'),
    'нет поля ввода пожеланий');
  assert.ok(document.querySelector('#compose-run'),
    'нет кнопки «Разобрать»');
});

test('пример пожелания подставляется в поле', async () => {
  await loadApp();

  await openCompose();
  click(document.querySelector('[data-compose-example]'));

  const field = document.querySelector('#compose-text');
  assert.ok(field.value.length > 0, 'пример не подставился в поле');
});

test('разбор показывает структуру шагов и «что я додумал»', async () => {
  await loadApp();

  await openCompose();
  document.querySelector('#compose-text').value = '12 км, фартлек';
  click(document.querySelector('#compose-run'));
  await waitFor(() => document.querySelector('#compose-add'));

  const text = document.getElementById('picker').textContent.replace(/\s+/g, ' ');
  assert.match(text, /Фартлек/, 'нет названия тренировки');
  assert.match(text, /3,0 км/, 'нет объёма разминки');
  assert.match(text, /Z5/, 'нет зоны пульса');
  assert.match(text, /4:11\/км/, 'нет темпа');
  assert.match(text, /Что я додумал/, 'не показано, что модель додумала');
  assert.match(text, /12,0 км/, 'нет итогового километража');
});

test('добавление в неделю шлёт команду с намерениями', async () => {
  const sent = [];
  await loadApp({
    onCommand: (command) => {
      sent.push(command);
      return Promise.resolve({version: 43, data: {status: 'applied'}});
    },
  });

  await openCompose();
  document.querySelector('#compose-text').value = '12 км, фартлек';
  click(document.querySelector('#compose-run'));
  await waitFor(() => document.querySelector('#compose-add'));
  click(document.querySelector('#compose-add'));
  await waitFor(() => sent.length > 0);

  assert.equal(sent[0].type, 'add_composed_workout');
  assert.equal(sent[0].args.season_week, 5);
  assert.equal(sent[0].args.name, 'Фартлек');
  assert.ok(sent[0].args.intents.length >= 2, 'намерения не переданы');
  assert.ok(sent[0].reason, 'у команды нет причины');
});

test('повторы и отдых доживают до команды', async () => {
  // Разбор отдаёт намерения: повторы и отдых должны уйти в команду
  // как есть. Иначе «6 по 200 через 200» станет шестью отдельными
  // шагами без отдыха.
  const sent = [];
  const composeResult = {
    name: 'Интервальная тренировка',
    sport: 'run',
    duration_min: 30,
    distance_m: 5000,
    assumptions: [],
    source_text: '6 по 200 через 200',
    intents: [
      {
        role: 'work', sport: 'run', target_type: 'distance',
        target_value: 200, intent: 'interval', label: 'Интервалы',
        reps: 6, rest_type: 'distance', rest_value: 200, notes: '',
      },
    ],
    steps: [
      {assumption: '', step: {
        id: 's2-1', role: 'work', sport: 'run',
        target_type: 'distance', target_value: 200,
        focus: 'pace', focus_value: {intent: 'interval'},
        duration_min: 0.72, label: 'Интервалы', group: '6×200м через 200м',
        round: 1, notes: '',
      }},
    ],
  };
  await loadApp({
    composeResult,
    onCommand: (command) => {
      sent.push(command);
      return Promise.resolve({version: 43, data: {status: 'applied'}});
    },
  });

  await openCompose();
  document.querySelector('#compose-text').value = '6 по 200 через 200';
  click(document.querySelector('#compose-run'));
  await waitFor(() => document.querySelector('#compose-add'));
  click(document.querySelector('#compose-add'));
  await waitFor(() => sent.length > 0);

  const intents = sent[0].args.intents;
  assert.equal(intents.length, 1);
  assert.equal(intents[0].reps, 6);
  assert.equal(intents[0].rest_value, 200);
  assert.equal(intents[0].rest_type, 'distance');
});

test('разбор показывает набор одной строкой, а не списком шагов', async () => {
  // Живой ответ разбора: два набора, отдых между кругами.
  const composeResult = {
    name: 'Интервальная тренировка',
    sport: 'run',
    duration_min: 48.87,
    distance_m: 10000,
    assumptions: [],
    source_text: '6 по 200 через 200 и 5 по 400',
    intents: [],
    steps: [
      {assumption: '', step: {
        id: 's2-1', role: 'work', sport: 'run',
        target_type: 'distance', target_value: 200,
        focus: 'pace', focus_value: {pace_min_per_km: '3:35'},
        duration_min: 0.72, label: 'Интервалы',
        group: '6×200м через 200м', round: 1, notes: '',
      }},
      {assumption: '', step: {
        id: 's2-r1', role: 'rest', sport: 'run',
        target_type: 'distance', target_value: 200,
        focus: 'hr', focus_value: {zone: 'Z2'},
        duration_min: 1.1, label: 'отдых',
        group: '6×200м через 200м', round: 1, notes: '',
      }},
      {assumption: '', step: {
        id: 's2-2', role: 'work', sport: 'run',
        target_type: 'distance', target_value: 200,
        focus: 'pace', focus_value: {pace_min_per_km: '3:35'},
        duration_min: 0.72, label: 'Интервалы',
        group: '6×200м через 200м', round: 2, notes: '',
      }},
      {assumption: '', step: {
        id: 's3-1', role: 'work', sport: 'run',
        target_type: 'distance', target_value: 400,
        focus: 'pace', focus_value: {pace_min_per_km: '3:35'},
        duration_min: 1.43, label: 'Интервалы',
        group: '5×400м через 200м', round: 1, notes: '',
      }},
    ],
  };
  await loadApp({composeResult});

  await openCompose();
  document.querySelector('#compose-text').value = '6 по 200 через 200 и 5 по 400';
  click(document.querySelector('#compose-run'));
  await waitFor(() => document.querySelector('#compose-add'));

  const rows = document.querySelectorAll('#picker .mrow:not(.total)');
  assert.equal(rows.length, 2, 'набор должен быть одной строкой, а не списком шагов');
  const text = document.getElementById('picker').textContent.replace(/\s+/g, ' ');
  assert.match(text, /6×200м через 200м/);
  assert.match(text, /5×400м через 200м/);
  assert.match(text, /3:35\/км/);
});

test('после добавления возвращаемся к неделе', async () => {
  await loadApp({
    onCommand: () => Promise.resolve({version: 43, data: {status: 'applied'}}),
  });

  await openCompose();
  document.querySelector('#compose-text').value = '12 км, фартлек';
  click(document.querySelector('#compose-run'));
  await waitFor(() => document.querySelector('#compose-add'));
  click(document.querySelector('#compose-add'));
  await waitFor(() => !document.querySelector('#compose-text'));

  /* Вернулись к неделе: экран предложения закрыт, меню действий на месте. */
  assert.ok(!document.querySelector('#compose-text'),
    'не вернулись к неделе после добавления');
  await waitFor(() => document.querySelector('#week-menu'));
  assert.ok(document.querySelector('#week-menu'),
    'меню действий недели пропало');
});

test('пустой текст — понятная ошибка, без запроса к модели', async () => {
  let called = false;
  await loadApp({
    onCompose: () => {
      called = true;
      return Promise.resolve({data: {}});
    },
  });

  await openCompose();
  document.querySelector('#compose-text').value = '   ';
  click(document.querySelector('#compose-run'));
  await waitFor(() => document.querySelector('#compose-error'));

  assert.ok(!called, 'модель не должна вызываться с пустым текстом');
  assert.match(document.getElementById('picker').textContent,
    /Опиши тренировку/);
});

test('ошибка разбора показывается пользователю', async () => {
  await loadApp({
    onCompose: () => Promise.reject(new Error('модель недоступна')),
  });

  await openCompose();
  document.querySelector('#compose-text').value = '12 км';
  click(document.querySelector('#compose-run'));
  await waitFor(() => document.querySelector('#compose-error'));

  assert.match(document.getElementById('picker').textContent,
    /модель недоступна/);
});

/* ------------------------------------------------------------------ удаление */

test('у неактивной недели тренировку можно удалить', async () => {
  const sent = [];
  await loadApp({
    onCommand: (command) => {
      sent.push(command);
      return Promise.resolve({version: 43, data: {status: 'applied'}});
    },
  });

  click(document.querySelector('.slot'));
  await waitFor(() => document.querySelector('[data-remove-workout]'));

  const remove = document.querySelector('[data-remove-workout]');
  assert.ok(remove, 'нет кнопки удаления в карточке тренировки');
  click(remove);
  await waitFor(() => sent.length > 0);

  assert.equal(sent[0].type, 'remove_workout');
  assert.equal(sent[0].args.workout_id, 'w1');
  assert.equal(sent[0].args.season_week, 5);
});

test('корзина удаления стоит в шапке карточки', async () => {
  /* Кирилл: «кнопку удалить нужно достать из деталей тренировки, положить
   * рядом с кнопкой привязать». Позже уточнил: обе кнопки — на карточке
   * тренировки на странице недели, а не внутри тренировки. */
  await loadApp();

  click(document.querySelector('.slot'));
  await waitFor(() => document.querySelector('#cardHost .name'));

  const header = document.querySelector('#cardHost .card-header');
  assert.ok(header, 'нет шапки карточки');
  assert.ok(!header.querySelector('[data-remove-workout]'),
    'удаление осталось внутри деталей тренировки');
});

test('на плашке тренировки в неделе есть корзина и скрепка', async () => {
  /* Кирилл: «Обе кнопки я хотел видеть на карточке тренировки на странице
   * недели, а не внутри тренировки. Перенеси».
   *
   * У привязанной тренировки скрепки нет — привязывать её некуда. */
  await loadApp();

  const card = document.querySelector('#picker .slot-card');
  assert.ok(card, 'нет карточки тренировки в списке недели');

  const remove = card.querySelector('[data-remove-workout]');
  assert.ok(remove, 'на плашке нет кнопки удаления');
  assert.match(remove.textContent, /🗑/, 'удаление — не иконка корзины');
  assert.equal(remove.getAttribute('aria-label'), 'Удалить тренировку');
});

test('у непривязанной тренировки на плашке есть скрепка', async () => {
  await loadApp({
    week: makeWeek('proposed', {
      workouts: [],
      unplaced: [{
        id: 'r-c1', workout_id: 'w-c1', request_id: 'r-c1',
        sport: 'run', kind: 'composed', focus: 'Фартлек',
        duration_min: 54, distance_m: 12000, name: 'Фартлек',
        objective: {}, steps: [],
      }],
    }),
  });

  const card = document.querySelector('#picker .unplaced-row');
  assert.ok(card, 'нет строки висяка');
  const bind = card.querySelector('[data-bind-pick]');
  assert.ok(bind, 'у непривязанной тренировки нет кнопки привязки');
  assert.match(bind.textContent, /🔗/, 'привязка — не иконка');
  assert.equal(bind.getAttribute('aria-label'), 'Привязать к окну');
});

test('тап по иконке на плашке не открывает детали', async () => {
  /* Иконки — отдельные кнопки внутри карточки. Тап по корзине удаляет,
   * а не открывает детали тренировки. */
  const sent = [];
  await loadApp({
    onCommand: (command) => {
      sent.push(command);
      return Promise.resolve({version: 43, data: {status: 'applied'}});
    },
  });

  const card = document.querySelector('#picker .slot-card');
  const remove = card.querySelector('[data-remove-workout]');
  click(remove);
  await waitFor(() => sent.length > 0);

  assert.equal(sent[0].type, 'remove_workout');
  assert.equal(sent[0].args.workout_id, 'w1');
  assert.equal(sent[0].args.season_week, 5);
  assert.ok(document.getElementById('cardWrap').classList.contains('hidden'),
    'детали открылись вместо удаления');
});

test('тап по плашке открывает детали, а иконки лежат рядом', async () => {
  await loadApp();

  const card = document.querySelector('#picker .slot-card');
  /* Плашка осталась кнопкой: тап по ней открывает детали. */
  const slot = card.querySelector('[data-slot]');
  assert.ok(slot, 'плашка тренировки перестала быть кнопкой');
  click(slot);
  await waitFor(() => document.querySelector('#cardHost .name'));

  assert.ok(!document.getElementById('cardWrap').classList.contains('hidden'),
    'детали не открылись');
});

test('в активной неделе на плашке нет корзины', async () => {
  await loadApp({week: makeWeek('active')});

  const card = document.querySelector('#picker .slot-card');
  assert.ok(card, 'нет карточки тренировки в списке недели');
  assert.ok(!card.querySelector('[data-remove-workout]'),
    'в активной неделе удалять нельзя');
});

test('у привязанной тренировки на плашке нет скрепки', async () => {
  await loadApp();

  const card = document.querySelector('#picker .slot-card');
  assert.ok(card, 'нет карточки тренировки в списке недели');
  assert.ok(!card.querySelector('[data-bind-pick]'),
    'у привязанной тренировки есть кнопка привязки');
});

test('в активной неделе кнопки удаления нет', async () => {
  await loadApp({week: makeWeek('active')});

  click(document.querySelector('.slot'));
  await waitFor(() => document.querySelector('#cardHost .name'));

  assert.ok(!document.querySelector('[data-remove-workout]'),
    'в активной неделе удалять нельзя');
});

test('у привязанной тренировки кнопки привязки нет', async () => {
  /* Привязка нужна только непривязанной: привязанную переставляют
   * другим действием. */
  await loadApp();

  click(document.querySelector('.slot'));
  await waitFor(() => document.querySelector('#cardHost .name'));

  const header = document.querySelector('#cardHost .card-header');
  assert.ok(header, 'нет шапки карточки');
  assert.ok(!header.querySelector('[data-bind-pick]'),
    'у привязанной тренировки есть кнопка привязки');
});

/* У висяка id — это id запроса, а у тренировки свой. Удалять надо
 * тренировку: по id запроса сервер её не найдёт. */
test('у непривязанной тренировки удаляется именно тренировка', async () => {
  const sent = [];
  await loadApp({
    week: makeWeek('proposed', {
      workouts: [],
      unplaced: [{
        id: 'r-composed-1', workout_id: 'w-composed-1', request_id: 'r-composed-1',
        sport: 'run', kind: 'composed', focus: 'Фартлек',
        duration_min: 54, distance_m: 12000, name: 'Фартлек',
        objective: {}, steps: [],
      }],
    }),
    onCommand: (command) => {
      sent.push(command);
      return Promise.resolve({version: 43, data: {status: 'applied'}});
    },
  });

  click(document.querySelector('.unplaced-open'));
  await waitFor(() => document.querySelector('[data-remove-workout]'));

  click(document.querySelector('[data-remove-workout]'));
  await waitFor(() => sent.length > 0);

  assert.equal(sent[0].type, 'remove_workout');
  assert.equal(sent[0].args.workout_id, 'w-composed-1',
    'удалять надо тренировку, а не запрос');
});

test('после удаления карточка закрывается', async () => {
  await loadApp({
    week: makeWeek('proposed', {
      workouts: [],
      unplaced: [{
        id: 'r-composed-1', workout_id: 'w-composed-1', request_id: 'r-composed-1',
        sport: 'run', kind: 'composed', focus: 'Фартлек',
        duration_min: 54, distance_m: 12000, name: 'Фартлек',
        objective: {}, steps: [],
      }],
    }),
    onCommand: () => Promise.resolve({version: 43, data: {status: 'applied'}}),
  });

  click(document.querySelector('.unplaced-open'));
  await waitFor(() => document.querySelector('[data-remove-workout]'));

  click(document.querySelector('[data-remove-workout]'));
  await waitFor(() => document.getElementById('cardWrap')
    .classList.contains('hidden'));

  // Карточка удалённой тренировки закрыта — иначе она продолжит
  // показывать то, чего уже нет.
  assert.ok(document.getElementById('cardWrap').classList.contains('hidden'),
    'карточка удалённой тренировки осталась открытой');
  assert.match(document.getElementById('picker').textContent,
    /Фокус недели/, 'не вернулись к списку недели');
});
