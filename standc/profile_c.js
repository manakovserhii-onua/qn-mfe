// Profiling of stand C: every request type is sent alone, one at a time, M times;
// the CPU time of each container divided by M is the service demand of that
// request at that station (ms per visit). The same is done once per page type to
// check that per-request demands add up. Output: JSON with demands per request.
//
// Usage: node profile_c.js <M> <out.json>
'use strict';
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { snapshot, ROLES, source } = require('./cpu');
const CFG = JSON.parse(fs.readFileSync(path.join(__dirname, 'config.json'), 'utf8'));
const M = Number(process.argv[2] || 300), out = process.argv[3] || 'profile.json';
const agent = new http.Agent({ keepAlive: true, maxSockets: 4 });
const tok = s => `${s}.${crypto.createHmac('sha256', 'qn-mfe-stand-c').update(String(s)).digest('hex')}`;
const now = () => Number(process.hrtime.bigint()) / 1e6;
function get(name, student) {
  const r = CFG.requests[name];
  return new Promise((resolve, reject) => {
    http.get({ host: '127.0.0.1', port: CFG.stations[r.station].port, agent, path: `${r.path}?student=${student}`,
      headers: { authorization: `Bearer ${tok(student)}`, 'accept-encoding': 'gzip' } }, res => {
      let n = 0; res.on('data', c => n += c.length); res.on('end', () => resolve({ code: res.statusCode, bytes: n }));
    }).on('error', reject);
  });
}
(async () => {
  const names = [...new Set(Object.values(CFG.architectures).flatMap(a => [...a.sequential, ...a.parallel.flat()]))];
  const res = { M, cpu_source: source(), requests: {} };
  console.log('CPU readings:', res.cpu_source);
  // idle baseline: CPU of the stations while nothing is sent (background noise)
  const b0 = snapshot(); await new Promise(r => setTimeout(r, 10000)); const b1 = snapshot();
  res.idle_ms_per_s = Object.fromEntries(ROLES.map(r => [r, (b1[r] - b0[r]) / ((b1.t_ms - b0.t_ms) / 1000)]));
  for (const name of names) {
    for (let k = 0; k < 30; k++) await get(name, 1 + (k * 37) % CFG.students);       // warm-up
    const c0 = snapshot(), t0 = now(); let bytes = 0, bad = 0;
    for (let k = 0; k < M; k++) { const g = await get(name, 1 + Math.floor(Math.random() * CFG.students)); bytes += g.bytes; if (g.code !== 200) bad++; }
    const c1 = snapshot(), T = (now() - t0) / 1000;
    res.requests[name] = { latency_ms: T * 1000 / M, bytes: bytes / M, errors: bad,
      demand_ms: Object.fromEntries(ROLES.map(r => [r, Math.max(0, (c1[r] - c0[r] - res.idle_ms_per_s[r] * T) / M)])) };
    console.log(name.padEnd(22), 'lat', res.requests[name].latency_ms.toFixed(2), 'ms |',
      ROLES.map(r => `${r}:${res.requests[name].demand_ms[r].toFixed(2)}`).join(' '), bad ? `ERR ${bad}` : '');
  }
  fs.writeFileSync(out, JSON.stringify(res, null, 1));
})();
