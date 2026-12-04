/* Счётчики недели на экране: часы, сессии, километраж.
 *
 * ТЗ Кирилла (29.11.2026): на этапе планирования, когда удаляешь
 * непривязанные тренировки, счётчики не обновлялись.
 *
 * Пересчёт — на сервере: цель недели пересчитывается при правке
 * тренировок. Клиент рисует то, что пришло в ответе. Здесь проверяется
 * именно это: на экране — цифры ответа, а не что-то зашитое.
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
    objective: {name: 'Лёгкий бег'},
    time: '11:00',
    duration_min: 55,
    distance_m: 7600,
    status: 'planned',
    actual_id: null,
    steps: [],
    ...extra,
  };
}

/* Неделя с тремя величинами прогресса — как их отдаёт сервер. */
function makeWeek(progress, extra = {}) {
  return {
    id: 'W5',
    season_week: 5,
    start: '2026-11-08',
    end: '2026-11-14',
    status: 'proposed',
    focus: 'Набираем 57 км',
    load_target: {hours: 8.4, sessions: 10, distance_m: 57000},
    requests: [],
    assignments: [],
    unplaced: [],
    workouts: [makeWorkout()],
    can_activate: true,
    activate_blocked_by: null,
    compose_available: true,
    progress,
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
    seasonWeek: 5,
    currentWeek: 5,
    snapshot: SNAPSHOT,
    week: week || makeWeek({
      hours: {actual: 0, planned: 8.4},
      sessions: {actual: 0, planned: 10},
      distance_m: {actual: 0, planned: 57000},
    }),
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
  };
  const url = new URL('../../client/app.js', import.meta.url).href;
  await import(`${url}?t=${Date.now()}${Math.random()}`);
  await waitFor(() => document.getElementById('nav').children.length > 0);
}

function counterRows() {
  return [...document.querySelectorAll('.prog-row')]
    .map((row) => row.textContent.replace(/\s+/g, ' ').trim());
}

beforeEach(() => {
  globalThis.__fixture = undefined;
});

/* ------------------------------------------------------------------ тесты */

test('на экране видны все три счётчика', async () => {
  await loadApp();

  const rows = counterRows();
  assert.equal(rows.length, 3, 'счётчиков должно быть три');
  assert.match(rows[0], /ч/, 'нет счётчика часов');
  assert.match(rows[1], /сессий/, 'нет счётчика сессий');
  assert.match(rows[2], /км/, 'нет счётчика километража');
});

test('счётчики показывают цифры ответа сервера', async () => {
  /* Ответ сервера — уже пересчитанные значения. Клиент рисует их. */
  await loadApp({week: makeWeek({
    hours: {actual: 0, planned: 2.8},
    sessions: {actual: 0, planned: 4},
    distance_m: {actual: 0, planned: 31058},
  })});

  const rows = counterRows();
  assert.match(rows[0], /2\.8/, 'часы не из ответа');
  assert.match(rows[1], /4/, 'сессии не из ответа');
  assert.match(rows[2], /31/, 'километраж не из ответа');
});

test('счётчики после удаления показывают новое число', async () => {
  /* Тот же экран, но ответ уже пересчитанный: 4 сессии вместо 10. */
  await loadApp({week: makeWeek({
    hours: {actual: 0, planned: 1.8},
    sessions: {actual: 0, planned: 2},
    distance_m: {actual: 0, planned: 20000},
  })});

  const rows = counterRows();
  assert.match(rows[1], /из 2/, 'число сессий не из ответа');
  assert.match(rows[2], /из 20/, 'километраж не из ответа');
  /* Старое число не должно остаться на экране. */
  assert.ok(!rows[1].includes('10'), 'старое число сессий осталось на экране');
});

test('факт и план показываются вместе', async () => {
  await loadApp({week: makeWeek({
    hours: {actual: 1.5, planned: 2.8},
    sessions: {actual: 2, planned: 4},
    distance_m: {actual: 12000, planned: 31058},
  })});

  const rows = counterRows();
  assert.match(rows[0], /1\.5/, 'нет факта часов');
  assert.match(rows[0], /2\.8/, 'нет плана часов');
});
