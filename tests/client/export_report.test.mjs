/* Экспорт недели: кнопка, копирование в буфер, запасной путь.
 *
 * ТЗ (26.11.2026): отчёт по неделе копируется в буфер обмена одним
 * кликом — чтобы передать в LLM для анализа и правки плана.
 *
 * Что проверяется:
 *  - кнопка экспорта есть на экране недели;
 *  - по клику текст отчёта попадает в буфер;
 *  - при недоступном буфере отчёт показывается текстом (иначе человек
 *    подумал бы, что отчёт скопирован);
 *  - отчёт запрашивается у сервера, а не собирается на клиенте.
 */
import {test} from 'node:test';
import assert from 'node:assert/strict';

import {JSDOM} from 'jsdom';

function makeWeek(status = 'active', extra = {}) {
  return Object.assign({
    id: 'W7',
    season_week: 7,
    start: '2026-11-22',
    end: '2026-11-28',
    status,
    focus: 'Набираем 57 км за 8 тренировок',
    load_target: {hours: 8.4, sessions: 10, distance_m: 57000},
    requests: [],
    assignments: [],
    unplaced: [],
    workouts: [{
      id: 'w-1',
      request_id: 'r-1',
      sport: 'run',
      kind: 'easy',
      focus: 'Z2',
      objective: {name: 'Лёгкий бег', day: 'Пн', date: '2026-11-23'},
      duration_min: 40,
      status: 'planned',
      steps: [],
    }],
  }, extra);
}

const WEEK = makeWeek();

/* Саммари закрытой недели — чтобы экран «Факт» показал итоги. */
const SUMMARY = {
  week_id: 'W6',
  totals: {planned_minutes: 460, actual_minutes: 470},
  verdict: {},
  deviations: [],
  missed: [],
  extra: [],
  intensity: {},
};

const SNAPSHOT = {
  season: {horizon: {start: '2026-10-11', end: '2027-09-18', season_week_count: 49}},
  athlete: {vdot: 49, hr_max: 182, lth: 164, hr_zones: {}},
};

const REPORT = `# Отчёт за неделю: Неделя 7 / Фаза 2 · Порог
- VDOT: 49
- Объём: 57.4 / 57.0 км (5:12 ч)
- Суммарный TSS: 412

## Тренировки недели

| День | Тип (План) | Статус | Км | Мин |
| :--- | :--- | :--- | :--- | :--- |
| Пн | E (10 км) | Выполнено | 10.0 | 55 |
`;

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

/* Загрузка приложения.
 *
 * `clipboard` — подмена буфера: в jsdom его нет, а без него нельзя
 * проверить, что текст доехал.
 */
async function loadApp({clipboardFails = false, onReport, week} = {}) {
  setupDom();
  const copied = [];

  const clipboard = {
    writeText: async (text) => {
      if (clipboardFails) throw new Error('буфер недоступен');
      copied.push(text);
    },
  };
  Object.defineProperty(dom.window.navigator, 'clipboard', {
    value: clipboard, configurable: true,
  });

  const requests = [];
  globalThis.__fixture = {
    version: 42,
    seasonWeek: 7,
    currentWeek: 7,
    today: '2026-11-26',
    snapshot: SNAPSHOT,
    /* `week: null` — недели нет (ещё не спланирована). Отличать от
     * «не задана» нельзя через `||`: null уехал бы в WEEK. */
    week: week === undefined ? WEEK : week,
    actual: [],
    weeks: [],
    details: {},
    onReport: onReport || (() => {
      requests.push('report');
      return Promise.resolve({
        version: 42,
        data: {season_week: 7, markdown: REPORT},
      });
    }),
  };

  const url = new URL('../../client/app.js', import.meta.url).href;
  await import(`${url}?t=${Date.now()}${Math.random()}`);
  await waitFor(() => document.querySelectorAll('.slot').length > 0);
  return {copied, requests};
}

function click(element) {
  element.dispatchEvent(new global.window.MouseEvent('click', {
    bubbles: true, cancelable: true,
  }));
}

function openWeek() {
  click(document.querySelector('#nav [data-screen="week"]'));
}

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

/* ------------------------------------------------------------------ тесты */

test('на экране недели экспорт есть в меню', async () => {
  await loadApp();
  openWeek();

  await openMenu();
  const item = document.querySelector('[data-menu-item="export-week"]');
  assert.ok(item, 'в меню нет экспорта недели');
  assert.match(item.textContent, /Экспорт недели/,
    'у пункта нет подписи — ради подписей всё и затевалось');
});

test('экспорт копирует отчёт в буфер', async () => {
  const {copied} = await loadApp();
  openWeek();

  await clickMenuItem('export-week');
  await waitFor(() => copied.length > 0);

  assert.equal(copied.length, 1, 'в буфер положили не один текст');
  assert.ok(copied[0].includes('# Отчёт за неделю'),
    'в буфер положили не отчёт');
  assert.ok(copied[0].includes('## Тренировки недели'),
    'в отчёте нет блока тренировок');
});

test('после копирования — уведомление', async () => {
  await loadApp();
  openWeek();

  await clickMenuItem('export-week');
  await waitFor(() => {
    const msg = document.querySelector('#msg');
    return msg && /скопирован/i.test(msg.textContent);
  });

  const msg = document.querySelector('#msg');
  assert.match(msg.textContent, /скопирован/i,
    'нет уведомления о копировании');
});

test('отчёт запрашивается у сервера', async () => {
  const {requests} = await loadApp();
  openWeek();

  await clickMenuItem('export-week');
  await waitFor(() => requests.length > 0);

  assert.equal(requests.length, 1, 'отчёт не запрошен у сервера');
});

