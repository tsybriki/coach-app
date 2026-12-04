/* Действия недели — в меню, с подписями.
 *
 * ТЗ Кирилла (29.11.2026): иконки в шапке карточки недели заменены на
 * hamburger-меню — «я забываю, что они значат».
 *
 * Прежний файл проверял, что иконки у действий разные и у них есть
 * подписи в `title`/`aria-label`. Теперь подпись — это текст пункта
 * меню: она видна всегда, а не по наведению. Поэтому смысл проверок
 * тот же, а форма — новая.
 *
 * Импортируется настоящий `client/app.js` — с его рендером и
 * обработчиками клика. Вместо сети и IndexedDB подставляются заглушки.
 */
import {test, beforeEach} from 'node:test';
import assert from 'node:assert/strict';

import {JSDOM} from 'jsdom';

/* ------------------------------------------------------------------ фикстуры */

function makeWeek(status, extra = {}) {
  return {
    id: 'W3',
    season_week: 3,
    start: '2026-10-25',
    end: '2026-10-31',
    status,
    focus: 'Развиваем VO2max',
    load_target: {hours: 6.24, sessions: 7, distance_m: 35000},
    requests: [],
    assignments: [],
    unplaced: [],
    workouts: [
      {
        id: 'w-1', request_id: 'r1', sport: 'run', kind: 'quality', focus: 'Z6',
        objective: {name: 'Качественная: VO2max', day: 'ПН', time: '18:45'},
        duration_min: 51, status: 'done', actual_id: 'a-1', steps: [],
      },
    ],
    summary: null,
    ...extra,
  };
}

const SNAPSHOT = {
  season: {horizon: {start: '2026-10-11', end: '2027-09-18', season_week_count: 49}},
  athlete: {vdot: 48, hr_max: 182, lth: 164, hr_zones: {}},
};

const ACTUAL = [
  {id: 'a-1', date: '2026-10-26', sport: 'run', duration_min: 51,
   distance_m: 8000, linked_workout_id: 'w-1'},
];

/* Макроплан — чтобы была следующая неделя, которую можно предложить. */
const SEASON_PLAN = {
  macro_weeks: [
    {season_week: 3, phase_id: 'base', status: 'active'},
    {season_week: 4, phase_id: 'base'},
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

async function loadApp({week, onCommand} = {}) {
  setupDom();
  globalThis.__fixture = {
    version: 42,
    seasonWeek: 3,
    currentWeek: 3,
    snapshot: SNAPSHOT,
    week: week || makeWeek('active'),
    actual: ACTUAL,
    weeks: [],
    seasonPlan: SEASON_PLAN,
    details: {},
    sent: [],
    onCommand,
  };
  const url = new URL('../../client/app.js', import.meta.url).href;
  await import(`${url}?t=${Date.now()}${Math.random()}`);
  await waitFor(() => document.querySelectorAll('.slot').length > 0);
}

/* Открыть меню действий недели. */
async function openMenu() {
  const button = document.querySelector('#week-menu');
  assert.ok(button, 'нет кнопки меню действий недели');
  click(button);
  await waitFor(() => {
    const layer = document.getElementById('menuLayer');
    return layer && !layer.classList.contains('hidden');
  });
}

/* Пункты меню — по id. */
function menuItems() {
  return [...document.querySelectorAll('[data-menu-item]')].map((item) => ({
    id: item.dataset.menuItem,
    label: item.querySelector('.menu-label')
      ? item.querySelector('.menu-label').textContent.trim()
      : '',
    note: item.querySelector('.menu-note')
      ? item.querySelector('.menu-note').textContent.trim()
      : '',
  }));
}

/* ------------------------------------------------------------------ тесты */

beforeEach(() => {
  globalThis.__fixture = undefined;
});

test('в меню есть все три действия недели', async () => {
  await loadApp({week: makeWeek('active')});
  await openMenu();

  const ids = menuItems().map((item) => item.id);
  assert.ok(ids.includes('plan-next-week'), 'нет следующей недели');
  assert.ok(ids.includes('replan'), 'нет перепланирования');
  assert.ok(ids.includes('close'), 'нет закрытия недели');
});

test('у каждого пункта меню своя подпись', async () => {
  /* Разные иконки у разных действий читались как одно действие.
   * Теперь подпись видна всегда — и она должна различаться. */
  await loadApp({week: makeWeek('active')});
  await openMenu();

  const labels = menuItems()
    .filter((item) => item.id !== 'menu-close')
    .map((item) => item.label);

  assert.ok(labels.every((label) => label), 'какой-то пункт без подписи');
  assert.equal(new Set(labels).size, labels.length,
    `подписи действий повторяются: ${labels.join(' | ')}`);
});

test('подписи объясняют, что делает действие', async () => {
  /* Подпись — это то, ради чего всё затевалось: по иконке человек не
   * понимал, что действие делает. */
  await loadApp({week: makeWeek('active')});
  await openMenu();

  const items = menuItems();
  const replan = items.find((item) => item.id === 'replan');
  assert.match(replan.label + ' ' + replan.note, /остат/i,
    'подпись не говорит, что перепланируется остаток');

  const close = items.find((item) => item.id === 'close');
  assert.match(close.label, /Закрыть неделю/,
    'у закрытия недели нет понятной подписи');
});

test('подпись следующей недели говорит, какая это неделя', async () => {
  await loadApp({week: makeWeek('active')});
  await openMenu();

  const next = menuItems().find((item) => item.id === 'plan-next-week');
  assert.ok(next, 'нет пункта следующей недели');
  assert.match(next.note, /4/, 'в подписи нет номера недели');
});

test('нажатие по пункту меню шлёт команду', async () => {
  const sent = [];
  await loadApp({
    week: makeWeek('active'),
    onCommand: (command) => {
      sent.push(command);
      return Promise.resolve({version: 42, data: {status: 'applied'}});
    },
  });

  await openMenu();
  click(document.querySelector('[data-menu-item="replan"]'));
  await waitFor(() => sent.length > 0);

  assert.equal(sent[0].type, 'replan_remainder');
});

test('нажатие по закрытию недели шлёт команду', async () => {
  const sent = [];
  await loadApp({
    week: makeWeek('active'),
    onCommand: (command) => {
      sent.push(command);
      return Promise.resolve({version: 42, data: {status: 'applied'}});
    },
  });

  await openMenu();
  click(document.querySelector('[data-menu-item="close"]'));
  await waitFor(() => sent.length > 0);

  assert.equal(sent[0].type, 'close_week');
});

test('кнопка меню подписана для человека и для программы', async () => {
  /* Подпись обязательна и человеку, и тесту: у иконки без подписи нет
   * имени. */
  await loadApp({week: makeWeek('active')});

  const el = document.querySelector('#week-menu');
  assert.ok(el, 'нет кнопки меню');
  assert.ok(el.getAttribute('title'), 'у кнопки меню нет title');
  assert.ok(el.getAttribute('aria-label'), 'у кнопки меню нет aria-label');
});

test('закрытие недели выделено в меню', async () => {
  /* Закрытие необратимо — его видно отдельно. */
  await loadApp({week: makeWeek('active')});
  await openMenu();

  const close = document.querySelector('[data-menu-item="close"]');
  assert.ok(close.classList.contains('danger'),
    'закрытие недели не выделено в меню');
});
