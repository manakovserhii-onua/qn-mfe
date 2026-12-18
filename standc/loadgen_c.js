// Closed-workload load generator for stand C (same page structure as the emulated
// testbed): N users, exponential think time Z, sequential part, then K parallel
// branches and a join; each HTTP request adds the client network delay RTT.
// CPU time of every station is read at the start and end of the measurement
// window, which gives utilisation and service demand per page (utilisation law).
//
// Usage: node loadgen_c.js <arch mfe|mono> <N> <warmup s> <measure s> <out.json> [config tag]
'use strict';
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const os = require('node:os');
const { snapshot, ROLES, source } = require('./cpu');

const CFG = JSON.parse(fs.readFileSync(path.join(__dirname, 'config.json'), 'utf8'));
const [arch, Nstr, warmS, measS, out, tag = ''] = process.argv.slice(2);
const A = CFG.architectures[arch];
const N = Number(Nstr), WARM = Number(warmS) * 1000, MEAS = Number(measS) * 1000;
const Z = CFG.think_time_ms, RTT = CFG.client_rtt_ms;
const agent = new http.Agent({ keepAlive: true, maxSockets: Infinity });
const now = () => Number(process.hrtime.bigint()) / 1e6;
const sleep = ms => new Promise(r => setTimeout(r, ms));
const expo = m => -m * Math.log(1 - Math.random());
const tokens = new Map();
const token = s => { if (!tokens.has(s)) tokens.set(s, `${s}.${crypto.createHmac('sha256', 'qn-mfe-stand-c').update(String(s)).digest('hex')}`); return tokens.get(s); };

let errors = 0;
function get(name, student) {
  const r = CFG.requests[name];
  return new Promise(resolve => {
    const req = http.get({ host: '127.0.0.1', port: CFG.stations[r.station].port, agent,
      path: `${r.path}?student=${student}`, headers: { authorization: `Bearer ${token(student)}`, 'accept-encoding': 'gzip' } }, res => {
      if (res.statusCode !== 200) errors++;
      res.on('data', () => {}); res.on('end', resolve);
    });
    req.on('error', () => { errors++; resolve(); });
  });
}
async function request(name, student) { await sleep(RTT / 2); await get(name, student); await sleep(RTT / 2); }
async function branch(list, student) { const t = now(); for (const r of list) await request(r, student); return now() - t; }
async function page() {
  const student = 1 + Math.floor(Math.random() * CFG.students);
  const t0 = now();
  for (const r of A.sequential) await request(r, student);
  const tf = now();
  const bt = await Promise.all(A.parallel.map(b => branch(b, student)));
  const t1 = now();
  return { t1, R: t1 - t0, seq: tf - t0, fork: t1 - tf, branches: bt };
}

let measuring = false, stopAll = false, tMeasStart = 0;
const recs = [];
async function user() {
  await sleep(Math.random() * Z);
  while (!stopAll) {
    await sleep(expo(Z));
    if (stopAll) break;
    const p = await page();
    if (measuring && p.t1 >= tMeasStart) recs.push(p);
  }
}
const mean = a => a.reduce((x, y) => x + y, 0) / (a.length || 1);
const pct = (a, q) => { const s = [...a].sort((x, y) => x - y); return s[Math.min(s.length - 1, Math.floor(q * s.length))]; };

(async () => {
  const users = Array.from({ length: N }, user);
  await sleep(WARM);
  const c0 = snapshot();
  tMeasStart = now(); measuring = true; errors = 0;
  await sleep(MEAS);
  measuring = false;
  const c1 = snapshot();
  const load1 = os.loadavg()[0];
  const T = (now() - tMeasStart) / 1000;
  stopAll = true;
  await Promise.race([Promise.all(users), sleep(8000)]);
  const pages = recs.length, X = pages / T, R = recs.map(r => r.R);
  const stations = {};
  for (const r of ROLES) {
    const cpu = c1[r] - c0[r], cpus = (CFG.configs[tag]?.[r]?.cpus) ?? CFG.stations[r].cpus;
    const Tc = (c1.t_ms - c0.t_ms) / 1000;                       // window of the CPU readings
    stations[r] = { cpu_ms: cpu, cpus, U: cpu / (cpus * Tc * 1000), D_ms: pages ? cpu * (T / Tc) / pages : null };
  }
  const result = { stand: 'C', config: tag, arch, N, Z_ms: Z, rtt_ms: RTT, T_s: T, pages, X, errors, host_load1: load1, host_cpus: os.cpus().length, cpu_source: source(),
    R_mean: mean(R), R_p50: pct(R, 0.5), R_p95: pct(R, 0.95), seq_mean: mean(recs.map(r => r.seq)),
    fork_mean: mean(recs.map(r => r.fork)), branch_means: A.parallel.map((_, i) => mean(recs.map(r => r.branches[i]))),
    stations };
  fs.writeFileSync(out, JSON.stringify(result, null, 1));
  console.log(`C${tag} ${arch} N=${N} X=${X.toFixed(2)}/s R=${result.R_mean.toFixed(1)}ms p95=${result.R_p95.toFixed(0)} err=${errors} ` +
    ROLES.map(r => `${r}:U=${stations[r].U.toFixed(2)}`).join(' '));
  process.exit(0);
})();
