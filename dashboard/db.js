// Loads the F1 database (f1.db, SQLite) in the browser with sql.js and builds window.F1_READY:
// a promise of the data the dashboard works with. Starts downloading straight away, while the page loads.
//
// The site serves the database gzipped (f1.db.gz, about 3 MB instead of 9); f1.db is the fallback
// for the local server.
(() => {
  const SQLJS = 'https://cdn.jsdelivr.net/npm/sql.js@1.13.0/dist/';

  const loadScript = src => new Promise((resolve, reject) => {
    const s = document.createElement('script');
    s.src = src;
    s.onload = resolve;
    s.onerror = () => reject(new Error('Could not load ' + src));
    document.head.appendChild(s);
  });

  async function fetchDb() {
    let res = await fetch('f1.db.gz');
    let gz = res.ok;
    if (!gz) res = await fetch('f1.db');
    if (!res.ok) throw new Error('f1.db not found (HTTP ' + res.status + ')');
    let bytes = new Uint8Array(await res.arrayBuffer());
    // Only unzip when it's still gzip: a server may already have done it (Content-Encoding: gzip).
    if (gz && bytes[0] === 0x1f && bytes[1] === 0x8b) {
      const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
      bytes = new Uint8Array(await new Response(stream).arrayBuffer());
    }
    return bytes;
  }

  // Rows of a query as arrays. (Empty text is NULL in the database; queries turn it back into ''.)
  const rows = (db, sql) => {
    const r = db.exec(sql);
    return r.length ? r[0].values : [];
  };

  // '1:31.471' -> 91.471, '58.2' -> 58.2; null if it isn't a lap time
  const lapSeconds = s => {
    if (s == null || s === '') return null;
    let secs = 0;
    for (const p of String(s).trim().split(':')) {
      const v = Number(p);
      if (p.trim() === '' || !isFinite(v)) return null;
      secs = secs * 60 + v;
    }
    return secs > 20 && secs < 600 ? secs : null;
  };
  // fastest of a row's lap times in whole ms
  const bestMs = (...times) => {
    const secs = times.map(lapSeconds).filter(s => s);
    return secs.length ? Math.round(Math.min(...secs) * 1000) : null;
  };
  // a number, or null (positions such as 'NC' or 'DQ' aren't numbers)
  const num = v => {
    if (v == null || v === '') return null;
    const n = Number(v);
    return isFinite(n) ? n : null;
  };

  function build(db) {
    const RACE = 'JOIN race r ON r.id = t.race_id JOIN grand_prix g ON g.id = r.grand_prix_id';
    const name = (table, col) => `COALESCE((SELECT name FROM ${table} WHERE id = t.${col}), '')`;

    const races = rows(db, `SELECT r.year, g.name, r.date, ${name('driver', 'driver_id')}, IFNULL(t.driver_code, ''),
        ${name('car', 'car_id')}, t.laps, IFNULL(t.time, '') FROM race_winner t ${RACE} ORDER BY r.year, t.id`);
    const dstand = rows(db, `SELECT t.year, IFNULL(t.position, ''), ${name('driver', 'driver_id')}, IFNULL(t.nationality, ''),
        ${name('car', 'car_id')}, t.points, IFNULL(t.driver_code, '') FROM driver_standing t ORDER BY t.year, t.id`);
    const cstand = rows(db, `SELECT t.year, IFNULL(t.position, ''), ${name('car', 'team_id')}, t.points
        FROM constructor_standing t ORDER BY t.year, t.id`);
    const results = rows(db, `SELECT r.year, g.name, r.date, ${name('driver', 'driver_id')}, ${name('car', 'car_id')},
        t.points, IFNULL(t.position, '') FROM driver_result t ${RACE} ORDER BY r.year, t.id`);

    // One row per stop: [year, grand prix, driver, car, seconds in the pit lane]. Plausible times only:
    // drops penalties, red-flag stops and junk.
    const pit = [];
    for (const [y, gp, d, c, t] of rows(db, `SELECT r.year, g.name, ${name('driver', 'driver_id')},
        ${name('car', 'car_id')}, t.duration FROM pit_stop t ${RACE} ORDER BY r.year, t.id`)) {
      const s = num(t);
      if (s !== null && s > 10 && s < 60) pit.push([y, gp, d, c, Math.round(s * 1000) / 1000]);
    }

    const status = rows(db, 'SELECT year, rounds, completed FROM season_status ORDER BY year');

    // Qualifying and practice are big, so their rows hold ids and the names come once in F1.names
    // (index = id in the database; 0 = no name).
    const names = { d: [''], c: [''], g: [''] };
    for (const [k, table] of [['d', 'driver'], ['c', 'car'], ['g', 'grand_prix']])
      for (const [id, n] of rows(db, `SELECT id, name FROM ${table}`)) names[k][id] = n;

    // [year, gp, driver, car, position (null if not classified), best lap ms]; first row per driver only
    // (some seasons list a session twice)
    const quali = [], seen = new Set();
    for (const [y, g, d, c, pos, t, q1, q2, q3] of rows(db, `SELECT r.year, r.grand_prix_id, COALESCE(t.driver_id, 0),
        COALESCE(t.car_id, 0), t.position, t.time, t.q1, t.q2, t.q3 FROM qualifying t JOIN race r ON r.id = t.race_id
        ORDER BY r.year, t.id`)) {
      const key = y + '|' + g + '|' + d;
      if (seen.has(key)) continue;
      seen.add(key);
      quali.push([y, g, d, c, num(pos), bestMs(t, q1, q2, q3)]);
    }

    // [year, gp, session number, driver, car, position, best lap ms]
    const practice = [];
    seen.clear();
    for (const [y, g, s, d, c, pos, t] of rows(db, `SELECT r.year, r.grand_prix_id, t.session, COALESCE(t.driver_id, 0),
        COALESCE(t.car_id, 0), t.position, t.time FROM practice t JOIN race r ON r.id = t.race_id
        ORDER BY r.year, t.id`)) {
      const key = y + '|' + g + '|' + s + '|' + d;
      if (seen.has(key)) continue;
      seen.add(key);
      practice.push([y, g, s, d, c, num(pos), bestMs(t)]);
    }

    return { races, dstand, cstand, results, pit, status, names, quali, practice };
  }

  window.F1_READY = (async () => {
    const [bytes] = await Promise.all([fetchDb(), loadScript(SQLJS + 'sql-wasm.js')]);
    const SQL = await initSqlJs({ locateFile: f => SQLJS + f });
    const db = new SQL.Database(bytes);
    try { return build(db); } finally { db.close(); }
  })();
})();
