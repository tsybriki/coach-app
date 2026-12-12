/* UI-тесты: обход всех экранов и навигация.
 *
 * Импортируется настоящий `client/app.js` — с его рендером и обработчиками
 * клика. Вместо сети и IndexedDB подставляются заглушки (см. helpers/).
 *
 * Проверяем:
 *  - каждый экран отдаёт разметку и не падает;
 *  - навигация между экранами работает;
 *  - открытие тренировки показывает детали, из них можно вернуться;
 *  - блок факта кликабелен (жалоба: «Дармен не посмотреть»);
 *  - число повторов не дублируется в названии сета;
 *  - конфликт версий не оставляет плашку «Состояние изменилось».
 */
import {test, before} from 'node:test';
import assert from 'node:assert/strict';

import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';

import {JSDOM} from 'jsdom';

import {groupBlocks, isSetSteps, nameHasReps, repsLabel, setBlocks, setReps} from '../../client/structure.js';

/* Корень репозитория — для чтения CSS: в jsdom его не положить, а
 * размеры и раскладку задаёт stylesheet. */
const ROOT = fileURLToPath(new URL('../..', import.meta.url));

/* ------------------------------------------------------------------ фикстуры */

const WEEK = {
  id: 'W3',
  season_week: 3,
  start: '2026-10-25',
  end: '2026-10-31',
  status: 'proposed',
  focus: 'Развиваем VO2max',
  load_target: {hours: 6.24, sessions: 7, distance_m: 35000},
  requests: [],
  assignments: [],
  unplaced: [],
  workouts: [
    {
      id: 'w-1',
      request_id: 'r1',
      sport: 'run',
      kind: 'quality',
      focus: 'Z6',
      objective: {name: 'Качественная: VO2max', day: 'ПН', date: '2026-10-26'},
      day: 'ПН',
      date: '2026-10-26',
      slot_id: 'win-ПН-1',
      time: '18:45',
      duration_min: 51,
      status: 'planned',
      actual_id: 'a-1',
      steps: [
        {
          id: 's-warm', role: 'warmup', sport: 'run', target_type: 'time',
          target_value: 15, focus: 'none', focus_value: {zone: 'Z1'},
          duration_min: 15, group: null, round: null, label: null, notes: null,
        },
        {
          id: 's-w1', role: 'work', sport: 'run', target_type: 'distance',
          target_value: 800, focus: 'hr',
          focus_value: {set_reps: 3, zone: 'Z5', hr_target: 164, pace_min_per_km: '4:15'},
          duration_min: 4, group: '3×800м с прогрессией 4:15 → 3:50', round: 1,
          label: null, notes: null,
        },
        {
          id: 's-r1', role: 'rest', sport: 'run', target_type: 'distance',
          target_value: 250, focus: 'hr',
          focus_value: {set_reps: 3, zone: 'Z1', hr_target: 115},
          duration_min: 2, group: '3×800м с прогрессией 4:15 → 3:50', round: 1,
          label: null, notes: null,
        },
        {
          id: 's-w2', role: 'work', sport: 'run', target_type: 'distance',
          target_value: 200, focus: 'hr',
          focus_value: {set_reps: 4, zone: 'Z6', hr_target: 172, pace_min_per_km: '3:45'},
          duration_min: 2, group: '4×200м', round: 1, label: null, notes: null,
        },
      ],
    },
    {
      id: 'w-2',
      request_id: 'r2',
      sport: 'ofp',
      kind: 'ofp',
      focus: 'core',
      objective: {name: 'Core 25мин', day: 'СР', date: '2026-10-28'},
      day: 'СР',
      date: '2026-10-28',
      slot_id: 'win-СР-1',
      time: '17:00',
      duration_min: 25,
      status: 'planned',
      actual_id: null,
      steps: [
        {
          id: 's-c1', role: 'work', sport: 'ofp', target_type: 'reps',
          target_value: 3, focus: 'none', focus_value: {reps: '3×45с'},
          duration_min: 5, group: 'Core circuit', round: null,
          label: 'Планка', notes: 'держать кор',
        },
      ],
    },
  ],
  summary: null,
  progress: {
    hours: {planned: 6.24, actual: 6.07},
    sessions: {planned: 7, actual: 7},
    distance_m: {planned: 35000, actual: 47868},
  },
};

const ACTUAL = [
  {
    id: 'a-1', date: '2026-10-26', sport: 'run', duration_min: 63,
    distance_m: 10300, hr_avg: 133, linked_workout_id: 'w-1',
  },
];

const SNAPSHOT = {
  season: {
    id: 'S1',
    horizon: {start: '2026-10-11', end: '2027-09-18', season_week_count: 49},
    slots: 9, equipment: 3, plans: [],
  },
  athlete: {
    vdot: 51,
    hr_zones: {
      Z1: {low: 100, high: 118},
      Z2: {low: 118, high: 135},
      Z3: {low: 136, high: 150},
      Z4: {low: 150, high: 160},
      Z5: {low: 160, high: 168},
      Z6: {low: 169, high: 172},
      Z7: {low: 173, high: 182},
    },
    hr_zone_names: {
      Z1: 'Восстановление', Z2: 'Лёгкая', Z3: 'Выносливость',
      Z4: 'Темповая', Z5: 'Пороговая', Z6: 'Суперпороговая', Z7: 'VO2max',
    },
    pace_zones: [
      {zone: 'E', name: 'Лёгкий бег', pace: '5:40'},
      {zone: 'M', name: 'Марафонский темп', pace: '4:31'},
      {zone: 'T', name: 'Пороговый темп', pace: '4:11'},
      {zone: 'I', name: 'Интервальный темп', pace: '3:51'},
      {zone: 'R', name: 'Повторный темп', pace: '3:35'},
    ],
    hr_max: 182, rhr: 54, lth: 164, weight_kg: 101.7, injuries: [], form: '—',
  },
};

