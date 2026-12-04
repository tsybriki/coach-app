/* Кнопка «Перепланировать остаток» на активной неделе.
 *
 * Команда `replan_remainder`: тренировки без факта возвращаются в
 * план, неделя — в `proposed`, и дальше работает обычный режим
 * propose (пересборка, ручная правка, активация).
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
      {
        id: 'w-2', request_id: 'r2', sport: 'run', kind: 'easy',
        focus: 'Лёгкий бег',
        objective: {name: 'Лёгкий бег', day: 'СР', time: '18:45'},
        duration_min: 45, status: 'planned', actual_id: null, steps: [],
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
    snapshot: SNAPSHOT,
    week: week || makeWeek('proposed'),
    actual: ACTUAL,
    weeks: [],
    details: {},
    sent: [],
    onCommand,
  };
  const url = new URL('../../client/app.js', import.meta.url).href;
  await import(`${url}?t=${Date.now()}${Math.random()}`);
  await waitFor(() => document.querySelectorAll('.slot').length > 0);
}

/* Команды, которые клиент отправил серверу.
 *
 * Перехват — в `sendCommand` заглушки: она зовёт `onCommand` из
 * фикстуры, а та кладёт команду в `fixture.sent`.
 */

/* Открыть меню действий недели и нажать пункт.
 *
 * Действия недели переехали из иконок в меню (ТЗ Кирилла, 29.11.2026):
 * иконки пользователь не запоминал.
 */
async function openMenu() {
  const button = document.querySelector('#week-menu');
  assert.ok(button, 'нет кнопки меню действий недели');
  click(button);
  await waitFor(() => {
    const layer = document.getElementById('menuLayer');
    return layer && !layer.classList.contains('hidden');
  });
}

async function clickMenuItem(itemId) {
  await openMenu();
  const item = document.querySelector(`[data-menu-item="${itemId}"]`);
  assert.ok(item, `в меню нет пункта «${itemId}»`);
  click(item);
}

function sentCommands() {
  return globalThis.__fixture.sent || [];
}

/* Загрузка с перехватом отправленных команд. */
async function loadAppWithCommands(week) {
  const sent = [];
  await loadApp({
    week,
    onCommand: (command) => {
      sent.push(command);
      return Promise.resolve({version: 42, data: {status: 'applied'}});
    },
  });
  globalThis.__fixture.sent = sent;
  return sent;
}

/* ------------------------------------------------------------------ тесты */

beforeEach(() => {
  globalThis.__fixture = undefined;
});

test('активная неделя: в меню есть «Перепланировать остаток»', async () => {
  await loadApp({week: makeWeek('active')});
  await openMenu();

  const item = document.querySelector('[data-menu-item="replan"]');
  assert.ok(item, 'в меню нет «Перепланировать остаток»');
  /* Пункт меню, а не широкая кнопка под текстом: действие нечастое,
   * а кнопка занимает много места на телефоне. */
  assert.match(item.textContent, /Перепланировать остаток/i);
});

test('предложенная неделя: перепланирования в меню нет', async () => {
  /* Перепланировать остаток — действие для недели в процессе.
   * У proposed-недели есть «Предложить заново»: это то же самое. */
  await loadApp({week: makeWeek('proposed')});
  await openMenu();

  assert.ok(!document.querySelector('[data-menu-item="replan"]'),
    'у proposed-недели не должно быть «Перепланировать остаток»');
});

test('закрытая неделя: перепланирования в меню нет', async () => {
  await loadApp({week: makeWeek('closed')});
  await openMenu();

  assert.ok(!document.querySelector('[data-menu-item="replan"]'),
    'у закрытой недели не должно быть «Перепланировать остаток»');
});

test('нажатие шлёт команду replan_remainder', async () => {
  const sent = await loadAppWithCommands(makeWeek('active'));

  await clickMenuItem('replan');
  await waitFor(() => sent.length > 0);

  assert.equal(sent.length, 1, 'команда отправлена не один раз');
  assert.equal(sent[0].type, 'replan_remainder');
  assert.equal(sent[0].args.season_week, 3);
  assert.ok(sent[0].reason, 'у команды нет причины');
});

test('после нажатия неделя остаётся на экране', async () => {
  /* Команда уходит, экран перерисовывается — но не должен ломаться. */
  await loadAppWithCommands(makeWeek('active'));

  await clickMenuItem('replan');
  await waitFor(() => sentCommands().length > 0);
  await waitFor(() => document.getElementById('picker').textContent.trim());

  assert.ok(document.querySelectorAll('#picker .slot').length > 0,
    'экран недели не отрисован после команды');
  assert.ok(document.querySelector('#week-menu'),
    'кнопка меню пропала с экрана');
});

test('двойной тап отправляет команду один раз', async () => {
  /* Пока команда в полёте, кнопка не нажимается: вторая команда
   * пошла бы по устаревшей версии и потеряла бы первую.
   *
   * Второй клик — по **свежей** кнопке: после первой команды экран
   * перерисовывается, и человек тапает по тому, что видит сейчас.
   * Клик по отсоединённому элементу до обработчика не дойдёт и
   * ничего не проверит. */
  await loadAppWithCommands(makeWeek('active'));

  await clickMenuItem('replan');
  const fresh = document.querySelector('#replan');
  if (fresh) click(fresh);
  await waitFor(() => sentCommands().length > 0);
  await new Promise((resolve) => setTimeout(resolve, 50));

  assert.equal(sentCommands().length, 1, 'команда отправлена дважды');
});

test('двойной тап по закрытию отправляет команду один раз', async () => {
  /* Та же защита у закрытия недели: команды недели делят один
   * обработчик, и блокировка должна быть общей, а не у одной кнопки.
   *
   * Второй клик — по свежей кнопке, как тапает человек. */
  await loadAppWithCommands(makeWeek('active'));

  await clickMenuItem('close');
  const fresh = document.querySelector('#close');
  if (fresh) click(fresh);
  await waitFor(() => sentCommands().length > 0);
  await new Promise((resolve) => setTimeout(resolve, 50));

  assert.equal(sentCommands().length, 1, 'команда отправлена дважды');
});
