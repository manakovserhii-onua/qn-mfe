// Stand C station with real processing. One file for every role (ROLE env).
//   edge      - static assets: reads a file and gzips it on every request (no cache)
//   gateway   - checks the HMAC token, calls the service, wraps the response
//   profile, schedule, grades, electives - query PostgreSQL and process the rows
// A station runs SERVERS worker processes (node:cluster), i.e. SERVERS channels.
// The amount of processing (file sizes, number of processed records) is auto-tuned
// once at start-up so that the CPU time of one request is close to target_ms.
// Service demands used by the model are NOT these targets: they are measured later
// by profiling (CPU time of each container per request).
// N2b instrumentation: every worker measures the busy time of its event loop
// (performance.eventLoopUtilization) and the service time of every request (the
// synchronous segments of its handler on the event loop: request parsing up to the
// downstream call ('pre:'), and processing of the result up to res.end ('post:'); the
// second segment waits in the event-loop queue again), per request type:
// count, sum, sum of squares and a reservoir sample. GET /stats (any worker) returns
// the totals of all workers of the station, collected by the master over IPC;
// GET /stats?reset=1 also starts a new window (resets sums and samples).
// Per worker and window: ELU busy time (wall time of the active event loop, includes
// preemption by other processes), CPU time of the main thread only (threadCpuUsage,
// without GC/libuv helper threads) and CPU time of the whole process.
'use strict';
const cluster = require('node:cluster');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');
const crypto = require('node:crypto');
const { performance } = require('node:perf_hooks');

const CFG = JSON.parse(fs.readFileSync(process.env.CONFIG || path.join(__dirname, '..', 'config.json'), 'utf8'));
const ROLE = process.env.ROLE;
const ST = CFG.stations[ROLE];
if (!ST) { console.error('unknown ROLE', ROLE); process.exit(1); }
const SERVERS = Number(process.env.SERVERS || ST.servers);
const PORT = Number(process.env.PORT || ST.port);
const LOCAL = process.env.LOCAL === '1';                 // all stations on 127.0.0.1 (test without Docker)
const SECRET = 'qn-mfe-stand-c';
const STATIC_DIR = process.env.STATIC_DIR || '/tmp/qnmfe-static';
const SERVICES = ['profile', 'schedule', 'grades', 'electives'];
const cpuMs = () => { const u = process.cpuUsage(); return (u.user + u.system) / 1000; };
const hostOf = r => (LOCAL ? '127.0.0.1' : r);

// ---------------------------------------------------------------- processing
// Real record processing: formatting, hashing of keys, sorting, grouping and
// serialisation of `units` records derived from the rows (like a BFF/service
// that builds a view model). `units` is the only tuning knob.
function processRows(rows, units) {
  const n = Math.max(rows.length, 1), out = [];
  for (let i = 0; i < units; i++) {
    const r = rows[i % n] || {};
    const keys = Object.keys(r);
    const label = keys.map(k => `${k}=${r[k]}`).join(';');
    const h = crypto.createHash('sha1').update(label + i).digest('hex');
    out.push({ key: h.slice(0, 12), label, score: (parseInt(h.slice(0, 6), 16) % 1000) / 10,
               group: h.charCodeAt(0) % 7, text: label.toUpperCase().slice(0, 64) });
  }
  out.sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
  const groups = {};
  for (const o of out) { const g = (groups[o.group] ||= { n: 0, sum: 0 }); g.n++; g.sum += o.score; }
  const body = JSON.stringify({ items: out.slice(0, 40), groups, total: out.length });
  return body;
}

function tune(fn, target, u0 = 50) {           // proportional search on CPU time per call
  let u = u0;
  for (let it = 0; it < 6; it++) {
    for (let w = 0; w < 5; w++) fn(u);          // warm up JIT
    const reps = 30, t = cpuMs();
    for (let k = 0; k < reps; k++) fn(u);
    const ms = (cpuMs() - t) / reps;
    const next = Math.max(1, Math.round(u * target / Math.max(ms, 1e-3)));
    if (Math.abs(ms - target) / target < 0.05) break;
    u = next;
  }
  return u;
}

