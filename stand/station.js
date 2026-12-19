// Generic service station of the testbed.
// A station has `servers` service slots (a FIFO semaphore). Each visit samples a
// service time from the configured distribution, holds one slot for that time,
// releases it and then forwards the rest of the call chain to the next station
// asynchronously (non-blocking I/O, as in Node.js services): the slot is NOT held
// while downstream stations work. This maps each hop to a separate queueing visit.
//
// Request:  GET /work?chain=gateway:5,profile:6,db:4   (head must be this station)
// Stats:    GET /stats      Reset: GET /reset
// N2b: config field "service_cs2" (a number for all stations or {station: cs2}) sets the squared
// coefficient of variation of the service time; the distribution is the two-moment fit of
// model/qnmodel.py (ph_fit): constant / shifted Erlang-20 / mixed Erlang / exponential / H2.
// Without the field the service is exponential, as in N2. /stats also reports the sum of
// squares of the realised holding times (busy_sq_ms2), so the realised cs2 can be checked
// (timer granularity adds about 1 ms of jitter to short constant holds).
'use strict';
const http = require('http');
const { URL } = require('url');

const name = process.argv[2];
const cfg = require(require('path').resolve(process.argv[3]));
const st = cfg.stations[name];
if (!st) { console.error('unknown station', name); process.exit(1); }
const SERVERS = st.servers;
const DIST = cfg.service_distribution || 'exp';
const CS2 = cfg.service_cs2 === undefined ? null
  : (typeof cfg.service_cs2 === 'number' ? cfg.service_cs2 : (cfg.service_cs2[name] ?? 1));
const PAYLOAD = JSON.stringify({ station: name, data: 'x'.repeat(512) });

const agent = new http.Agent({ keepAlive: true, maxSockets: Infinity });
const now = () => Number(process.hrtime.bigint()) / 1e6; // ms

// ---- FIFO semaphore -------------------------------------------------------
let free = SERVERS;
const waitQ = [];
function acquire() {
  if (free > 0) { free--; return Promise.resolve(); }
  return new Promise(res => waitQ.push(res));
}
function release() {
  const next = waitQ.shift();
  if (next) next(); else free++;
}

// ---- statistics -----------------------------------------------------------
let S;
function reset() {
  S = { t0: now(), busy_ms: 0, busy_sq_ms2: 0, completions: 0, resid_ms: 0, wait_ms: 0,
        n: 0, n_area: 0, n_t: now() };
}
reset();
function nChange(d) { const t = now(); S.n_area += S.n * (t - S.n_t); S.n_t = t; S.n += d; }

const expo = m => -m * Math.log(1 - Math.random());
const erlang = (k, mu) => { let s = 0; for (let i = 0; i < k; i++) s -= Math.log(1 - Math.random()); return s / mu; };
function sampleCs2(m, c2) {                 // two-moment fit, the same as qnmodel.ph_fit
  if (c2 <= 1e-12) return m;
  if (Math.abs(c2 - 1) < 1e-12) return expo(m);
  if (c2 > 1) { const p1 = 0.5 * (1 + Math.sqrt((c2 - 1) / (c2 + 1)));
    return Math.random() < p1 ? expo(m / (2 * p1)) : expo(m / (2 * (1 - p1))); }
  if (c2 < 1 / 20) { const dl = m * (1 - Math.sqrt(20 * c2)); return dl + erlang(20, 20 / (m - dl)); }
  const k = Math.ceil(1 / c2 - 1e-12), p = (k * c2 - Math.sqrt(k * (1 + c2) - k * k * c2)) / (1 + c2);
  return erlang(Math.random() < p ? k - 1 : k, (k - p) / m);
}
function sample(mean) {
  if (CS2 !== null) return sampleCs2(mean, CS2);
  if (DIST === 'det') return mean;
  return expo(mean); // exponential
}
const sleep = ms => new Promise(r => setTimeout(r, ms));

function callNext(chain) {
  const [head] = chain[0].split(':');
  const port = cfg.stations[head].port;
  return new Promise((resolve, reject) => {
    const req = http.get({ host: '127.0.0.1', port, agent,
      path: '/work?chain=' + encodeURIComponent(chain.join(',')) }, res => {
      let body = '';
      res.on('data', c => body += c);
      res.on('end', () => resolve(body));
    });
    req.on('error', reject);
  });
}

async function handleWork(chain, res) {
  const [head, meanStr] = chain[0].split(':');
  if (head !== name) { res.writeHead(400); return res.end('wrong station'); }
  const tArr = now();
  nChange(+1);
  await acquire();
  const tStart = now();
  await sleep(sample(Number(meanStr)));
  const tEnd = now();
  release();
  nChange(-1);
  S.busy_ms += tEnd - tStart; S.busy_sq_ms2 += (tEnd - tStart) ** 2; S.wait_ms += tStart - tArr; S.resid_ms += tEnd - tArr; S.completions++;
  let body = PAYLOAD;
  if (chain.length > 1) body = await callNext(chain.slice(1));
  res.writeHead(200, { 'content-type': 'application/json' });
  res.end(body);
}

http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x');
  if (u.pathname === '/work') {
    const chain = (u.searchParams.get('chain') || '').split(',').filter(Boolean);
    handleWork(chain, res).catch(e => { res.writeHead(500); res.end(String(e)); });
  } else if (u.pathname === '/stats') {
    nChange(0);
    const T = now() - S.t0;
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end(JSON.stringify({ station: name, servers: SERVERS, cs2: CS2, T_ms: T, busy_ms: S.busy_ms, busy_sq_ms2: S.busy_sq_ms2,
      completions: S.completions, resid_ms: S.resid_ms, wait_ms: S.wait_ms, n_area: S.n_area }));
  } else if (u.pathname === '/reset') {
    reset(); res.end('ok');
  } else { res.writeHead(404); res.end(); }
}).listen(st.port, '127.0.0.1', () => console.log(`${name} on ${st.port} (c=${SERVERS})`));
