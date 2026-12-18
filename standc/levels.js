// Chooses the populations N for stand C from the profiled demands, so that the
// levels cover the same relative range as in configs A/B of the emulated testbed
// (N* of A was about 80; levels 10..140 are 0.125..1.75 of N*).
// Usage: node levels.js <profile.json> <config tag>   -> prints the levels
'use strict';
const fs = require('fs'), path = require('path');
const CFG = JSON.parse(fs.readFileSync(path.join(__dirname, 'config.json'), 'utf8'));
const P = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const tag = process.argv[3] || 'A';
const A = CFG.architectures.mfe;
const names = [...A.sequential, ...A.parallel.flat()];
const D = {};
for (const n of names) for (const [r, d] of Object.entries(P.requests[n].demand_ms)) D[r] = (D[r] || 0) + d;
let dmax = 0, who = '';
for (const [r, d] of Object.entries(D)) {
  const c = CFG.configs[tag]?.[r]?.servers ?? CFG.stations[r].servers;
  if (d / c > dmax) { dmax = d / c; who = r; }
}
const R0 = 200, Nstar = (CFG.think_time_ms + R0) / dmax;
const rel = [0.125, 0.375, 0.625, 0.875, 1.125, 1.375, 1.75];
const lv = [...new Set(rel.map(x => Math.max(2, Math.round(Nstar * x))))];
process.stderr.write(`bottleneck ${who} D/c=${dmax.toFixed(1)} ms, N*~${Nstar.toFixed(0)}\n`);
console.log(lv.join(' '));
