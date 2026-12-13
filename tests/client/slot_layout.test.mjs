/* Раскладка плашки тренировки на главном экране недели.
 *
 * ТЗ Кирилла (04.12.2026): «какой-то большой отступ на карточках
 * тренировок справа вверху после галочки и километража».
 *
 * Что оказалось:
 *  - `.slot-card .slot` резервировал 72 px справа под кнопки действий
 *    (🔗 привязать, 🗑 удалить). Кнопок на карточке чаще нет — у
 *    выполненной тренировки удалить нельзя, а привязывать уже
 *    привязанное не нужно. Место оставалось пустым на каждой карточке;
 *  - строка «🎯 <фокус>» повторяла название: `focus` у тренировки равен
 *    её названию, и на экране было «Лёгкий кросс» и под ним
 *    «🎯 Лёгкий кросс».
 *
 * Проверяется:
 *  - карточка без кнопок не резервирует место под них;
 *  - карточка с кнопками место резервирует (иначе кнопки наедут на текст);
 *  - название не дублируется строкой фокуса;
 *  - фокус, отличный от названия, показывается.
 */
import {test, beforeEach} from 'node:test';
import assert from 'node:assert/strict';

import {JSDOM} from 'jsdom';
import {readFileSync} from 'node:fs';

/* ------------------------------------------------------------------ фикстуры */

const CSS = readFileSync(
  new URL('../../client/style.css', import.meta.url), 'utf8');

/* Тренировка недели. `actual_id` — факт есть, тренировка выполнена. */
function makeWorkout(extra = {}) {
  return {
    id: 'w-1', request_id: 'r-1', sport: 'run', kind: 'easy',
    focus: 'Лёгкий бег',
    objective: {name: 'Лёгкий бег', day: 'ПН', date: '2026-11-30',
      time: '18:45', slot_id: 'slot-1'},
    duration_min: 55, distance_m: 10000, status: 'planned',
    actual_id: 'a-1', steps: [],
    ...extra,
  };
}

function makeWeek(status = 'proposed', extra = {}) {
  return {
    id: 'W9',
    season_week: 9,
    start: '2026-11-29',
    end: '2026-12-05',
    status,
    focus: 'Набираем 60 км',
    load_target: {hours: 8.7, sessions: 11, distance_m: 60000},
    requests: [],
    assignments: [],
    unplaced: [],
    workouts: [makeWorkout()],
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
  dom = new JSDOM('<!doctype html><html><head><style>' + CSS + '</style></head>'
    + '<body><div id="appbar"></div><div id="picker"></div>'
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

async function loadApp({week} = {}) {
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
  };
  const url = new URL('../../client/app.js', import.meta.url).href;
  await import(`${url}?t=${Date.now()}${Math.random()}`);
  await waitFor(() => document.getElementById('nav').children.length > 0);
}

/* Правая резервированная ширина плашки — в пикселях. */
function paddingRight(element) {
  const value = global.window.getComputedStyle(element).paddingRight;
  return parseFloat(value) || 0;
}

beforeEach(() => {
  globalThis.__fixture = undefined;
});

/* ------------------------------------------------------------------ тесты */

test('карточка без кнопок действий не резервирует место под них', async () => {
  /* Выполненная тренировка: удалить нельзя (есть факт), привязывать
   * уже привязанное не нужно. Кнопок нет — и места под них тоже. */
  await loadApp({week: makeWeek('proposed')});

  const card = document.querySelector('.slot-card');
  assert.ok(card, 'нет карточки тренировки');
  const acts = card.querySelector('.slot-acts');
  assert.ok(!acts || acts.querySelectorAll('button').length === 0,
    'у выполненной тренировки не должно быть кнопок действий');

  assert.ok(paddingRight(card.querySelector('.slot')) < 20,
    'карточка без кнопок резервирует пустое место справа');
});

test('карточка с кнопками действий резервирует место под них', async () => {
  /* Плановая тренировка без факта: её можно удалить (🗑). Кнопка одна —
   * привязывать уже привязанное не нужно. */
  await loadApp({week: makeWeek('proposed', {
    workouts: [makeWorkout({actual_id: null})],
  })});

  const card = document.querySelector('.slot-card');
  const acts = card.querySelector('.slot-acts');
  assert.ok(acts && acts.querySelectorAll('button').length > 0,
    'у плановой тренировки должны быть кнопки действий');

  /* Места должно хватать ровно на кнопки: 10 px от края + 28 px сама
   * кнопка. Иначе кнопка наедет на текст. */
  const buttons = acts.querySelectorAll('button').length;
  assert.ok(paddingRight(card.querySelector('.slot')) >= 10 + 28 * buttons,
    'под кнопки действий должно быть место, иначе они наедут на текст');
});

test('резерв под кнопки не больше, чем нужно', async () => {
  /* Резерв считается по числу кнопок: постоянные 72 px оставляли на
   * карточке с одной кнопкой лишние 34 px пустоты. */
  await loadApp({week: makeWeek('proposed', {
    workouts: [makeWorkout({actual_id: null})],
  })});

  const card = document.querySelector('.slot-card');
  const buttons = card.querySelectorAll('.slot-acts button').length;
  const reserved = paddingRight(card.querySelector('.slot'));
  assert.ok(reserved <= 10 + 28 * buttons + 4 * (buttons - 1),
    `резерв ${reserved} px велик для ${buttons} кнопок`);
});

test('название тренировки не дублируется строкой фокуса', async () => {
  /* `focus` у тренировки равен её названию — значит, строка «🎯 …» была
   * чистым повтором: на экране стояло «Лёгкий бег» и под ним то же
   * самое. */
  await loadApp({week: makeWeek('proposed')});

  const card = document.querySelector('.slot-card');
  const name = card.querySelector('.name').textContent.trim();
  const focusLine = card.querySelector('.focus');
  assert.ok(!focusLine, `строка фокуса повторяет название «${name}»`);
});

test('фокус, отличный от названия, показывается', async () => {
  await loadApp({week: makeWeek('proposed', {
    workouts: [makeWorkout({focus: 'Z6'})],
  })});

  const card = document.querySelector('.slot-card');
  const focusLine = card.querySelector('.focus');
  assert.ok(focusLine, 'фокус, отличный от названия, должен показываться');
  assert.match(focusLine.textContent, /Z6/);
});

test('название тренировки на месте', async () => {
  await loadApp({week: makeWeek('proposed')});

  const card = document.querySelector('.slot-card');
  assert.match(card.querySelector('.name').textContent, /Лёгкий бег/);
});
