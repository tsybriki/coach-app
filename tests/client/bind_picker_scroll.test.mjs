/* Привязка тренировки: список окон открывается, не выбрасывая человека
 * наверх.
 *
 * Дефект (Кирилл, 27.12.2026): «когда клацаешь привязать тренировку,
 * список дней открывается внизу, но элементы скроллятся в самый верх.
 * Очень неудобно: привязываешь тренировки, физически внизу, потом
 * скроллишь куда-то, потому что всё уезжает».
 *
 * Что проверяется:
 *  - перерисовка недели (открытие списка окон) не сбрасывает прокрутку
 *    списка тренировок в ноль;
 *  - список окон открывается **под карточкой тренировки**, а не только
 *    под строкой висяка: у тренировки с днём, но без окна, скрепка
 *    стоит на карточке в списке дня, и по ней список окон обязан
 *    открываться;
 *  - список окон показывается в видимой части списка.
 */
import {test, beforeEach} from 'node:test';
import assert from 'node:assert/strict';

import {JSDOM} from 'jsdom';

/* ------------------------------------------------------------------ фикстуры */

const DAYS = [
  ['ВС', '2026-11-22'], ['ПН', '2026-11-23'], ['ВТ', '2026-11-24'],
  ['СР', '2026-11-25'], ['ЧТ', '2026-11-26'], ['ПТ', '2026-11-27'],
  ['СБ', '2026-11-28'],
];

/* Тренировка с днём, но **без окна**: день проставил импорт, а время
 * выбирает человек. У неё есть скрепка «привязать». */
function makeWorkout(index, day, date, slotId = 'win-1') {
  return {
    id: `w-${index}`,
    request_id: `r-${index}`,
    sport: 'run',
    kind: 'easy',
    focus: 'Z2',
    objective: {
      name: `Тренировка ${index}`, day, date, time: '09:00',
      ...(slotId ? {slot_id: slotId} : {}),
    },
    duration_min: 40,
    status: 'planned',
    steps: [],
  };
}

function makeWeek(extra = {}) {
  return {
    id: 'W7',
    season_week: 7,
    start: '2026-11-22',
    end: '2026-11-28',
    status: 'active',
    focus: 'Набираем 57 км за 8 тренировок · работа по плану',
    load_target: {hours: 8.4, sessions: 10, distance_m: 57000},
    requests: [],
    assignments: [],
    unplaced: [],
    workouts: DAYS.map(([day, date], i) => makeWorkout(i + 1, day, date)),
    progress: {
      hours: {actual: 5.7, planned: 8.4},
      sessions: {actual: 7, planned: 10},
      distance_m: {actual: 42800, planned: 58000},
    },
    ...extra,
  };
}

const SNAPSHOT = {
  season: {horizon: {start: '2026-10-11', end: '2027-09-18', season_week_count: 49}},
  athlete: {vdot: 49, hr_max: 182, lth: 164, hr_zones: {}},
};

/* Окна недели — их показывает список окон. */
const SLOTS = DAYS.map(([day, date], i) => ({
  id: `win-${i + 1}`,
  day: day,
  day_name: day,
  start: '09:00',
  end: '10:00',
  capacity_min: 60,
}));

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

async function loadApp({week, today} = {}) {
  setupDom();
  globalThis.__fixture = {
    version: 42,
    seasonWeek: 7,
    currentWeek: 7,
    today,
    snapshot: SNAPSHOT,
    week: week || makeWeek(),
    actual: [],
    weeks: [],
    details: {},
    slots: SLOTS,
  };
  const url = new URL('../../client/app.js', import.meta.url).href;
  await import(`${url}?t=${Date.now()}${Math.random()}`);
  await waitFor(() => document.querySelectorAll('.slot').length > 0);
  await waitFor(() => document.querySelector('.week-trainings') !== null);
}

function click(element) {
  element.dispatchEvent(new global.window.MouseEvent('click', {
    bubbles: true, cancelable: true,
  }));
}

function openWeek() {
  click(document.querySelector('#nav [data-screen="week"]'));
}

/* Прокрутка отложена на кадр — ждём его. */
async function settle() {
  await new Promise((resolve) => setTimeout(resolve, 40));
}

/* Перехват прокрутки списка тренировок.
 *
 * В jsdom нет `scrollTo` — есть только `scrollTop`, и он определён на
 * `Element.prototype`. Перехватываем на прототипе: при рендере
 * `picker.innerHTML` пересоздаёт элементы, и подмена на конкретном узле
 * потерялась бы. */
function trackScroll() {
  const calls = [];
  const proto = globalThis.window.Element.prototype;
  const original = Object.getOwnPropertyDescriptor(proto, 'scrollTop');
  Object.defineProperty(proto, 'scrollTop', {
    configurable: true,
    get() {
      return original.get.call(this);
    },
    set(value) {
      calls.push({el: this, top: value});
      return original.set.call(this, value);
    },
  });
  const originalTo = globalThis.window.Element.prototype.scrollTo;
  if (typeof originalTo === 'function') {
    globalThis.window.Element.prototype.scrollTo = function(arg) {
      calls.push({el: this, top: arg && arg.top});
    };
  }
  return {
    calls,
    restore() {
      Object.defineProperty(proto, 'scrollTop', original);
      if (typeof originalTo === 'function') {
        globalThis.window.Element.prototype.scrollTo = originalTo;
      }
    },
  };
}

