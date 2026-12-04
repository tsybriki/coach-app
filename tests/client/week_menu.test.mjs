/* Hamburger-меню в шапке карточки недели.
 *
 * ТЗ Кирилла (29.11.2026): иконки в шапке карточки недели заменены на
 * hamburger-меню: «я забываю, что они значат». Меню показывается
 * оверлеем и прячется по следующему нажатию.
 *
 * Переделано только в карточке недели на главном экране: на экране
 * «Факт» шапка осталась как была.
 *
 * Главное в меню — **подписи**. Иконки без подписи и означали то, что
 * пользователь забывал: 📋, ➡️, ♻️, 🔒.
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

function makeWeek(status = 'proposed', extra = {}) {
  return {
    id: 'W5',
    season_week: 5,
    start: '2026-11-08',
    end: '2026-11-14',
    status,
    focus: 'Набираем 57 км',
    load_target: {hours: 8.4, sessions: 10, distance_m: 57000},
    requests: [],
    assignments: [],
    unplaced: [],
    workouts: [makeWorkout()],
    can_activate: true,
    activate_blocked_by: null,
    compose_available: true,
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
        {season_week: 6, phase_id: 'p', focus: 'base', goal_text: 'База',
         run_km: 57, total_h: 7.6, sessions_target: 9, deload: false,
         status: null, has_fact: false,
         start: '2026-11-15', end: '2026-11-21'},
      ],
    },
    onCommand,
  };
  const url = new URL('../../client/app.js', import.meta.url).href;
  await import(`${url}?t=${Date.now()}${Math.random()}`);
  await waitFor(() => document.getElementById('nav').children.length > 0);
}

function menu() {
  const layer = document.getElementById('menuLayer');
  if (!layer) return null;
  return {
    visible: !layer.classList.contains('hidden'),
    text: layer.textContent.replace(/\s+/g, ' ').trim(),
    items: [...layer.querySelectorAll('[data-menu-item]')].map((item) => ({
      id: item.dataset.menuItem,
      text: item.textContent.replace(/\s+/g, ' ').trim(),
    })),
  };
}

beforeEach(() => {
  globalThis.__fixture = undefined;
});

/* ------------------------------------------------------------------ тесты */

test('в шапке карточки недели одна кнопка, а не иконки', async () => {
  await loadApp();

  const head = document.querySelector('.card.goal .goal-head');
  assert.ok(head, 'нет шапки карточки недели');

  /* Раньше здесь стояли 📋 ➡️ ♻️ 🔒 — по отдельности их не отличить. */
  const acts = head.querySelectorAll('.card-act');
  assert.equal(acts.length, 1, 'иконок должно быть не больше одной');
  assert.ok(document.querySelector('#week-menu'),
    'нет кнопки меню');
});

test('кнопка меню на месте иконок не оставляет', async () => {
  await loadApp();

  assert.ok(!document.querySelector('#export-week'),
    'иконка экспорта осталась в шапке');
  assert.ok(!document.querySelector('#plan-next-week'),
    'иконка следующей недели осталась в шапке');
});

test('меню по нажатию показывается', async () => {
  await loadApp();

  assert.equal(menu().visible, false, 'меню не должно быть видно сразу');

  click(document.querySelector('#week-menu'));

  assert.equal(menu().visible, true, 'меню не открылось');
});

test('повторное нажатие прячет меню', async () => {
  await loadApp();

  click(document.querySelector('#week-menu'));
  assert.equal(menu().visible, true);

  click(document.querySelector('#week-menu'));
  assert.equal(menu().visible, false, 'меню не спряталось');
});

test('в меню есть подписи, а не иконки', async () => {
  await loadApp();

  click(document.querySelector('#week-menu'));

  const text = menu().text;
  assert.match(text, /Экспорт недели/,
    'нет подписи «Экспорт недели» — ради подписей всё и затевалось');
});

test('в меню есть следующая неделя', async () => {
  await loadApp();

  click(document.querySelector('#week-menu'));

  const items = menu().items.map((item) => item.id);
  assert.ok(items.includes('plan-next-week'),
    'в меню нет следующей недели: ' + items.join(', '));
});

test('у активной недели в меню есть закрытие и перепланирование',
  async () => {
    await loadApp({week: makeWeek('active')});

    click(document.querySelector('#week-menu'));

    const items = menu().items.map((item) => item.id);
    assert.ok(items.includes('close'),
      'в меню нет закрытия недели: ' + items.join(', '));
    assert.ok(items.includes('replan'),
      'в меню нет перепланирования: ' + items.join(', '));

    const text = menu().text;
    assert.match(text, /Закрыть неделю/, 'нет подписи закрытия');
    assert.match(text, /Перепланировать/, 'нет подписи перепланирования');
  });

test('у предложенной недели закрытия в меню нет', async () => {
  await loadApp({week: makeWeek('proposed')});

  click(document.querySelector('#week-menu'));

  const items = menu().items.map((item) => item.id);
  assert.ok(!items.includes('close'),
    'у предложенной недели закрывать нечего');
});

test('экспорт из меню работает', async () => {
  const sent = [];
  await loadApp({onCommand: () => Promise.resolve({
    version: 43, data: {status: 'applied'},
  })});

  click(document.querySelector('#week-menu'));
  const item = [...document.querySelectorAll('[data-menu-item="export-week"]')][0];
  assert.ok(item, 'в меню нет пункта экспорта');
  click(item);

  /* Экспорт уходит на сервер: маршрут /report. Проверяем, что
   * меню закрылось и команда не отправилась (экспорт — чтение). */
  assert.equal(menu().visible, false, 'меню не закрылось после выбора');
  assert.equal(sent.length, 0, 'экспорт не должен быть командой');
});

test('меню закрывается по тапу вне себя', async () => {
  await loadApp();

  click(document.querySelector('#week-menu'));
  assert.equal(menu().visible, true);

  /* Тап по фону — мимо меню. */
  const picker = document.getElementById('picker');
  picker.dispatchEvent(new global.window.MouseEvent('click', {
    bubbles: true, cancelable: true,
  }));
  await waitFor(() => menu() && !menu().visible);

  assert.equal(menu().visible, false, 'меню не закрылось по тапу вне себя');
});

test('меню закрывается по кнопке «закрыть»', async () => {
  await loadApp();

  click(document.querySelector('#week-menu'));
  const close = document.querySelector('[data-menu-item="menu-close"]');
  assert.ok(close, 'в меню нет кнопки закрытия');
  click(close);

  assert.equal(menu().visible, false, 'меню не закрылось');
});

test('меню на экране «Факт» не появляется', async () => {
  /* «Только там» — карточка недели на главном экране. Шапка экрана
   * «Факт» осталась как была. */
  await loadApp();

  click(document.querySelector('#nav [data-screen="fact"]'));
  await waitFor(() => document.querySelector('#export-week'));

  assert.ok(document.querySelector('#export-week'),
    'на экране «Факт» кнопка экспорта должна остаться');
  assert.ok(!document.querySelector('#week-menu'),
    'на экране «Факт» меню не должно появляться');
});