/* Окна тренировок — как их отдаёт сервер. */
const SLOTS = [
  {id: 'win-ВС-1', day: 0, day_name: 'ВС', start: '11:00', end: '13:00', capacity_min: 120},
  {id: 'win-ПН-1', day: 1, day_name: 'ПН', start: '18:45', end: '20:15', capacity_min: 90},
  {id: 'win-ВТ-1', day: 2, day_name: 'ВТ', start: '09:00', end: '09:30', capacity_min: 30},
  {id: 'win-ВТ-2', day: 2, day_name: 'ВТ', start: '18:30', end: '19:45', capacity_min: 75},
  {id: 'win-СР-1', day: 3, day_name: 'СР', start: '17:00', end: '19:00', capacity_min: 120},
  {id: 'win-ЧТ-1', day: 4, day_name: 'ЧТ', start: '10:30', end: '11:15', capacity_min: 45},
  {id: 'win-ПТ-1', day: 5, day_name: 'ПТ', start: '18:00', end: '19:00', capacity_min: 60},
  {id: 'win-СБ-1', day: 6, day_name: 'СБ', start: '10:00', end: '11:00', capacity_min: 60},
];

/* ------------------------------------------------------------------ окружение */

function setupDom() {
  const dom = new JSDOM(`<!doctype html><html><body>
    <header class="appbar" id="appbar"></header>
    <main class="app" id="picker"></main>
    <main class="app hidden" id="cardWrap"><div id="cardHost"></div></main>
    <main class="app hidden" id="detailWrap"><div id="detailHost"></div></main>
        <div class="menulayer hidden" id="menuLayer"><div class="menu-panel" id="menuHost"></div></div>
    <nav class="bottomnav" id="nav"></nav>
  </body></html>`, {url: 'http://localhost:8080/', pretendToBeVisual: true});

  // В Node `navigator` и `location` — свойства с геттером, обычным
  // присваиванием их не заменить: defineProperty.
  const put = (name, value) => {
    Object.defineProperty(globalThis, name, {
      value, writable: true, configurable: true, enumerable: true,
    });
  };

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

/* Загрузка приложения с заглушками. Каждый вызов — новый экземпляр:
 * модуль с состоянием импортируется один раз, поэтому перезапускаем
 * процесс через уникальный параметр в URL импорта. */
async function loadApp(overrides = {}) {
  setupDom();
  globalThis.__fixture = {
    version: 42,
    seasonWeek: 3,
    snapshot: SNAPSHOT,
    week: overrides.week || WEEK,
    actual: overrides.actual || ACTUAL,
    weeks: [],
    slots: overrides.slots || SLOTS,
    details: overrides.details || {},
    onCommand: overrides.onCommand,
  };

  const url = new URL('../../client/app.js', import.meta.url).href;
  await import(`${url}?t=${Date.now()}${Math.random()}`);
  // приложение грузится асинхронно: ждём, пока отрисунется неделя
  await waitFor(() => document.querySelectorAll('.slot').length > 0);
}

async function waitFor(predicate, timeout = 3000) {
  const started = Date.now();
  while (Date.now() - started < timeout) {
    if (predicate()) return true;
    await new Promise((resolve) => setTimeout(resolve, 10));
  }
  return false;
}

/* Клик по элементу — как настоящий. */
function click(element) {
  element.dispatchEvent(new global.window.MouseEvent('click', {
    bubbles: true, cancelable: true,
  }));
}

/* Вернуться на экран недели: тесты идут по порядку, а состояние
 * приложения общее — после «Факта» плашек тренировок на экране нет. */
function openWeek() {
  click(document.querySelector('#nav [data-screen="week"]'));
}

/* ------------------------------------------------------------------ тесты */

before(async () => {
  await loadApp();
});

test('главный экран: плашки тренировок', () => {
  const slots = document.querySelectorAll('.slot');
  assert.equal(slots.length, 2);
});

/* Блока плана (три плитки) на главном экране нет: он стоял рядом с
 * фактом по тем же трём величинам («7,5 ч · план» и «0 из 7,5 ч»), и
 * это был шум. Графики прогресса при этом остались — они показывают
 * выполнение цели недели. */
test('главный экран: блока плана нет, графики прогресса есть', () => {
  const totals = document.querySelector('.totals-card');
  assert.ok(!totals, 'блок плана недели всё ещё на главном экране');

  const progress = document.querySelector('.progress');
  assert.ok(progress, 'графики прогресса не вернулись');
  const rows = progress.querySelectorAll('.prog-row');
  assert.equal(rows.length, 3, 'ожидались часы, сессии и километраж');
});

test('плашка тренировки: день недели, дата и время', () => {
  openWeek();
  const slot = document.querySelectorAll('.slot')[0];
  const when = slot.querySelector('.slot-head .day');
  assert.ok(when, 'в плашке нет блока с днём');
  const text = when.textContent;
  assert.match(text, /ПН/, 'нет дня недели');
  assert.match(text, /26\s+окт/, 'нет даты');
  assert.match(text, /18:45/, 'нет времени');
});

test('дата тренировки — из данных, а не из соседних', () => {
  openWeek();
  const slots = [...document.querySelectorAll('.slot')];
  const first = slots[0].querySelector('.slot-head .day').textContent;
  const second = slots[1].querySelector('.slot-head .day').textContent;
  assert.match(first, /26\s+окт/);
  assert.match(second, /28\s+окт/);
  assert.notEqual(first, second, 'у разных тренировок одна и та же дата');
});

test('шапка недели: даты по-русски, а не «11-01»', () => {
  openWeek();
  const sub = document.getElementById('appbar').textContent;
  assert.match(sub, /25 окт/, 'в шапке нет даты по-русски');
  assert.match(sub, /31 окт/, 'в шапке нет конца недели');
  assert.doesNotMatch(sub, /\d\d-\d\d/, 'в шапке остались числовые даты');
});

test('карточка атлета: окна тренировок видны', () => {
  click(document.querySelector('#nav [data-screen="athlete"]'));
  const picker = document.getElementById('picker');
  assert.match(picker.textContent, /Окна тренировок/, 'нет блока окон тренировок');
  const rows = picker.querySelectorAll('.win-row');
  assert.equal(rows.length, SLOTS.length, 'не все окна показаны');
  const text = picker.textContent;
  assert.match(text, /ВС/, 'нет дня недели окна');
  assert.match(text, /11:00/, 'нет времени окна');
  assert.match(text, /120\s+мин/, 'нет вместимости окна');
});

test('карточка атлета: пульсовые зоны видны с названиями и границами', () => {
  click(document.querySelector('#nav [data-screen="athlete"]'));
  const picker = document.getElementById('picker');
  const card = [...picker.querySelectorAll('.card')]
    .find((node) => node.textContent.includes('Пульсовые зоны'));
  assert.ok(card, 'нет карточки пульсовых зон');
  const text = card.textContent;
  // Название зоны — по-русски, не код «Z1».
  assert.match(text, /Восстановление/, 'нет названия зоны');
  assert.match(text, /Пороговая/, 'нет названия пороговой зоны');
  // Границы пульса — из профиля.
  assert.match(text, /100\s*[–-]\s*118/, 'нет границ первой зоны');
  assert.match(text, /173\s*[–-]\s*182/, 'нет границ последней зоны');
  // Код зоны — как код, а не как название.
  assert.doesNotMatch(text, /\bZ1\b/, 'на экране остался код зоны');
});

test('карточка атлета: темпы на текущей форме видны всегда', () => {
  click(document.querySelector('#nav [data-screen="athlete"]'));
  const picker = document.getElementById('picker');
  const card = [...picker.querySelectorAll('.card')]
    .find((node) => node.textContent.includes('Темпы на текущей форме'));
  assert.ok(card, 'нет карточки темпов');
  const text = card.textContent;
  assert.match(text, /Пороговый темп/, 'нет названия зоны темпа');
  assert.match(text, /4:11/, 'нет темпа порога');
  assert.match(text, /5:40/, 'нет темпа лёгкого бега');
  // Темп — на километр, единица одна.
  assert.match(text, /\/км/, 'нет единицы «на километр»');
});

test('окна тренировок идут по порядку дней недели', () => {
  click(document.querySelector('#nav [data-screen="athlete"]'));
  const days = [...document.querySelectorAll('.win-row .win-day')]
    .map((node) => node.textContent.trim());
  assert.deepEqual(days, ['ВС', 'ПН', 'ВТ', 'ВТ', 'СР', 'ЧТ', 'ПТ', 'СБ']);
});

test('карточка атлета: окна идут по дням недели, а не как попало', () => {
  click(document.querySelector('#nav [data-screen="athlete"]'));
  const rows = [...document.querySelectorAll('.win-row')];
  const ВТ = rows.filter((row) => row.querySelector('.win-day').textContent.trim() === 'ВТ');
  assert.equal(ВТ.length, 2, 'вторника два окна, но показаны не оба');
  const times = ВТ.map((row) => row.querySelector('.win-time').textContent);
  assert.ok(times[0].startsWith('09:00'), 'утреннее окно вторника не первое');
  assert.ok(times[1].startsWith('18:30'), 'вечернее окно вторника не второе');
});

test('все четыре экрана открываются и не падают', () => {
  const screens = [...document.querySelectorAll('#nav [data-screen]')];
  assert.equal(screens.length, 4);
  for (const button of screens) {
    click(button);
    const id = button.dataset.screen;
    const picker = document.getElementById('picker');
    assert.ok(picker.innerHTML.length > 0, `экран ${id} пуст`);
    assert.ok(!picker.innerHTML.includes('undefined'), `экран ${id} содержит undefined`);
  }
});

/* Нижнее меню — flex, а не сетка с фиксированным числом колонок.
 *
 * Когда разделов было пять, в сетке стояло `repeat(5, 1fr)`. Раздел
 * «Закрыть» убрали — колонок осталось пять, пунктов четыре, и пустая
 * пятая сдвинула всё меню влево. С жёстким числом колонок такое
 * повторится с любым следующим разделом.
 */
test('нижнее меню: пунктов столько, сколько колонок', () => {
  const css = readFileSync(`${ROOT}client/style.css`, 'utf-8');
  /* Правило с display — основное; в media-запросе для широкого экрана
   * правило другое (там только ширина и центрирование). */
  const rules = [...css.matchAll(/\.bottomnav\s*\{([^}]*)\}/g)];
  const main = rules.find((m) => /display\s*:/.test(m[1]));
  assert.ok(main, 'в CSS нет основного правила для нижнего меню');
  assert.match(main[1], /display:\s*flex/,
    'меню должно быть flex: жёсткое число колонок ломает раскладку');
  assert.doesNotMatch(main[1], /grid-template-columns/,
    'в меню не должно быть фиксированного числа колонок');
});