// ---------------------------------------------------------------- SQL
const SQL = {
  profile: `SELECT s.id, s.full_name, s.email, s.year, g.name AS grp, g.course,
              (SELECT count(*) FROM grades x WHERE x.student_id = s.id AND x.score < 60) AS debts
            FROM students s JOIN groups g ON g.id = s.group_id WHERE s.id = $1`,
  schedule: `SELECT l.day, l.slot, l.parity, l.kind, c.title, t.full_name AS teacher, r.name AS room
             FROM lessons l JOIN courses c ON c.id = l.course_id JOIN teachers t ON t.id = l.teacher_id
             JOIN rooms r ON r.id = l.room_id
             WHERE l.group_id = (SELECT group_id FROM students WHERE id = $1)
             ORDER BY l.parity, l.day, l.slot`,
  grades: `SELECT c.title, g.semester, g.score, c.credits,
             rank() OVER (PARTITION BY g.course_id ORDER BY g.score DESC) AS rnk,
             round(avg(g.score) OVER (PARTITION BY g.course_id), 1) AS course_avg
           FROM grades g JOIN courses c ON c.id = g.course_id
           JOIN students s ON s.id = g.student_id
           WHERE s.group_id = (SELECT group_id FROM students WHERE id = $1)`,
  electives: `WITH mine AS (SELECT course_id, score FROM grades WHERE student_id = $1),
                   cnt AS (SELECT elective_id, count(*) AS enrolled FROM enrollments GROUP BY elective_id)
              SELECT e.id, e.title, e.capacity, e.min_avg, coalesce(cnt.enrolled, 0) AS enrolled,
                     round(avg(m.score), 1) AS prereq_avg, count(m.score) AS prereq_done
              FROM electives e LEFT JOIN cnt ON cnt.elective_id = e.id
              LEFT JOIN prerequisites p ON p.elective_id = e.id
              LEFT JOIN mine m ON m.course_id = p.course_id
              GROUP BY e.id, e.title, e.capacity, e.min_avg, cnt.enrolled
              ORDER BY e.id`
};

function makePool() {
  const { Pool } = require('pg');
  return new Pool({ host: process.env.PGHOST || 'db', port: Number(process.env.PGPORT || 5432),
    user: process.env.PGUSER || 'dean', password: process.env.PGPASSWORD || 'dean',
    database: process.env.PGDATABASE || 'dean', max: 4 });
}
async function waitDb(pool) {
  for (let i = 0; i < 120; i++) {
    try { await pool.query('SELECT 1 FROM electives LIMIT 1'); return; } catch (e) { await new Promise(r => setTimeout(r, 1000)); }
  }
  throw new Error('database not ready');
}

// ---------------------------------------------------------------- edge files
function jsText(bytes, seed) {             // pseudo-JS source, compressible like real bundles
  const words = ['const', 'function', 'return', 'import', 'export', 'React', 'useState', 'props',
    'module', 'default', 'schedule', 'grades', 'electives', 'student', 'render', 'await', 'fetch'];
  let s = '', x = seed;
  while (s.length < bytes) {
    x = (x * 1103515245 + 12345) & 0x7fffffff;
    s += `${words[x % words.length]} v${x % 9973}=${words[(x >> 5) % words.length]}(${x % 97},"${(x >> 3).toString(36)}");\n`;
  }
  return s.slice(0, bytes);
}
function tuneEdge() {
  const T = CFG.target_ms.edge;
  const sample = jsText(400000, 7);
  const rate = (() => {                    // ms per byte of gzip level 6
    for (let w = 0; w < 5; w++) zlib.gzipSync(sample, { level: 6 });
    const t = cpuMs(); for (let k = 0; k < 20; k++) zlib.gzipSync(sample, { level: 6 });
    return (cpuMs() - t) / 20 / sample.length;
  })();
  const files = { 'shell.js': T.shell, 'bundle.js': T.bundle };
  for (const m of SERVICES.slice(1)) {
    files[`${m}/remoteEntry.js`] = T.remoteEntry; files[`${m}/chunk.js`] = T.chunk;
  }
  const sizes = {};
  for (const [f, ms] of Object.entries(files)) sizes[f] = Math.round(ms / rate);
  writeEdgeFiles(sizes);
  return { rate_ms_per_kb: rate * 1024, sizes };
}