test('при недоступном буфере отчёт показан текстом', async () => {
  await loadApp({clipboardFails: true});
  openWeek();

  await clickMenuItem('export-week');
  await waitFor(() => document.querySelector('#report-text') !== null);

  const field = document.querySelector('#report-text');
  assert.ok(field, 'отчёт не показан текстом');
  assert.ok(field.value.includes('# Отчёт за неделю'),
    'в поле не тот текст');
});

test('при недоступном буфере сказано, что он недоступен', async () => {
  await loadApp({clipboardFails: true});
  openWeek();

  await clickMenuItem('export-week');
  await waitFor(() => {
    const msg = document.querySelector('#msg');
    return msg && /буфер/i.test(msg.textContent);
  });

  const msg = document.querySelector('#msg');
  assert.match(msg.textContent, /буфер/i,
    'человек должен знать, что отчёт не скопирован');
});

test('экран отчёта закрывается', async () => {
  await loadApp({clipboardFails: true});
  openWeek();

  await clickMenuItem('export-week');
  await waitFor(() => document.querySelector('#report-close') !== null);

  click(document.querySelector('#report-close'));
  await waitFor(() => document.querySelector('#report-text') === null);

  assert.equal(document.querySelector('#report-text'), null,
    'экран отчёта не закрылся');
});


/* ------------------------------------------------------------------ где кнопка */

/* Кнопка экспорта — действие недели, а не «сейчас» или «план».
 *
 * Кирилл (26.11.2026): «я хотел бы видеть её в нескольких местах, но
 * верно самое главное, если я захожу в неделю, которая закрыта, вот я
 * хочу её видеть наверху и на страничке с фактом».
 *
 * Значит: экран «Неделя» (любой статус, включая закрытую) и экран
 * «Факт». Проверяем все три — иначе кнопка пропадёт ровно там, где
 * нужнее всего.
 */

test('экспорт есть в меню активной недели', async () => {
  await loadApp();
  openWeek();
  await openMenu();
  assert.ok(document.querySelector('[data-menu-item="export-week"]'),
    'в меню активной недели нет экспорта');
});

test('экспорт есть в меню закрытой недели', async () => {
  await loadApp({week: makeWeek('closed', {summary: SUMMARY})});
  openWeek();
  await openMenu();
  assert.ok(document.querySelector('[data-menu-item="export-week"]'),
    'в меню закрытой недели нет экспорта');
});

test('кнопка меню на закрытой неделе — в саммари, то есть на виду', async () => {
  /* Саммари закреплено сверху и не прокручивается: кнопка в нём всегда
   * на экране. Кнопка в списке тренировок уехала бы вниз. */
  await loadApp({week: makeWeek('closed', {summary: SUMMARY})});
  openWeek();

  const button = document.querySelector('#week-menu');
  assert.ok(button, 'нет кнопки меню');
  const summary = document.querySelector('.week-summary');
  assert.ok(summary && summary.contains(button),
    'кнопка меню не в закреплённом саммари');
});

test('кнопка экспорта есть на экране факта', async () => {
  /* Экран «Факт» — итоги недели. Отчёт по неделе здесь нужен не
   * меньше: сюда приходят после закрытия, когда разбирают, что
   * получилось. */
  await loadApp({week: makeWeek('closed', {summary: SUMMARY})});
  click(document.querySelector('#nav [data-screen="fact"]'));

  assert.ok(document.querySelector('#export-week'),
    'нет кнопки экспорта на экране факта');
});

test('кнопка экспорта на экране факта — у заголовка, а не внизу', async () => {
  /* Кнопка — иконка в шапке блока, как остальные действия недели. */
  await loadApp({week: makeWeek('closed', {summary: SUMMARY})});
  click(document.querySelector('#nav [data-screen="fact"]'));

  const button = document.querySelector('#export-week');
  const head = document.querySelector('#picker .goal-head');
  assert.ok(head && head.contains(button),
    'кнопка экспорта не в шапке экрана факта');
});

test('экспорт с экрана факта тоже копирует отчёт', async () => {
  const {copied} = await loadApp({week: makeWeek('closed', {summary: SUMMARY})});
  click(document.querySelector('#nav [data-screen="fact"]'));

  /* На экране «Факт» шапка осталась как была: там экспорт — иконка.
   * Меню переделано только в карточке недели (ТЗ Кирилла, 29.11.2026). */
  click(document.querySelector('#export-week'));
  await waitFor(() => copied.length > 0);

  assert.equal(copied.length, 1, 'отчёт не скопирован с экрана факта');
  assert.ok(copied[0].includes('# Отчёт за неделю'));
});


test('кнопка экспорта есть на экране факта и без саммари', async () => {
  /* Неделя активна, саммари ещё нет — экран «Факт» показывает «Факт
   * без саммари». Кнопка экспорта нужна и тут: неделя-то уже идёт. */
  await loadApp({week: makeWeek('active')});
  click(document.querySelector('#nav [data-screen="fact"]'));

  assert.ok(document.querySelector('#export-week'),
    'нет кнопки экспорта на экране факта без саммари');
});

test('на неделе без плана кнопки экспорта нет', async () => {
  /* Неделя не спланирована — экспортировать нечего: ни тренировок,
   * ни факта. Пустая кнопка, которая ничего не даёт, — шум. */
  await loadApp({week: null});
  openWeek();

  assert.equal(document.querySelector('#export-week'), null,
    'на неспланированной неделе кнопка экспорта не нужна');
});