test('нижнее меню: активный пункт отмечен, иконки не обесцвечены', () => {
  const css = readFileSync(`${ROOT}client/style.css`, 'utf-8');
  /* Активный пункт — полоской сверху: это читается на телефоне лучше,
   * чем смена цвета подписи. */
  assert.match(css, /\.bottomnav button\.on::before/,
    'активный пункт не отмечен');
  /* Полный grayscale делает меню серым и выключенным. */
  const ico = css.match(/\.bottomnav \.ico\s*\{([^}]*)\}/);
  assert.ok(ico, 'в CSS нет правила для иконок меню');
  assert.doesNotMatch(ico[1], /grayscale\(1\)/,
    'иконки меню обесцвечены полностью');
});

test('навигация: экран меняется, заголовок соответствует', () => {
  const season = document.querySelector('#nav [data-screen="season"]');
  click(season);
  assert.match(document.getElementById('appbar').textContent, /Сезон/);
  const fact = document.querySelector('#nav [data-screen="fact"]');
  click(fact);
  assert.match(document.getElementById('appbar').textContent, /Факт/);
});

test('детали тренировки открываются по тапу на плашку', async () => {
  openWeek();
  click(document.querySelectorAll('.slot')[0]);
  await waitFor(() => !document.getElementById('cardWrap').classList.contains('hidden'));
  const card = document.getElementById('cardHost').textContent;
  assert.match(card, /Качественная/);
  assert.match(card, /Выполнено/);
});

