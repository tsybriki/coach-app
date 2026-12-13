/* «Импорт тренировок»: кнопка, поле для JSON, разбор, добавление.
 *
 * Сценарий Кирилла (29.11.2026): кнопка Bulk Import, в поле вставляется
 * JSON с тренировками, они появляются в плане недели как
 * непривязанные. Доступно, только пока неделя не активна.
 *
 * Импортируется настоящий `client/app.js` — с его рендером и
 * обработчиками клика. Вместо сети и IndexedDB подставляются заглушки.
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
    objective: {name: 'Лёгкий бег', day: 'ВС', date: '2026-11-08'},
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

const IMPORT_JSON = JSON.stringify({
  workouts: [
    {
      name: 'Лёгкий бег',
      sport: 'run',
      steps: [
        {role: 'work', target_type: 'distance', target_value: 8000,
         intent: 'easy'},
      ],
    },
  ],
});

const IMPORT_BATCH_JSON = JSON.stringify({
  schema_version: '1',
  workouts: [
    {
      name: 'Лёгкий бег',
      sport: 'run',
      steps: [
        {role: 'work', target_type: 'distance', target_value: 8000,
         intent: 'easy'},
      ],
    },
    {
      name: 'Интервалы',
      sport: 'run',
      steps: [
        {role: 'warmup', target_type: 'distance', target_value: 3000,
         intent: 'easy'},
        {role: 'work', target_type: 'distance', target_value: 400,
         intent: 'interval', reps: 8, rest_type: 'distance',
         rest_value: 200},
      ],
    },
    {
      name: 'Длинный бег',
      sport: 'run',
      steps: [
        {role: 'work', target_type: 'distance', target_value: 15000,
         intent: 'long'},
      ],
    },
  ],
});

const IMPORT_RESULT = {
  workouts: [
    {
      name: 'Лёгкий бег',
      sport: 'run',
      duration_min: 55.0,
      distance_m: 8000,
      assumptions: [],
      source_text: '',
      steps: [
        {assumption: '', step: {
          id: 's1', role: 'work', sport: 'run',
          target_type: 'distance', target_value: 8000,
          focus: 'hr', focus_value: {zone: 'Z2', pace_min_per_km: '5:13',
                                    intent: 'easy'},
          duration_min: 55.0, label: 'Лёгкий бег', group: 'Лёгкий бег',
          round: null, notes: '',
        }},
      ],
    },
  ],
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

async function loadApp({week, onCommand, onImport, importResult} = {}) {
  setupDom();
  globalThis.__fixture = {
    version: 42,
    seasonWeek: 5,
    currentWeek: 5,
    snapshot: SNAPSHOT,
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
      ],
    },
    onCommand,
    onImport,
    importResult,
  };
  const url = new URL('../../client/app.js', import.meta.url).href;
  await import(`${url}?t=${Date.now()}${Math.random()}`);
  await waitFor(() => document.getElementById('nav').children.length > 0);
}

beforeEach(() => {
  globalThis.__fixture = undefined;
});

/* Открыть меню действий недели. */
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

/* Открыть экран импорта из меню действий недели. */
async function openImport() {
  await openWeekMenu();
  const item = document.querySelector('[data-menu-item="import-workouts"]');
  assert.ok(item, 'в меню нет «Импорт тренировок»');
  click(item);
  await waitFor(() => document.querySelector('#import-text'));
}

/* ------------------------------------------------------------------ тесты */

test('у неактивной недели в меню есть импорт', async () => {
  await loadApp();
  await openWeekMenu();

  assert.ok(document.querySelector('[data-menu-item="import-workouts"]'),
    'в меню нет пункта «Импорт тренировок»');
});

test('в активной неделе в меню нет импорта', async () => {
  await loadApp({week: makeWeek('active')});
  await openWeekMenu();

  assert.ok(!document.querySelector('[data-menu-item="import-workouts"]'),
    'в активной неделе импорт недоступен');
});

test('в закрытой неделе в меню нет импорта', async () => {
  await loadApp({week: makeWeek('closed')});
  await openWeekMenu();

  assert.ok(!document.querySelector('[data-menu-item="import-workouts"]'),
    'в закрытой неделе импорт недоступен');
});

test('в ещё не спланированной неделе кнопка есть', async () => {
  await loadApp({week: null});

  assert.ok(document.querySelector('#import-open'),
    'в неспланированной неделе импортировать тоже можно');
});

test('кнопка открывает поле для JSON', async () => {
  await loadApp();

  await openImport();

  assert.ok(document.querySelector('#import-text'),
    'нет поля ввода JSON');
  assert.ok(document.querySelector('#import-run'),
    'нет кнопки «Распознать»');
});