// ---------------------------------------------------------------- master
function writeEdgeFiles(sizes) {
  let seed = 1;
  for (const [f, n] of Object.entries(sizes)) {
    const p = path.join(STATIC_DIR, f);
    fs.mkdirSync(path.dirname(p), { recursive: true });
    fs.writeFileSync(p, jsText(n, seed++));
  }
}

async function master() {
  let info = {};
  const tuneFile = path.join(process.env.TUNE_DIR || '/tmp', `tune_${ROLE}.json`);
  if (process.env.REUSE_TUNE === '1' && fs.existsSync(tuneFile)) {
    info = JSON.parse(fs.readFileSync(tuneFile, 'utf8'));          // same work as in config A
    if (ROLE === 'edge') writeEdgeFiles(info.sizes);
    info.reused = true;
  } else if (ROLE === 'edge') info = tuneEdge();
  else if (ROLE === 'gateway') {
    const sample = JSON.stringify(JSON.parse(processRows(Array.from({ length: 30 }, (_, i) =>
      ({ id: i, title: 'Дисципліна ' + i, score: 60 + i })), 300)));
    const tok = token(1);
    const fn = u => gatewayWork(tok, '1', sample, u);
    info.units = tune(fn, CFG.target_ms.gateway);
  } else if (ROLE !== 'db') {
    const pool = makePool(); await waitDb(pool);
    const rows = (await pool.query(SQL[ROLE], [1])).rows;
    await pool.end();
    info.rows = rows.length;
    info.units = tune(u => processRows(rows, u), CFG.target_ms[ROLE]);
  }
  info.role = ROLE; info.servers = SERVERS;
  console.log('TUNED ' + JSON.stringify(info));
  if (!info.reused) fs.writeFileSync(tuneFile, JSON.stringify(info));
  for (let i = 0; i < SERVERS; i++) cluster.fork({ UNITS: String(info.units || 0) });
  // /stats: the worker that got the request asks the master, the master asks every worker
  const pending = new Map();
  cluster.on('message', (w, m) => {
    if (m?.type === 'collect') {
      const ws = Object.values(cluster.workers);
      pending.set(m.id, { from: w, left: ws.length, data: [] });
      for (const x of ws) x.send({ type: 'report', id: m.id, reset: m.reset });
    } else if (m?.type === 'stats' && pending.has(m.id)) {
      const p = pending.get(m.id); p.data.push(m.data);
      if (--p.left === 0) { pending.delete(m.id); p.from.send({ type: 'collected', id: m.id, data: p.data, info }); }
    }
  });
  cluster.on('exit', (w, code) => { console.error('worker exited', code); cluster.fork({ UNITS: String(info.units || 0) }); });
}

// ---------------------------------------------------------------- statistics (N2b)
const NOW = () => Number(process.hrtime.bigint()) / 1e6;
const RES_MAX = 4000;                       // reservoir sample size per request type
const thrCpu = () => { const u = typeof process.threadCpuUsage === 'function' ? process.threadCpuUsage() : null; return u ? (u.user + u.system) / 1000 : null; };
const procCpu = () => { const u = process.cpuUsage(); return (u.user + u.system) / 1000; };
function newStats() { return { t0: NOW(), elu0: performance.eventLoopUtilization(), thr0: thrCpu(), cpu0: procCpu(), types: {} }; }
let STATS = newStats();
function record(type, ms) {
  const t = (STATS.types[type] ||= { n: 0, sum: 0, sumsq: 0, sample: [] });
  t.n++; t.sum += ms; t.sumsq += ms * ms;
  if (t.sample.length < RES_MAX) t.sample.push(+ms.toFixed(4));
  else { const j = Math.floor(Math.random() * t.n); if (j < RES_MAX) t.sample[j] = +ms.toFixed(4); }
}
function report() {
  const e = performance.eventLoopUtilization(STATS.elu0);
  return { pid: process.pid, T_ms: NOW() - STATS.t0, elu_active_ms: e.active, elu_idle_ms: e.idle, elu: e.utilization,
           cpu_ms: procCpu() - STATS.cpu0, thread_cpu_ms: STATS.thr0 === null ? null : thrCpu() - STATS.thr0, types: STATS.types };
}
// a request's own service time = sum of its synchronous segments on the event loop
function timer() { let acc = 0, t = NOW(); return { pause() { acc += NOW() - t; return acc; }, resume() { t = NOW(); }, stop() { return acc + NOW() - t; } }; }