test('из деталей можно вернуться назад', async () => {
  openWeek();
  click(document.querySelectorAll('.slot')[0]);
  await waitFor(() => document.getElementById('backBtn'));

  const back = document.getElementById('backBtn');
  assert.ok(back, 'нет кнопки «назад»');
  click(back);
  await waitFor(() => document.getElementById('cardWrap').classList.contains('hidden'));
  assert.ok(document.querySelectorAll('.slot').length > 0);
});

test('блок факта кликабелен: у Garmin-факта есть обработчик разбора', () => {
  openWeek();
  click(document.querySelectorAll('.slot')[0]);
  const block = document.querySelector('.actual-block');
  assert.ok(block, 'нет блока факта');
  assert.equal(block.dataset.detail, 'a-1', 'блок факта не привязан к разбору');
  // кнопка внутри — тоже
  assert.ok(document.querySelector('[data-detail="a-1"]'));
});

test('название сета не дублирует число повторов', () => {
  openWeek();
  click(document.querySelectorAll('.slot')[0]);
  const set = document.querySelector('.step-set');
  assert.ok(set, 'нет блока сета');
  const group = set.querySelector('.step-phase').textContent;
  const reps = set.querySelector('.step-reps');
  assert.match(group, /3×800/);
  assert.equal(reps, null, 'число повторов продублировано рядом с названием');
});

test('пауза показывается своим словом: трусца и отдых', async () => {
  // Трусца — это бег, отдых — не бег: в обоих случаях на экране должно
  // быть слово о виде паузы, а не код пульсовой зоны.
  const steps = [
    {
      id: 'w1', role: 'work', sport: 'run', target_type: 'distance',
      target_value: 3200, focus: 'hr',
      focus_value: {set_reps: 3, set_blocks: 2, set_block: 1, zone: 'Z5'},
      duration_min: 12, group: '3×3200м', round: 1,
      label: null, notes: null,
    },
    {
      id: 'r1', role: 'rest', sport: 'run', target_type: 'distance',
      target_value: 200, focus: 'hr',
      focus_value: {set_reps: 3, set_blocks: 2, set_block: 2,
                    pause: 'jog', pause_label: 'трусца', zone: 'Z2'},
      duration_min: 1.1, group: '3×3200м', round: 1,
      label: null, notes: null,
    },
  ];
  const week = {
    ...WEEK,
    workouts: [{
      id: 'w-pause', request_id: 'r-pause', sport: 'run', kind: 'quality',
      focus: 'Порог', objective: {name: 'Порог', day: 'ПН'},
      duration_min: 40, distance_m: 9800, status: 'planned', actual_id: null,
      steps,
    }],
  };
  await loadApp({week});

  openWeek();
  click(document.querySelectorAll('.slot')[0]);
  await waitFor(() => document.querySelector('.step-set'));

  const blocks = [...document.querySelectorAll('.set-block')];
  const jog = blocks.find((b) => b.textContent.includes('трусца'));
  assert.ok(jog, 'в круге нет блока трусцы');
  assert.ok(!jog.textContent.includes('Z2'), 'у трусцы показан код зоны');
});

test('структура набора: круги, а в круге — блоки работы и отдыха', async () => {
  // Набор «6 по 200 через 200»: шесть кругов, у каждого два блока —
  // работа (200 м по 3:35) и отдых (200 м по 5:30).
  const steps = [];
  for (let round = 1; round <= 6; round += 1) {
    steps.push({
      id: `w${round}`, role: 'work', sport: 'run',
      target_type: 'distance', target_value: 200,
      focus: 'pace',
      focus_value: {set_reps: 6, set_blocks: 2, set_block: 1,
                    pace_min_per_km: '3:35'},
      duration_min: 0.67, group: '6×200м через 200м', round,
      label: null, notes: null,
    });
    steps.push({
      id: `r${round}`, role: 'rest', sport: 'run',
      target_type: 'distance', target_value: 200,
      focus: 'hr',
      focus_value: {set_reps: 6, set_blocks: 2, set_block: 2, zone: 'Z2'},
      duration_min: 1.1, group: '6×200м через 200м', round,
      label: 'отдых', notes: null,
    });
  }
  const week = {
    ...WEEK,
    workouts: [{
      id: 'w-set', request_id: 'r-set', sport: 'run', kind: 'quality',
      focus: 'Интервалы', objective: {name: 'Интервалы', day: 'ПН'},
      duration_min: 12, distance_m: 2400, status: 'planned', actual_id: null,
      steps,
    }],
  };
  await loadApp({week});

  openWeek();
  click(document.querySelectorAll('.slot')[0]);
  await waitFor(() => document.querySelector('.step-set'));

  const rounds = document.querySelectorAll('.step-set .set-round');
  assert.equal(rounds.length, 6, 'шесть кругов, а не плоский список шагов');

  const firstRound = rounds[0].querySelectorAll('.set-block');
  assert.equal(firstRound.length, 2, 'в круге два блока: работа и отдых');
  assert.match(firstRound[0].textContent, /работа/);
  assert.match(firstRound[0].textContent, /200 м/);
  assert.match(firstRound[0].textContent, /3:35/);
  assert.match(firstRound[1].textContent, /отдых/);
});

