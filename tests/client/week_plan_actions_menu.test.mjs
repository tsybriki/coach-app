/* Экран планирования недели: вторая плашка убрана, кнопки — в меню.
 *
 * ТЗ Кирилла (04.12.2026): «Вторую плашку с кнопками удалим, а кнопки
 * перенесем в гамбургер меню».
 *
 * Что проверяется:
 *  - плашки с кнопками на экране недели нет;
 *  - все действия proposed-недели доступны из меню с подписями;
 *  - активация в меню есть, у активной недели — нет;
 *  - заблокированная активация видна в меню и объяснена, а не спрятана;
 *  - из меню открываются экраны «Предложить тренировку» и «Импорт
 *    тренировок»;
 *  - «Предложить заново» и «Активировать неделю» уходят командами.
 */
import {test, beforeEach} from 'node:test';
import assert from 'node:assert/strict';

import {JSDOM} from 'jsdom';

/* ------------------------------------------------------------------ фикстуры */

function makeWeek(status = 'proposed', extra = {}) {
  return {
    id: 'W9',
    season_week: 9,
    start: '2026-11-29',
    end: '2026-12-05',
    status,
    focus: 'Набираем 60 км за 8 тренировок',
    load_target: {hours: 8.7, sessions: 11, distance_m: 60000},
    requests: [],
    assignments: [],
    unplaced: [],
    workouts: [
      {
        id: 'w-1', request_id: 'r1', sport: 'run', kind: 't', focus: 'T',
        objective: {name: 'Работа в пороговом темпе', day: 'ЧТ', time: '10:30'},
        duration_min: 58, status: 'planned', actual_id: null, steps: [],
      },
    ],
    can_activate: true,
    activate_blocked_by: null,
    compose_available: true,
    progress: {
      hours: {actual: 0, planned: 8.7},
      sessions: {actual: 0, planned: 11},
      distance_m: {actual: 0, planned: 60000},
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
    + '<div id="menuLayer" class="hidden"><div id="menuHost"></div></div>'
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
    seasonWeek: 9,
    currentWeek: 9,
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
        {season_week: 9, phase_id: 'p', focus: 'build', goal_text: 'Порог',
         run_km: 60, total_h: 8.7, sessions_target: 8, deload: false,
         status: 'proposed', has_fact: false,
         start: '2026-11-29', end: '2026-12-05'},
      ],
    },
    onCommand,
  };
  const url = new URL('../../client/app.js', import.meta.url).href;
  await import(`${url}?t=${Date.now()}${Math.random()}`);
  await waitFor(() => document.getElementById('nav').children.length > 0);
}

/* Открыть меню действий недели. */
async function openMenu() {
  const button = document.querySelector('#week-menu');
  assert.ok(button, 'нет кнопки меню действий недели');
  button.dispatchEvent(new global.window.MouseEvent('click', {
    bubbles: true, cancelable: true,
  }));
  await waitFor(() => {
    const layer = document.getElementById('menuLayer');
    return layer && !layer.classList.contains('hidden');
  });
}

/* Пункт меню по идентификатору. */
function menuItem(id) {
  return document.querySelector(`[data-menu-item="${id}"]`);
}

beforeEach(() => {
  globalThis.__fixture = undefined;
});

/* ------------------------------------------------------------------ тесты */

/* --------------------------------------------------------------- плашка */

test('второй плашки с кнопками на экране нет', async () => {
  await loadApp({week: makeWeek('proposed')});

  const cards = [...document.querySelectorAll('.card')];
  const actionsCard = cards.find((c) => {
    const head = c.querySelector('.chead');
    return head && /Неделя предложена/.test(head.textContent);
  });
  assert.ok(!actionsCard, 'плашка с кнопками осталась на экране');
});

test('кнопок планирования вне меню нет', async () => {
  await loadApp({week: makeWeek('proposed')});

  for (const id of ['compose-open', 'import-open', 'propose', 'activate']) {
    assert.ok(!document.querySelector(`#${id}`),
      `кнопка #${id} осталась на экране вне меню`);
  }
});