test('распознавание показывает разобранные тренировки', async () => {
  await loadApp({importResult: IMPORT_RESULT});

  await openImport();
  document.querySelector('#import-text').value = IMPORT_JSON;
  click(document.querySelector('#import-run'));
  await waitFor(() => document.querySelector('#import-add'));

  const text = document.getElementById('picker').textContent.replace(/\s+/g, ' ');
  assert.match(text, /Лёгкий бег/, 'нет названия тренировки');
  assert.match(text, /8,0 км/, 'нет объёма');
});

test('ошибка разбора показывается и ничего не добавляет', async () => {
  const sent = [];
  await loadApp({
    onCommand: (command) => {
      sent.push(command);
      return Promise.resolve({version: 43, data: {status: 'applied'}});
    },
    onImport: () => Promise.reject(
      Object.assign(new Error('это не JSON'), {code: 'invalid_request'}),
    ),
  });

  await openImport();
  document.querySelector('#import-text').value = 'мусор';
  click(document.querySelector('#import-run'));
  await waitFor(() => document.querySelector('#import-error'));

  const text = document.getElementById('picker').textContent;
  assert.match(text, /не JSON/, 'не показан текст ошибки');
  assert.equal(sent.length, 0, 'при ошибке команда отправляться не должна');
});

test('добавление шлёт команду импорта', async () => {
  const sent = [];
  await loadApp({
    importResult: IMPORT_RESULT,
    onCommand: (command) => {
      sent.push(command);
      return Promise.resolve({version: 43, data: {status: 'applied'}});
    },
  });

  await openImport();
  document.querySelector('#import-text').value = IMPORT_JSON;
  click(document.querySelector('#import-run'));
  await waitFor(() => document.querySelector('#import-add'));
  click(document.querySelector('#import-add'));
  await waitFor(() => sent.length > 0);

  assert.equal(sent[0].type, 'bulk_import_workouts');
  assert.equal(sent[0].args.season_week, 5);
  /* Команда несёт исходный JSON: разбор делает сервер, тем же кодом,
   * что и предпросмотр. Клиент не знает доменный вид тренировки. */
  assert.ok(sent[0].args.text, 'исходный JSON не передан');
  assert.equal(sent[0].args.text, IMPORT_JSON);
  assert.ok(sent[0].reason, 'у команды нет причины');
});

test('команда не несёт привязок: разбор делает сервер', async () => {
  const sent = [];
  await loadApp({
    importResult: IMPORT_RESULT,
    onCommand: (command) => {
      sent.push(command);
      return Promise.resolve({version: 43, data: {status: 'applied'}});
    },
  });

  await openImport();
  document.querySelector('#import-text').value = IMPORT_JSON;
  click(document.querySelector('#import-run'));
  await waitFor(() => document.querySelector('#import-add'));
  click(document.querySelector('#import-add'));
  await waitFor(() => sent.length > 0);

  /* Разбор не привязывает тренировку ни к чему: время и окно
   * выбирает пользователь. */
  assert.equal(sent[0].args.actual_id, undefined,
    'привязки к факту быть не должно');
  assert.equal(sent[0].args.workouts, undefined,
    'доменный вид тренировки клиент знать не должен');
});

test('после добавления возвращаемся на неделю', async () => {
  const sent = [];
  await loadApp({
    importResult: IMPORT_RESULT,
    onCommand: (command) => {
      sent.push(command);
      return Promise.resolve({version: 43, data: {status: 'applied'}});
    },
  });

  await openImport();
  document.querySelector('#import-text').value = IMPORT_JSON;
  click(document.querySelector('#import-run'));
  await waitFor(() => document.querySelector('#import-add'));
  click(document.querySelector('#import-add'));
  await waitFor(() => sent.length > 0);
  await waitFor(() => !document.querySelector('#import-add'));

  /* Импорт сделан — и тренировки надо видеть непривязанными: их
   * ставит пользователь сам. */
  assert.ok(!document.querySelector('#import-add'),
    'после импорта должен быть возврат на неделю');
  const text = document.getElementById('picker').textContent.replace(/\s+/g, ' ');
  assert.match(text, /Тренировки добавлены/);
});