test('плашка «Состояние изменилось» не остаётся после конфликта версий', async () => {
  // Команда отвечает конфликтом версий один раз, потом проходит.
  let calls = 0;
  await loadApp({
    onCommand: (command) => {
      calls += 1;
      if (calls === 1) {
        const error = new Error('версия разошлась');
        error.code = 'version_conflict';
        return Promise.reject(error);
      }
      return Promise.resolve({version: 42, data: {status: 'applied'}});
    },
  });

  openWeek();
  click(document.querySelectorAll('.slot')[0]);
  await waitFor(() => document.querySelector('.actual-block'));

  const unlink = document.querySelector('[data-unlink]');
  click(unlink);
  await waitFor(() => !document.querySelector('.msg'), 3000);

  const message = document.querySelector('.msg');
  assert.equal(message, null, 'плашка про состояние осталась на экране');
});

test('структура: сет собирается из шагов с номерами повтора', () => {
  const steps = WEEK.workouts[0].steps.filter((step) => step.round !== null);
  assert.equal(setReps(steps), 3);
});

test('название сета: повторы распознаются', () => {
  assert.equal(nameHasReps('3×800м с прогрессией 4:15 → 3:50'), true);
  assert.equal(nameHasReps('4×200м'), true);
  assert.equal(nameHasReps('Core circuit'), false);
  assert.equal(nameHasReps(''), false);
  assert.equal(nameHasReps(null), false);
});

test('число повторов — из плана, а не из числа шагов', () => {
  const steps = [{focus_value: {set_reps: 3}}, {focus_value: {set_reps: 3}}];
  assert.equal(setReps(steps), 3);
  assert.equal(setReps([{focus_value: {}}, {focus_value: {}}]), 2);
  assert.equal(setReps([]), 0);
});

test('склонение числа повторов', () => {
  assert.equal(repsLabel(1), '1 повтор');
  assert.equal(repsLabel(3), '3 повтора');
  assert.equal(repsLabel(5), '5 повторов');
  assert.equal(repsLabel(11), '11 повторов');
  assert.equal(repsLabel(21), '21 повтор');
});

test('структура: два набора с одинаковым названием — два блока', () => {
  // Два разных набора («6×200» и «5×400») нельзя склеить в один блок:
  // у них разный объём, разный отдых и разное число повторов.
  const steps = [
    {group: '6×200м через 200м', round: 1, focus_value: {set_reps: 6}},
    {group: '6×200м через 200м', round: 2, focus_value: {set_reps: 6}},
    {group: '5×400м', round: 1, focus_value: {set_reps: 5}},
    {group: '5×400м', round: 2, focus_value: {set_reps: 5}},
  ];

  const blocks = groupBlocks(steps);

  assert.equal(blocks.length, 2);
  assert.equal(setReps(blocks[0].steps), 6);
  assert.equal(setReps(blocks[1].steps), 5);
});

test('структура: два одинаково названных набора — всё равно два блока', () => {
  // Название может совпасть (например, два одинаковых «6×200»), но
  // второй набор начинается с круга 1 — значит это другой набор.
  const steps = [
    {group: '6×200м', round: 1, focus_value: {set_reps: 6}},
    {group: '6×200м', round: 2, focus_value: {set_reps: 6}},
    {group: '6×200м', round: 1, focus_value: {set_reps: 6}},
    {group: '6×200м', round: 2, focus_value: {set_reps: 6}},
  ];

  const blocks = groupBlocks(steps);

  assert.equal(blocks.length, 2);
  assert.equal(blocks[0].steps.length, 2);
  assert.equal(blocks[1].steps.length, 2);
});

test('структура: чередование работы и отдыха не рвёт блок', () => {
  const steps = [
    {group: '6×200м через 200м', round: 1, role: 'work', focus_value: {set_reps: 6}},
    {group: '6×200м через 200м', round: 1, role: 'rest', focus_value: {set_reps: 6}},
    {group: '6×200м через 200м', round: 2, role: 'work', focus_value: {set_reps: 6}},
    {group: '6×200м через 200м', round: 2, role: 'rest', focus_value: {set_reps: 6}},
  ];

  const blocks = groupBlocks(steps);

  assert.equal(blocks.length, 1);
  assert.equal(blocks[0].steps.length, 4);
  assert.equal(setReps(blocks[0].steps), 6);
});

test('набор из одного показанного шага — тоже набор', () => {
  // В превью разбора может быть показан только первый круг набора.
  // Это всё равно набор: без этого он выглядит отдельной работой без
  // названия.
  const steps = [{group: '5×400м через 200м', round: 1, focus_value: {set_reps: 5}}];

  assert.equal(isSetSteps(steps), true);
  assert.equal(setReps(steps), 5);
});

test('обычный шаг без круга — не набор', () => {
  assert.equal(isSetSteps([{group: null, round: null}]), false);
  assert.equal(isSetSteps([]), false);
});

test('структура: у набора есть блоки круга', () => {
  // «6 по 200 через 200»: внутри набора круги, у круга — два блока:
  // работа (200 м по 3:35) и отдых (200 м по 5:30).
  const steps = [];
  for (let round = 1; round <= 6; round += 1) {
    steps.push({
      group: '6×200м через 200м', round, role: 'work',
      focus_value: {set_reps: 6, set_blocks: 2, set_block: 1,
                    pace_min_per_km: '3:35'},
    });
    steps.push({
      group: '6×200м через 200м', round, role: 'rest',
      focus_value: {set_reps: 6, set_blocks: 2, set_block: 2, zone: 'Z2'},
    });
  }

  const blocks = groupBlocks(steps);
  assert.equal(blocks.length, 1, 'весь набор — один блок');

  const rounds = setBlocks(blocks[0].steps);
  assert.equal(rounds.length, 6, 'шесть кругов');
  assert.equal(rounds[0].steps.length, 2, 'в круге два блока: работа и отдых');
  assert.equal(rounds[0].steps[0].role, 'work');
  assert.equal(rounds[0].steps[1].role, 'rest');
  assert.equal(rounds[0].steps[0].focus_value.pace_min_per_km, '3:35');
});

