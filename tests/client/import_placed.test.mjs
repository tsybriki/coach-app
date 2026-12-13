/* Импорт недели с датами: тренировка встаёт на свой день.
 *
 * ТЗ (13.12.2026): импорт недели с датами, группами повторов, трусцой
 * и человеческим описанием в блоке «Зачем».
 *
 * Что проверяется на клиенте:
 *  - тренировка с датой стоит в списке тренировок, на своём дне;
 *  - она не показывается дважды: в списке тренировок и в «Не привязано»;
 *  - у неё есть скрепка: день она знает, а окно выбирает пользователь;
 *  - текст из файла — это блок «Зачем» на экране тренировки.
 */
import {test, beforeEach} from 'node:test';
import assert from 'node:assert/strict';

import {JSDOM} from 'jsdom';

/* ------------------------------------------------------------------ фикстуры */

/* Тренировка импорта: день известен, окна нет. */
function makeImported(extra = {}) {
  return {
    id: 'w-import-1',
    request_id: 'r-import-1',
    sport: 'run',
    kind: 'composed',
    focus: 'Повторы',
    objective: {name: 'Повторы', day: 'ПН', date: '2026-11-23',
      slot_id: '', source_text: 'Стадионная классика.'},
    duration_min: 45,
    distance_m: 11100,
    status: 'planned',
    actual_id: null,
    rationale: 'Стадионная классика.',
    steps: [],
    ...extra,
  };
}

function makeWeek(extra = {}) {
  return {
    id: 'W7',
    season_week: 7,
    start: '2026-11-22',
    end: '2026-11-28',
    status: 'proposed',
    focus: 'Набираем 57 км',
    load_target: {hours: 8.4, sessions: 10, distance_m: 57000},
    requests: [],
    assignments: [],
    unplaced: [{id: 'r-import-1', request_id: 'r-import-1',
      sport: 'run', kind: 'composed', focus: 'Повторы',
      duration_min: 45, name: 'Повторы'}],
    workouts: [makeImported()],
    progress: {
      hours: {actual: 0, planned: 8.4},
      sessions: {actual: 0, planned: 10},
      distance_m: {actual: 0, planned: 57000},
    },
    ...extra,
  };
}

const SNAPSHOT = {
  season: {horizon: {start: '2026-10-11', end: '2027-09-18', season_week_count: 49}},
  athlete: {vdot: 49, hr_max: 182, lth: 164, hr_zones: {}},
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

async function loadApp({week} = {}) {
  setupDom();
  globalThis.__fixture = {
    version: 42,
    seasonWeek: 7,
    currentWeek: 7,
    today: '2026-11-26',
    snapshot: SNAPSHOT,
    week: week || makeWeek(),
    actual: [],
    weeks: [],
    details: {},
  };
  const url = new URL('../../client/app.js', import.meta.url).href;
  await import(`${url}?t=${Date.now()}${Math.random()}`);
  await waitFor(() => document.querySelectorAll('.slot').length > 0);
}

function click(element) {
  element.dispatchEvent(new global.window.MouseEvent('click', {
    bubbles: true, cancelable: true,
  }));
}

/* ------------------------------------------------------------------ тесты */

beforeEach(() => {
  globalThis.__fixture = undefined;
});

test('тренировка с датой стоит в списке тренировок', async () => {
  await loadApp();

  const cards = document.querySelectorAll('.slot-card');
  assert.equal(cards.length, 1, 'тренировка с датой не попала в список');
});

test('тренировка с датой не показывается дважды', async () => {
  /* Запрос остаётся в `unplaced` — но показывать его там, где тренировка
   * уже стоит на своём дне, нельзя: одна тренировка, два раза на экране. */
  await loadApp();

  const unplaced = document.querySelector('.unplaced-list');
  assert.ok(!unplaced, 'тренировка с датой продублирована в «Не привязано»');
});

test('у тренировки с датой есть скрепка: окно выбирает пользователь', async () => {
  await loadApp();

  const bind = document.querySelector('[data-bind-pick]');
  assert.ok(bind, 'у тренировки без окна нет кнопки привязки');
});

test('текст из файла — блок «Зачем» на экране тренировки', async () => {
  await loadApp();

  click(document.querySelector('.slot'));
  await waitFor(() => document.querySelector('#cardHost .rationale'));

  const rationale = document.querySelector('#cardHost .rationale');
  assert.ok(rationale, 'нет блока «Зачем»');
  assert.ok(rationale.textContent.includes('Стадионная классика.'),
    'текст из файла не попал в блок «Зачем»');
});