// ---------------------------------------------------------------- workers
function token(student) {
  return `${student}.${crypto.createHmac('sha256', SECRET).update(String(student)).digest('hex')}`;
}
function gatewayWork(tok, student, body, units) {
  const [sid, sig] = String(tok).split('.');
  const exp = crypto.createHmac('sha256', SECRET).update(sid).digest('hex');
  if (sid !== student || !sig || sig.length !== exp.length ||
      !crypto.timingSafeEqual(Buffer.from(sig), Buffer.from(exp))) return null;
  const data = JSON.parse(body);
  const rows = (data.items || []).map(x => ({ key: x.key, label: x.label, score: x.score }));
  return processRows(rows, units);
}

function worker() {
  const UNITS = Number(process.env.UNITS || 0);
  const waiting = new Map(); let seq = 0;
  process.on('message', m => {
    if (m?.type === 'report') { const d = report(); if (m.reset) STATS = newStats(); process.send({ type: 'stats', id: m.id, data: d }); }
    else if (m?.type === 'collected' && waiting.has(m.id)) { waiting.get(m.id)(m); waiting.delete(m.id); }
  });
  const collect = reset => new Promise(resolve => { const id = `${process.pid}-${++seq}`; waiting.set(id, resolve); process.send({ type: 'collect', id, reset }); });
  const agent = new http.Agent({ keepAlive: true, maxSockets: 64 });
  const pool = (SERVICES.includes(ROLE)) ? makePool() : null;
  const send = (res, code, body, extra = {}) => { res.writeHead(code, { 'content-type': 'application/json', ...extra }); res.end(body); };

  const server = http.createServer(async (req, res) => {
    try {
      const u = new URL(req.url, 'http://x');
      if (u.pathname === '/health') return send(res, 200, '{"ok":true}');
      if (u.pathname === '/stats') {
        const m = await collect(u.searchParams.get('reset') === '1');
        return send(res, 200, JSON.stringify({ role: ROLE, servers: SERVERS, workers: m.data, tune: m.info }));
      }
      const tm = timer();
      if (ROLE === 'edge') {
        const f = path.normalize(u.pathname.replace(/^\/static\//, '')).replace(/^(\.\.[/\\])+/, '');
        const buf = fs.readFileSync(path.join(STATIC_DIR, f));
        send(res, 200, zlib.gzipSync(buf, { level: 6 }), { 'content-type': 'application/javascript', 'content-encoding': 'gzip' });
        return record(f, tm.stop());
      }
      const student = u.searchParams.get('student') || '1';
      if (ROLE === 'gateway') {
        const svc = u.pathname.replace(/^\/api\//, '');
        if (!SERVICES.includes(svc)) return send(res, 404, '{}');
        let td, pre;
        const body = await new Promise((resolve, reject) => {
          http.get({ host: hostOf(svc), port: CFG.stations[svc].port, agent, path: `/${svc}?student=${student}` }, r => {
            let b = ''; r.setEncoding('utf8'); r.on('data', c => b += c); r.on('end', () => resolve(b));
          }).on('error', reject);
          pre = tm.pause(); td = NOW();
        });
        tm.resume(); const down = NOW() - td;
        const out = gatewayWork(req.headers.authorization?.replace(/^Bearer /, ''), student, body, UNITS);
        out === null ? send(res, 401, '{}') : send(res, 200, out);
        const tot = tm.stop(); record(svc, tot); record('pre:' + svc, pre); record('post:' + svc, tot - pre);
        return record('down:' + svc, down);
      }
      if (pool && u.pathname === `/${ROLE}`) {
        const q = pool.query(SQL[ROLE], [Number(student)]);
        const pre = tm.pause(); const td = NOW();
        const rows = (await q).rows;
        tm.resume(); const down = NOW() - td;
        send(res, 200, processRows(rows, UNITS));
        const tot = tm.stop(); record(ROLE, tot); record('pre:' + ROLE, pre); record('post:' + ROLE, tot - pre);
        return record('down:db', down);
      }
      send(res, 404, '{}');
    } catch (e) { send(res, 500, JSON.stringify({ error: String(e) })); }
  });
  server.keepAliveTimeout = 65000;
  server.listen(PORT, '0.0.0.0');
}

if (cluster.isPrimary) master().catch(e => { console.error(e); process.exit(1); });
else worker();