test('структура: блок без кругов — пустой список кругов', () => {
  assert.deepEqual(setBlocks([{group: null, round: null}]), []);
  assert.deepEqual(setBlocks([]), []);
});

test('информационная плашка гаснет сама', async () => {
  await loadApp();
  openWeek();
  click(document.querySelectorAll('.slot')[1]);
  await waitFor(() => document.getElementById('backBtn'));

  // «Загрузить факт из Garmin» — информационное сообщение
  const pull = document.getElementById('pull');
  assert.ok(pull, 'нет кнопки загрузки факта');
  click(pull);
  await waitFor(() => document.querySelector('.msg'));

  const kind = document.querySelector('.msg').className;
  assert.ok(!kind.includes('error'), 'информационное сообщение помечено как ошибка');

  // через 4 секунды плашка исчезает сама
  await waitFor(() => !document.querySelector('.msg'), 6000);
  assert.equal(document.querySelector('.msg'), null, 'плашка не исчезла сама');
});

test('плашку можно закрыть тапом', async () => {
  await loadApp();
  openWeek();
  click(document.querySelectorAll('.slot')[1]);
  await waitFor(() => document.getElementById('backBtn'));

  click(document.getElementById('pull'));
  await waitFor(() => document.querySelector('.msg'));

  click(document.getElementById('msg'));
  assert.equal(document.querySelector('.msg'), null, 'тап по плашке не закрыл её');
});

/* ------------------------------------------- разбор: третий уровень */

const DETAIL = {
  actual_id: 'a-1',
  duration_s: 3780,
  elapsed_s: 3780,
  distance_m: 10300,
  ascent_m: 19,
  descent_m: 17,
  avg_hr: 133,
  max_hr: 178,
  avg_cadence: 77,
  max_cadence: 119,
  avg_power_w: null,
  max_power_w: null,
  normalized_power_w: null,
  calories: 844,
  hr_zone_minutes: {Z1: 7, Z2: 33, Z3: 8},
  cadence_source: 'stryd',
  power_source: 'stryd',
  splits: [
    {index: 1, duration_s: 600, distance_m: 1000, avg_hr: 140, max_hr: 150,
      avg_cadence: 80, avg_speed_mps: 1.667, ascent_m: 5},
  ],
  series: {
    hr: [[0, 100], [15, 130], [30, 140]],
    cadence: [[0, 80], [15, 84], [30, 82]],
    power: [],
    distance: [],
  },
};

test('разбор — отдельный экран третьего уровня', async () => {
  await loadApp({details: {'a-1': DETAIL}});
  openWeek();
  click(document.querySelectorAll('.slot')[0]);
  await waitFor(() => document.getElementById('backBtn'));

  click(document.querySelector('[data-detail]'));
  await waitFor(() => !document.getElementById('detailWrap').classList.contains('hidden'));

  assert.ok(!document.getElementById('detailWrap').classList.contains('hidden'),
    'экран разбора не открылся');
  assert.ok(document.getElementById('cardWrap').classList.contains('hidden'),
    'карточка тренировки осталась видна');
  assert.ok(document.getElementById('picker').classList.contains('hidden'),
    'список недели остался виден');
  // содержимое — в третьем хосте, а не внизу карточки
  assert.equal(document.querySelectorAll('#detailHost .metric').length, 8);
  assert.equal(document.querySelectorAll('#detailHost svg.chart').length, 2);
  assert.equal(document.querySelector('#detail-block').innerHTML, '',
    'разбор остался в карточке тренировки');
});

test('из разбора «назад» возвращает к тренировке', async () => {
  await loadApp({details: {'a-1': DETAIL}});
  openWeek();
  click(document.querySelectorAll('.slot')[0]);
  await waitFor(() => document.getElementById('backBtn'));
  click(document.querySelector('[data-detail]'));
  await waitFor(() => !document.getElementById('detailWrap').classList.contains('hidden'));

  click(document.getElementById('backBtn'));
  await waitFor(() => document.getElementById('cardWrap').classList.contains('hidden') === false);

  assert.ok(!document.getElementById('cardWrap').classList.contains('hidden'),
    'не вернулись к тренировке');
  assert.ok(document.getElementById('detailWrap').classList.contains('hidden'),
    'экран разбора не закрылся');
  assert.match(document.getElementById('appbar').textContent, /Качественная/);
});

test('шапка разбора показывает факт, а не неделю', async () => {
  await loadApp({details: {'a-1': DETAIL}});
  openWeek();
  click(document.querySelectorAll('.slot')[0]);
  await waitFor(() => document.getElementById('backBtn'));
  click(document.querySelector('[data-detail]'));
  await waitFor(() => !document.getElementById('detailWrap').classList.contains('hidden'));

  const bar = document.getElementById('appbar').textContent;
  assert.match(bar, /10.3 км/);
  assert.match(bar, /Бег/);
  assert.ok(!bar.includes('Неделя 3'), 'в шапке разбора остался заголовок недели');
});

test('история: свайп назад убирает уровень за уровнем', async () => {
  await loadApp({details: {'a-1': DETAIL}});
  openWeek();
  click(document.querySelectorAll('.slot')[0]);
  await waitFor(() => document.getElementById('backBtn'));
  click(document.querySelector('[data-detail]'));
  await waitFor(() => !document.getElementById('detailWrap').classList.contains('hidden'));

  // назад → тренировка
  history.back();
  await waitFor(() => document.getElementById('detailWrap').classList.contains('hidden'));
  assert.ok(!document.getElementById('cardWrap').classList.contains('hidden'),
    'после свайпа назад ждём тренировку, а не список');

  // назад → список недели
  history.back();
  await waitFor(() => document.getElementById('picker').classList.contains('hidden') === false);
  assert.ok(!document.getElementById('picker').classList.contains('hidden'),
    'после второго свайпа назад ждём список недели');
  assert.ok(document.getElementById('cardWrap').classList.contains('hidden'));
});