test('вставляется несколько тренировок за раз', async () => {
  const sent = [];
  const batchResult = {
    workouts: [
      IMPORT_RESULT.workouts[0],
      {name: 'Интервалы', sport: 'run', duration_min: 43,
       distance_m: 8800, assumptions: [],
       steps: [{assumption: '', step: {
         id: 's2', role: 'work', sport: 'run',
         target_type: 'distance', target_value: 400,
         focus: 'hr', focus_value: {intent: 'interval',
                                   pace_min_per_km: '3:42'},
         duration_min: 43, label: 'Интервалы', group: '8×400м через 200м',
         round: 1, notes: '',
       }}]},
      {name: 'Длинный бег', sport: 'run', duration_min: 84,
       distance_m: 15000, assumptions: [],
       steps: [{assumption: '', step: {
         id: 's3', role: 'work', sport: 'run',
         target_type: 'distance', target_value: 15000,
         focus: 'hr', focus_value: {zone: 'Z2', pace_min_per_km: '5:35',
                                   intent: 'long'},
         duration_min: 84, label: 'Длинный бег', group: 'Длинный бег',
         round: null, notes: '',
       }}]},
    ],
  };
  await loadApp({
    importResult: batchResult,
    onCommand: (command) => {
      sent.push(command);
      return Promise.resolve({version: 43, data: {status: 'applied'}});
    },
  });

  await openImport();
  document.querySelector('#import-text').value = IMPORT_BATCH_JSON;
  click(document.querySelector('#import-run'));
  await waitFor(() => document.querySelector('#import-add'));

  const text = document.getElementById('picker').textContent.replace(/\s+/g, ' ');
  assert.match(text, /Лёгкий бег/, 'нет первой тренировки');
  assert.match(text, /Интервалы/, 'нет второй тренировки');
  assert.match(text, /Длинный бег/, 'нет третьей тренировки');

  click(document.querySelector('#import-add'));
  await waitFor(() => sent.length > 0);

  /* В команду едет исходный JSON целиком — со всеми тренировками. */
  assert.equal(sent[0].args.text, IMPORT_BATCH_JSON);
});

/* ------------------------------------------------------------------ режим импорта */

test('обычный импорт не пугает заменой', async () => {
  await loadApp({importResult: IMPORT_RESULT});

  await openImport();
  document.querySelector('#import-text').value = IMPORT_JSON;
  click(document.querySelector('#import-run'));
  await waitFor(() => document.querySelector('#import-add'));

  /* Без режима замены нет — и лишней плашки тоже. */
  assert.ok(!document.querySelector('#import-mode'),
    'для обычного импорта режим показывать не надо');
  assert.equal(document.querySelector('#import-add').textContent,
    'Добавить в неделю');
});

test('режим замены бега показан до применения', async () => {
  await loadApp({importResult: {...IMPORT_RESULT, action: 'replace_runs'}});

  await openImport();
  document.querySelector('#import-text').value = IMPORT_JSON;
  click(document.querySelector('#import-run'));
  await waitFor(() => document.querySelector('#import-add'));

  const note = document.querySelector('#import-mode');
  assert.ok(note, 'режим замены должен быть виден до подтверждения');
  assert.match(note.textContent, /Беговые тренировки недели будут заменены/);
  assert.match(document.querySelector('#import-add').textContent,
    /Заменить бег и добавить/);
});

test('режим замены недели показан до применения', async () => {
  await loadApp({importResult: {...IMPORT_RESULT, action: 'replace_week'}});

  await openImport();
  document.querySelector('#import-text').value = IMPORT_JSON;
  click(document.querySelector('#import-run'));
  await waitFor(() => document.querySelector('#import-add'));

  const note = document.querySelector('#import-mode');
  assert.ok(note, 'режим замены должен быть виден до подтверждения');
  assert.match(note.textContent, /Тренировки недели будут заменены/);
  assert.match(document.querySelector('#import-add').textContent,
    /Заменить неделю и добавить/);
});

test('в команду импорта едет исходный JSON с режимом', async () => {
  const sent = [];
  const replaceJson = JSON.stringify({
    action: 'replace_runs',
    workouts: [
      {
        name: 'Новый бег',
        sport: 'run',
        steps: [
          {role: 'work', target_type: 'distance', target_value: 5000,
           intent: 'easy'},
        ],
      },
    ],
  });
  await loadApp({
    importResult: {...IMPORT_RESULT, action: 'replace_runs'},
    onCommand: (command) => {
      sent.push(command);
      return Promise.resolve({version: 43, data: {status: 'applied'}});
    },
  });

  await openImport();
  document.querySelector('#import-text').value = replaceJson;
  click(document.querySelector('#import-run'));
  await waitFor(() => document.querySelector('#import-add'));
  click(document.querySelector('#import-add'));
  await waitFor(() => sent.length > 0);

  /* Режим разбирает сервер: команда несёт исходный JSON целиком. */
  assert.equal(sent[0].args.text, replaceJson);
});