test('в меню есть все действия планирования', async () => {
  await loadApp({week: makeWeek('proposed')});
  await openMenu();

  assert.ok(menuItem('compose-workout'), 'в меню нет «Предложить тренировку»');
  assert.ok(menuItem('import-workouts'), 'в меню нет «Импорт тренировок»');
  assert.ok(menuItem('propose-again'), 'в меню нет «Предложить заново»');
  assert.ok(menuItem('activate-week'), 'в меню нет «Активировать неделю»');
});

test('у каждого пункта меню есть подпись', async () => {
  await loadApp({week: makeWeek('proposed')});
  await openMenu();

  const expected = {
    'compose-workout': /Предложить тренировку/,
    'import-workouts': /Импорт тренировок/,
    'propose-again': /Предложить заново/,
    'activate-week': /Активировать неделю/,
  };
  for (const [id, pattern] of Object.entries(expected)) {
    const item = menuItem(id);
    assert.ok(item, `нет пункта ${id}`);
    assert.match(item.textContent, pattern, `у пункта ${id} нет подписи`);
  }
});

/* ------------------------------------------------------------ активация */

test('у активной недели в меню нет активации', async () => {
  await loadApp({week: makeWeek('active')});
  await openMenu();

  assert.ok(!menuItem('activate-week'),
    'активную неделю активировать нельзя');
});

test('заблокированная активация видна в меню и объяснена', async () => {
  await loadApp({week: makeWeek('proposed', {
    can_activate: false,
    activate_blocked_by: 8,
  })});
  await openMenu();

  const item = menuItem('activate-week');
  assert.ok(item, 'заблокированная активация должна быть видна, а не спрятана');
  assert.match(item.textContent, /недел[ия] 8/,
    'не сказано, почему активация закрыта');
  assert.ok(item.disabled || item.getAttribute('aria-disabled') === 'true',
    'заблокированный пункт не помечен как недоступный');
});

test('незаблокированная активация в меню доступна', async () => {
  await loadApp({week: makeWeek('proposed')});
  await openMenu();

  const item = menuItem('activate-week');
  assert.ok(item, 'нет пункта активации');
  assert.ok(!item.disabled, 'активация должна быть доступна');
});

/* ------------------------------------------------------- переходы экрана */

test('из меню открывается экран «Предложить тренировку»', async () => {
  await loadApp({week: makeWeek('proposed')});
  await openMenu();

  click(menuItem('compose-workout'));

  await waitFor(() => document.querySelector('#compose-text'));
  assert.ok(document.querySelector('#compose-text'),
    'экран ввода пожеланий не открылся');
});

test('из меню открывается экран «Импорт тренировок»', async () => {
  await loadApp({week: makeWeek('proposed')});
  await openMenu();

  click(menuItem('import-workouts'));

  await waitFor(() => document.querySelector('#import-text'));
  assert.ok(document.querySelector('#import-text'),
    'экран импорта не открылся');
});

test('«Предложить заново» из меню уходит командой', async () => {
  const sent = [];
  await loadApp({
    week: makeWeek('proposed'),
    onCommand: (command) => {
      sent.push(command);
      return Promise.resolve({version: 43, data: {status: 'applied'}});
    },
  });
  await openMenu();

  click(menuItem('propose-again'));
  await waitFor(() => sent.length > 0);

  assert.ok(sent.some((c) => c.type === 'propose_week'),
    'команда propose_week не ушла');
});

test('«Активировать неделю» из меню уходит командой', async () => {
  const sent = [];
  await loadApp({
    week: makeWeek('proposed'),
    onCommand: (command) => {
      sent.push(command);
      return Promise.resolve({version: 43, data: {status: 'applied'}});
    },
  });
  await openMenu();

  click(menuItem('activate-week'));
  await waitFor(() => sent.length > 0);

  assert.ok(sent.some((c) => c.type === 'activate_week'),
    'команда activate_week не ушла');
});

/* ------------------------------------------- кнопки у активной недели */

test('в активной неделе нет «Предложить тренировку» и импорта', async () => {
  await loadApp({week: makeWeek('active')});
  await openMenu();

  assert.ok(!menuItem('compose-workout'),
    'в активной неделе план исполняется — добавлять тренировки нельзя');
  assert.ok(!menuItem('import-workouts'),
    'в активной неделе импортировать нельзя');
});