test('кнопка «назад» убирает уровень за уровнем', async () => {
  await loadApp({details: {'a-1': DETAIL}});
  openWeek();
  click(document.querySelectorAll('.slot')[0]);
  await waitFor(() => document.getElementById('backBtn'));

  click(document.querySelector('[data-detail]'));
  await waitFor(() => !document.getElementById('detailWrap').classList.contains('hidden'));

  // назад: разбор → тренировка
  click(document.getElementById('backBtn'));
  await waitFor(() => document.getElementById('detailWrap').classList.contains('hidden'));
  assert.ok(!document.getElementById('cardWrap').classList.contains('hidden'),
    'после первого «назад» ждём тренировку');

  // назад: тренировка → список
  click(document.getElementById('backBtn'));
  await waitFor(() => document.getElementById('picker').classList.contains('hidden') === false);
  assert.ok(!document.getElementById('picker').classList.contains('hidden'),
    'после второго «назад» ждём список недели');
  assert.ok(document.getElementById('cardWrap').classList.contains('hidden'));
});

test('переход в раздел работает по тапу на кнопку, иконку и подпись', async () => {
  await loadApp();
  openWeek();

  // тап по самой кнопке
  click(document.querySelector('#nav [data-screen="fact"]'));
  assert.match(document.getElementById('appbar').textContent, /Факт/);

  // тап по иконке внутри кнопки
  click(document.querySelector('#nav [data-screen="season"] .ico'));
  assert.match(document.getElementById('appbar').textContent, /Сезон/);

  // тап по подписи внутри кнопки
  click(document.querySelector('#nav [data-screen="athlete"] .lbl'));
  assert.match(document.getElementById('appbar').textContent, /Атлет/);
});

test('тап по иконке раздела не остаётся на прежнем экране', async () => {
  await loadApp();
  openWeek();
  const before = document.getElementById('appbar').textContent;

  click(document.querySelector('#nav [data-screen="fact"] .ico'));

  const after = document.getElementById('appbar').textContent;
  assert.notEqual(before, after, 'экран не сменился');
  assert.match(after, /Факт/);
});

test('переключение раздела не вызывает перезагрузку данных', async () => {
  await loadApp();
  openWeek();

  const callsBefore = globalThis.__fixture.snapshotCalls || 0;

  const started = Date.now();
  click(document.querySelector('#nav [data-screen="season"] .ico'));
  const elapsed = Date.now() - started;

  assert.match(document.getElementById('appbar').textContent, /Сезон/);
  assert.ok(elapsed < 500, `переключение заняло ${elapsed} мс — слишком долго`);
  assert.equal(globalThis.__fixture.snapshotCalls || 0, callsBefore,
    'переключение раздела перезагрузило данные — это и есть задержка');
});

test('событие с той же версией не перезагружает данные', async () => {
  await loadApp();
  const before = document.getElementById('appbar').textContent;

  // SSE событие с актуальной версией — перезагрузки быть не должно
  const subscribers = globalThis.__subscribers || [];
  assert.ok(subscribers.length, 'подписчика SSE нет');
  for (const subscriber of subscribers) {
    subscriber({version: globalThis.__fixture.version, changed: []});
  }

  // экран не должен измениться и не должен сброситься
  await new Promise((resolve) => setTimeout(resolve, 50));
  assert.equal(document.getElementById('appbar').textContent, before);
});

/* ------------------------------------------------- скорость переключения */

/* Главные экраны приложения — по порядку нижнего меню. */
const MAIN_SCREENS = ['week', 'fact', 'season', 'athlete'];

/* Допустимое время переключения экрана.
 *
 * Замер идёт от клика до отрисованного кадра: `requestAnimationFrame`
 * после обработчика. Это то, что человек видит как «переключилось».
 *
 * Порог generous: 400 мс — это уже заметно глазом, но на медленном
 * телефоне с троттлингом проходит. Проверка не должна ломаться от
 * чужого шума, но должна ловить настоящее «несколько секунд».
 */
const SCREEN_SWITCH_BUDGET_MS = 400;

/* Замер переключения: клик → кадр нарисован.
 *
 * Замер идёт внутри страницы (`window.eval`), а не в Node: иначе в
 * результат попадёт время на передачу команды, а не время отрисовки.
 */
function measureSwitch(screen) {
  // `requestAnimationFrame` в jsdom есть не везде — ждём следующий
  // такт через setTimeout(0): это ближе всего к «кадр готов».
  const script = `(function () {
    var button = document.querySelector('#nav [data-screen="${screen}"]');
    if (!button) return Promise.resolve(-1);
    var started = performance.now();
    button.click();
    return new Promise(function (resolve) {
      setTimeout(function () {
        resolve(performance.now() - started);
      }, 0);
    });
  })()`;

  return window.eval(script);
}

/* Прокликивание всех главных экранов с замером каждого перехода.
 *
 * Проверяем не «стало ли быстрее», а «не тормозит ли»: каждый переход
 * должен уложиться в бюджет. Если снова появится перезагрузка данных
 * при переключении (как было с расхождением версий SSE), переход
 * выйдет за пределы.
 */
test('прокликивание главных экранов: каждый переход в пределах бюджета', async () => {
  await loadApp();
  openWeek();

  const timings = [];
  for (const screen of MAIN_SCREENS) {
    const elapsed = await measureSwitch(screen);
    timings.push({screen, elapsed});

    // подсветка активного раздела — сразу после перехода
    const button = document.querySelector(`#nav [data-screen="${screen}"]`);
    assert.ok(button, `кнопки ${screen} нет в меню`);
    assert.ok(button.classList.contains('on'),
      `экран ${screen} не отмечен как текущий`
      + ` (отмечен: ${document.querySelector('#nav .on')?.dataset.screen})`);
  }

  // ни один переход не превысил бюджет
  const slow = timings.filter((t) => t.elapsed > SCREEN_SWITCH_BUDGET_MS);
  assert.equal(slow.length, 0,
    `медленные переходы: ${slow.map((t) => `${t.screen} ${t.elapsed}мс`).join(', ')}`
    + ` (бюджет ${SCREEN_SWITCH_BUDGET_MS}мс)`);
});

