// N2b: collection of the service-time statistics of stand C.
//   stationStats(reset) - GET /stats of every Node.js station: event-loop busy time (ELU) and
//                         per-request service times (count, mean, cs2, sample) summed over workers;
//   pgStats(reset)      - pg_stat_statements of PostgreSQL: calls, mean and standard deviation
//                         of the execution time of the query of every service;
//   hostCpu()           - busy and total CPU time of the whole machine (/proc/stat), ms;
//   reset=true starts a new measurement window (sums and samples are cleared).
// Docker: psql runs in the db container (docker exec); PG_LOCAL=1: local psql (test without Docker).
'use strict';
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const CFG = JSON.parse(fs.readFileSync(path.join(__dirname, 'config.json'), 'utf8'));
const NODE_ROLES = ['edge', 'gateway', 'profile', 'schedule', 'grades', 'electives'];

function getJson(port, p) {
  return new Promise((resolve, reject) => {
    http.get({ host: '127.0.0.1', port, path: p }, res => {
      let b = ''; res.setEncoding('utf8'); res.on('data', c => b += c); res.on('end', () => {
        try { resolve(JSON.parse(b)); } catch (e) { reject(e); } });
    }).on('error', reject);
  });
}

function merge(workers, keepSample) {
  const types = {};
  let elu = 0, T = 0, cpu = 0, thr = 0;
  for (const w of workers) {
    elu += w.elu_active_ms; T = Math.max(T, w.T_ms); cpu += w.cpu_ms;
    thr = (thr === null || w.thread_cpu_ms === null || w.thread_cpu_ms === undefined) ? null : thr + w.thread_cpu_ms;
    for (const [k, t] of Object.entries(w.types)) {
      const m = (types[k] ||= { n: 0, sum: 0, sumsq: 0, sample: [] });
      m.n += t.n; m.sum += t.sum; m.sumsq += t.sumsq; m.sample.push(...t.sample);
    }
  }
  for (const m of Object.values(types)) {
    m.mean = m.n ? m.sum / m.n : null;
    m.cs2 = m.n > 1 ? Math.max(0, (m.sumsq / m.n - m.mean * m.mean) / (m.mean * m.mean)) : null;
    if (m.sample.length > keepSample) m.sample = m.sample.slice(0, keepSample);
    delete m.sum; delete m.sumsq;
  }
  return { workers: workers.length, window_ms: T, elu_busy_ms: elu, worker_cpu_ms: cpu, main_thread_cpu_ms: thr,
           elu_per_worker: workers.map(w => +w.elu.toFixed(4)), types };
}

async function stationStats(reset = false, keepSample = 1000) {
  const out = {};
  for (const r of NODE_ROLES) {
    try {
      const s = await getJson(CFG.stations[r].port, `/stats${reset ? '?reset=1' : ''}`);
      out[r] = merge(s.workers, keepSample);
    } catch (e) { out[r] = { error: String(e) }; }
  }
  return out;
}

// the query of every service is recognised by a fragment of its SQL text
const SQL_KEY = { profile: 'debts', schedule: 'teacher', grades: 'course_avg', electives: 'prereq_avg' };
function psql(sql) {
  if (process.env.PG_LOCAL === '1')
    return execFileSync('psql', ['-h', process.env.PGHOST || '127.0.0.1', '-p', process.env.PGPORT || '5432', '-U', 'dean', '-d', 'dean',
      '-At', '-F', '\t', '-c', sql], { encoding: 'utf8', env: { ...process.env, PGPASSWORD: 'dean' } });
  return execFileSync('docker', ['exec', 'qnmfe-db', 'psql', '-U', 'dean', '-d', 'dean', '-At', '-F', '\t', '-c', sql], { encoding: 'utf8' });
}
function pgStats(reset = false) {
  try {
    const rows = psql("SELECT calls, total_exec_time, stddev_exec_time, regexp_replace(query, '\\s+', ' ', 'g') FROM pg_stat_statements").trim().split('\n').filter(Boolean);
    const out = {};
    for (const line of rows) {
      const [calls, tot, sd, ...q] = line.split('\t'); const text = q.join(' ');
      for (const [svc, key] of Object.entries(SQL_KEY)) {
        if (text.includes(key) && !text.includes('pg_stat_statements')) {
          const n = Number(calls), mean = Number(tot) / n, s = Number(sd);
          out[svc] = { calls: n, mean_ms: mean, sd_ms: s, cs2: mean > 0 ? (s * s) / (mean * mean) : null };
        }
      }
    }
    if (reset) psql('SELECT pg_stat_statements_reset()');
    return out;
  } catch (e) { return { error: String(e).slice(0, 200) }; }
}

function hostCpu() {
  try {
    const f = fs.readFileSync('/proc/stat', 'utf8').split('\n')[0].trim().split(/\s+/).slice(1).map(Number);
    const idle = f[3] + (f[4] || 0), total = f.slice(0, 8).reduce((a, b) => a + b, 0);
    return { busy_ms: (total - idle) * 10, total_ms: total * 10 };       // USER_HZ = 100
  } catch (e) { return null; }
}

module.exports = { stationStats, pgStats, hostCpu, NODE_ROLES };
if (require.main === module) (async () => {
  const r = { st: await stationStats(process.argv[2] === 'reset', 5), pg: pgStats(), host: hostCpu() };
  console.log(JSON.stringify(r, null, 1));
  const bad = Object.entries(r.st).filter(([, s]) => s.error).map(([k]) => k).concat(r.pg.error ? ['db (pg_stat_statements)'] : []);
  if (bad.length) { console.error('NO STATISTICS FROM: ' + bad.join(', ')); process.exit(1); }
})();