/* Прямоугольники: в jsdom раскладки нет, поэтому смещения подставляются
 * вручную — иначе тест не отличит правильный расчёт от неверного.
 *
 * Список — на 300 px ниже; карточка сегодняшней тренировки — на 800 px
 * внутри списка; список окон — на 900 px. */
function stubRects() {
  const proto = globalThis.window.Element.prototype;
  const originalRect = proto.getBoundingClientRect;
  proto.getBoundingClientRect = function() {
    if (this.classList && this.classList.contains('week-trainings')) {
      return {top: 300, bottom: 752, left: 0, right: 366, width: 366,
        height: 452};
    }
    if (this.classList && this.classList.contains('slot-picker')) {
      return {top: 900, bottom: 1100, left: 12, right: 354, width: 342,
        height: 200};
    }
    if (this.dataset && this.dataset.today === 'true') {
      return {top: 800, bottom: 880, left: 12, right: 354, width: 342,
        height: 80};
    }
    return originalRect.call(this);
  };
  return () => { proto.getBoundingClientRect = originalRect; };
}

/* ------------------------------------------------------------------ тесты */

beforeEach(() => {
  globalThis.__fixture = undefined;
});

test('открытие списка окон не выбрасывает список вверх', async () => {
  /* Дефект: прокрутка списка сбрасывалась в ноль при открытии списка
   * окон. Человек, прокрутивший список к тренировке внизу, терял
   * это место. */
  const week = makeWeek({
    workouts: DAYS.map(([day, date], i) => makeWorkout(i + 1, day, date, null)),
  });
  await loadApp({week, today: '2026-11-26'});
  openWeek();
  await settle();

  const restoreRects = stubRects();
  const tracker = trackScroll();
  try {
    /* Прокручиваем список вниз и запоминаем позицию. */
    const list = document.querySelector('.week-trainings');
    list.scrollTop = 300;
    const before = list.scrollTop;
    assert.equal(before, 300, 'прокрутка вниз не удалась — тест не проверит');

    /* Клик по скрепке на тренировке внизу списка. */
    const binds = document.querySelectorAll('[data-bind-pick]');
    assert.ok(binds.length > 0, 'нет кнопок привязки');
    click(binds[binds.length - 1]);
    await settle();

    const after = document.querySelector('.week-trainings').scrollTop;
    assert.notEqual(after, 0,
      'список уехал наверх — позиция человека потеряна');
    /* Прокрутка может сдвинуться: список окон длинный, и его
     * показывают в видимой части. Важно, что это не ноль — позиция
     * человека не потеряна. */
    assert.ok(after > 200,
      `список уехал с 300 на ${after} — человек потерял место`);
  } finally {
    tracker.restore();
    restoreRects();
  }
});

test('список окон открывается под карточкой тренировки', async () => {
  /* Дефект: список окон рисовался только под строкой висяка. У
   * тренировки с днём, но без окна, скрепка стоит на карточке в списке
   * дня — и по ней список окон не открывался вовсе. */
  const week = makeWeek({
    workouts: DAYS.map(([day, date], i) => makeWorkout(i + 1, day, date, null)),
  });
  await loadApp({week, today: '2026-11-26'});
  openWeek();
  await settle();

  const binds = document.querySelectorAll('[data-bind-pick]');
  assert.ok(binds.length > 0, 'нет кнопок привязки');
  assert.ok(!document.querySelector('.slot-picker'),
    'список окон открыт до клика');

  click(binds[0]);
  await settle();

  const picker = document.querySelector('.slot-picker');
  assert.ok(picker, 'список окон не открылся под карточкой тренировки');
  assert.ok(document.querySelectorAll('[data-bind-slot]').length > 0,
    'список окон пуст');
});

test('список окон показывается в видимой части списка', async () => {
  /* Человек нажал скрепку на тренировке внизу — и список окон должен
   * быть тут же, а не под сгибом. */
  const week = makeWeek({
    workouts: DAYS.map(([day, date], i) => makeWorkout(i + 1, day, date, null)),
  });
  await loadApp({week, today: '2026-11-26'});
  openWeek();
  await settle();

  const restoreRects = stubRects();
  const tracker = trackScroll();
  try {
    const binds = document.querySelectorAll('[data-bind-pick]');
    click(binds[0]);
    await settle();

    const list = document.querySelector('.week-trainings');
    const picker = document.querySelector('.slot-picker');
    assert.ok(picker, 'список окон не открылся');

    /* Прокрутка списка должна вести к списку окон: смещение — от
     * позиции окна внутри списка, а не в ноль. */
    const onList = tracker.calls.filter((c) => c.el === list);
    assert.ok(onList.length > 0,
      'список тренировок не прокручен к списку окон');
    const top = onList[onList.length - 1].top;
    /* 900 − 300 − 8 = 592. */
    assert.ok(top > 400,
      `смещение ${top} — похоже на прокрутку в ноль вместо списка окон`);
  } finally {
    tracker.restore();
    restoreRects();
  }
});