test('переключение туда-обратно тоже быстрое', async () => {
  await loadApp();
  openWeek();

  const order = ['fact', 'season', 'athlete', 'week'];
  const timings = [];
  for (let i = 0; i < 2; i += 1) {
    for (const screen of order) {
      timings.push({screen, elapsed: await measureSwitch(screen)});
    }
  }

  const worst = timings.reduce((a, b) => (b.elapsed > a.elapsed ? b : a));
  assert.ok(worst.elapsed <= SCREEN_SWITCH_BUDGET_MS,
    `самый медленный переход: ${worst.screen} ${worst.elapsed}мс`);
});

test('переключение не накапливает задержку', async () => {
  await loadApp();
  openWeek();

  // measureSwitch возвращает число миллисекунд.
  const first = await measureSwitch('season');
  for (let i = 0; i < 10; i += 1) {
    await measureSwitch('fact');
    await measureSwitch('season');
  }
  const last = await measureSwitch('season');

  // Замер в jsdom — единицы миллисекунд, шум огромный. Поэтому
  // сравниваем не точные числа, а бюджет: накопление задержки (утечка
  // подписок, растущий кэш) вывело бы переход за пределы.
  assert.ok(first >= 0, `замер не получился: ${first}`);
  assert.ok(first <= SCREEN_SWITCH_BUDGET_MS,
    `первый переход: ${first}мс`);
  assert.ok(last <= SCREEN_SWITCH_BUDGET_MS,
    `после двадцати переходов: ${last}мс — задержка накапливается`);
});

/* Медленный сервер не должен задерживать переключение экрана.
 *
 * Проверяем две вещи: переход укладывается в бюджет и НЕ ходит на
 * сервер. Второе важнее: экран строится из уже загруженных данных,
 * поэтому переключение не должно начинать перезагрузку. Если начнёт —
 * «несколько секунд» вернутся, когда сервер думает.
 */
test('медленный сервер не задерживает переключение экрана', async () => {
  await loadApp();
  // дальше сервер отвечает медленно
  globalThis.__fixture.delayMs = 600;
  openWeek();

  const callsBefore = globalThis.__fixture.snapshotCalls || 0;
  const elapsed = await measureSwitch('season');

  assert.ok(elapsed <= SCREEN_SWITCH_BUDGET_MS,
    `переключение ждало сервер: ${elapsed}мс (бюджет ${SCREEN_SWITCH_BUDGET_MS}мс)`);
  assert.match(document.getElementById('appbar').textContent, /Сезон/);
  assert.equal(globalThis.__fixture.snapshotCalls || 0, callsBefore,
    'переключение экрана пошло на сервер — на медленном канале это секунды');
});

test('день недели — название, даже если пришёл номером', async () => {
  // В данных `objective.day` лежит номер (0 — воскресенье): на экране
  // должен быть «ВС», а не «0».
  const week = JSON.parse(JSON.stringify(WEEK));
  week.workouts[0].objective.day = 0;
  week.workouts[0].day = 0;
  await loadApp({week});
  openWeek();
  // Ищем по id, а не по позиции: сортировка по дню тоже должна работать.
  const slot = document.querySelector('.slot[data-slot="w-1"]');
  assert.ok(slot, 'тренировка w-1 не найдена');
  const text = slot.querySelector('.slot-head .day').textContent;
  assert.match(text, /ВС/, `день показан как «${text.trim()}», а не «ВС»`);
  assert.doesNotMatch(text, /\b0\b/, 'показан номер дня');
  // И осталась на месте по порядку дней: вс — первый день недели.
  const first = document.querySelectorAll('.slot')[0];
  assert.equal(first.dataset.slot, 'w-1', 'тренировка уехала из своего дня');
});

test('кнопка «обновить» обновляет и код, а не только данные', async () => {
  // Тест последний: он перезагружает приложение, а состояние общее.
  await loadApp();

  // Считаем переходы страницы: `updateShell` переоткрывает её с новым
  // параметром `v`, чтобы браузерный кэш не отдал старый app.js.
  //
  // `location` в jsdom — read-only, поэтому подменяем объект целиком
  // через defineProperty (как это делает setupDom).
  const replaced = [];
  const original = globalThis.location;
  Object.defineProperty(globalThis, 'location', {
    value: {
      ...original,
      href: original.href,
      origin: original.origin,
      replace: (url) => replaced.push(String(url)),
    },
    writable: true,
    configurable: true,
    enumerable: true,
  });
  try {
    click(document.querySelector('#refresh'));
    await waitFor(() => replaced.length > 0, 2000);
    assert.equal(replaced.length, 1, 'страница не переоткрыта');
    assert.match(replaced[0], /[?&]v=\d+/, 'в адресе нет метки новой версии');
  } finally {
    Object.defineProperty(globalThis, 'location', {
      value: original,
      writable: true,
      configurable: true,
      enumerable: true,
    });
  }
});

test('без окон тренировок карточка атлета не ломается', async () => {
  // Тест последний: он перезагружает приложение, а состояние общее.
  await loadApp({slots: []});
  click(document.querySelector('#nav [data-screen="athlete"]'));
  const picker = document.getElementById('picker');
  assert.ok(picker.innerHTML.length > 0, 'экран атлета пуст');
  assert.ok(!picker.innerHTML.includes('undefined'), 'экран содержит undefined');
  assert.doesNotMatch(picker.textContent, /Окна тренировок/);
});
