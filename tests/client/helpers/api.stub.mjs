/* Заглушка API для UI-тестов.
 *
 * Подменяет настоящий `client/api.js`: в тестах нет сети, а нужен
 * предсказуемый ответ. Данные берутся из `globalThis.__fixture` —
 * тест задаёт их перед загрузкой приложения.
 */

const fixture = () => globalThis.__fixture || {};

export function getSnapshot() {
  const f = fixture();
  f.snapshotCalls = (f.snapshotCalls || 0) + 1;
  const delay = f.delayMs || 0;
  // Профиль — из фикстуры: тест может задать свой (например, с FTP).
  const snapshot = f.snapshot
    ? {...f.snapshot, athlete: f.athlete || f.snapshot.athlete}
    : {season: {horizon: {start: '2026-10-11', end: '2027-09-18',
                          season_week_count: 49}},
       athlete: f.athlete || {vdot: 48, hr_max: 182, lth: 164,
                              hr_zones: {}}};
  if (!delay) {
    return Promise.resolve({version: f.version ?? 42, data: snapshot});
  }
  // Ответ с задержкой — как будто сервер думает.
  return new Promise((resolve) => setTimeout(
    () => resolve({version: f.version ?? 42, data: snapshot}), delay,
  ));
}

export function getWeeks() {
  const f = fixture();
  return Promise.resolve({version: f.version ?? 42, data: {weeks: f.weeks || []}});
}

export function getCurrentWeek() {
  const f = fixture();
  return Promise.resolve({
    version: f.version ?? 42,
    // Неделя сезона по календарю. Ручной выбор недели хранится отдельно
    // (localStorage) и может указывать на другую неделю.
    //
    // `today` — сегодняшняя дата: клиент по ней помечает тренировки
    // текущего дня и прокручивает список к ним. Может не прийти (старая
    // версия сервера, кэш) — тогда «сегодня» просто не помечается.
    data: {
      season_week: f.currentWeek ?? f.seasonWeek ?? 3,
      ...(f.today ? {today: f.today} : {}),
    },
  });
}

export function getWeek(seasonWeek) {
  const f = fixture();
  // Недели по номерам — когда в фикстуре их несколько. Иначе одна
  // фикстурная неделя на все запросы.
  const byNumber = f.weeksByNumber || {};
  const week = Object.prototype.hasOwnProperty.call(byNumber, seasonWeek)
    ? byNumber[seasonWeek]
    : f.week;
  if (week === null) {
    const error = new Error('неделя не найдена');
    error.code = 'not_found';
    return Promise.reject(error);
  }
  return Promise.resolve({version: f.version ?? 42, data: week});
}

export function getActual() {
  const f = fixture();
  return Promise.resolve({
    version: f.version ?? 42,
    data: {sessions: f.actual || []},
  });
}

/* Отчёт по неделе — Markdown. */
export function getReport(seasonWeek) {
  const f = fixture();
  const handler = f.onReport;
  if (handler) return handler(seasonWeek);
  return Promise.resolve({
    version: f.version ?? 42,
    data: f.report || {
      season_week: seasonWeek,
      markdown: `# Отчёт за неделю: Неделя ${seasonWeek}\n\n## Тренировки недели\n`,
    },
  });
}

export function getDetail(actualId) {
  const f = fixture();
  const detail = (f.details || {})[actualId] || null;
  if (!detail) {
    const error = new Error('разбор не загружен');
    error.code = 'not_found';
    return Promise.reject(error);
  }
  return Promise.resolve({version: f.version ?? 42, data: detail});
}

/* Метрики формы тренировки — из разбора FIT. */
export function getMetrics(actualId) {
  const f = fixture();
  const metrics = (f.metrics || {})[actualId];
  if (!metrics) {
    const error = new Error('метрики не посчитаны');
    error.code = 'not_found';
    return Promise.reject(error);
  }
  return Promise.resolve({version: f.version ?? 42, data: metrics});
}

/* Оценка FTP по тренировкам — 95-й перцентиль мощности. */
export function getFtpEstimate() {
  const f = fixture();
  return Promise.resolve({
    version: f.version ?? 42,
    data: f.ftpEstimate || {estimated_ftp_w: null, current_ftp_w: null,
                           workouts_used: 0},
  });
}

export function getSeason() {
  const f = fixture();
  return Promise.resolve({version: f.version ?? 42, data: f.seasonPlan || {}});
}

export function getSlots() {
  const f = fixture();
  return Promise.resolve({
    version: f.version ?? 42,
    data: {slots: f.slots || []},
  });
}

/* Разбор текста пожеланий в структуру тренировки. */
export function composeWorkout(text, seasonWeek) {
  const f = fixture();
  const handler = f.onCompose;
  if (handler) return handler(text, seasonWeek);
  const data = f.composeResult || {
    name: 'Фартлек',
    sport: 'run',
    duration_min: 54.3,
    distance_m: 12000,
    assumptions: ['объём фартлека — 8 км: в тексте не указан'],
    source_text: text,
    steps: [
      {assumption: '', step: {
        id: 's1', role: 'warmup', sport: 'run',
        target_type: 'distance', target_value: 3000,
        focus: 'hr', focus_value: {zone: 'Z2', pace_min_per_km: '5:13',
                                  intent: 'easy'},
        duration_min: 15.7, label: 'Разминка', group: 'Разминка',
        round: null, notes: '',
      }},
      {assumption: '', step: {
        id: 's2', role: 'work', sport: 'run',
        target_type: 'distance', target_value: 8000,
        focus: 'hr', focus_value: {zone: 'Z5', pace_min_per_km: '4:11',
                                  intent: 'threshold'},
        duration_min: 33.5, label: 'Фартлек', group: 'Фартлек',
        round: null, notes: '',
      }},
      {assumption: '', step: {
        id: 's3', role: 'cooldown', sport: 'run',
        target_type: 'distance', target_value: 1000,
        focus: 'hr', focus_value: {zone: 'Z2', pace_min_per_km: '5:13',
                                  intent: 'easy'},
        duration_min: 5.2, label: 'Заминка', group: 'Заминка',
        round: null, notes: '',
      }},
    ],
  };
  return Promise.resolve({version: f.version ?? 42, data});
}

/* Разбор JSON с тренировками.
 *
 * Ошибка — как на настоящем API: бросается `Error` с текстом из
 * `error.message`. Иначе клиентский код, ловящий ошибку, не отработал
 * бы так, как отработает в бою.
 */
export function importPreview(text, seasonWeek) {
  const f = fixture();
  const handler = f.onImport;
  if (handler) return handler(text, seasonWeek);
  const data = f.importResult || {workouts: []};
  return Promise.resolve({version: f.version ?? 42, data});
}

export function sendCommand(command) {
  const f = fixture();
  const handler = f.onCommand;
  if (handler) return handler(command);
  return Promise.resolve({version: f.version ?? 42, data: {status: 'applied'}});
}

export function narrate() {
  return Promise.resolve({version: 42, data: {text: ''}});
}

export function subscribe(callback) {
  const list = globalThis.__subscribers || (globalThis.__subscribers = []);
  list.push(callback);
  return () => {
    const index = list.indexOf(callback);
    if (index >= 0) list.splice(index, 1);
  };
}
