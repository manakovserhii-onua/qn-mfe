// CPU time (ms) consumed so far by every station of stand C.
// Docker (default): cgroup of each container, read with `docker exec`.
// CPU_MODE=proc (test without Docker): sum over the process tree whose root pid
// is written in $PIDDIR/<role>.pid.
'use strict';
const { execSync } = require('node:child_process');
const fs = require('node:fs');
const ROLES = ['edge', 'gateway', 'profile', 'schedule', 'grades', 'electives', 'db'];

function dockerCpu(role) {
  const c = `qnmfe-${role}`;
  try {
    const s = execSync(`docker exec ${c} cat /sys/fs/cgroup/cpu.stat`, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] });
    const m = s.match(/usage_usec\s+(\d+)/); if (m) return Number(m[1]) / 1000;
  } catch (e) { /* fall through to cgroup v1 */ }
  const s = execSync(`docker exec ${c} cat /sys/fs/cgroup/cpuacct/cpuacct.usage`, { encoding: 'utf8' });
  return Number(s.trim()) / 1e6;
}
function treeCpu(root) {
  const TCK = 100; let tot = 0;
  const kids = pid => { try { return execSync(`pgrep -P ${pid}`, { encoding: 'utf8' }).split(/\s+/).filter(Boolean); } catch (e) { return []; } };
  const stack = [String(root)];
  while (stack.length) {
    const p = stack.pop();
    try {
      const f = fs.readFileSync(`/proc/${p}/stat`, 'utf8').split(') ')[1].split(' ');
      tot += (Number(f[11]) + Number(f[12])) * 1000 / TCK;     // utime + stime
    } catch (e) { /* process gone */ }
    stack.push(...kids(p));
  }
  return tot;
}
function snapshot() {
  const out = { t_ms: Number(process.hrtime.bigint()) / 1e6 };
  for (const r of ROLES) {
    out[r] = process.env.CPU_MODE === 'proc'
      ? treeCpu(fs.readFileSync(`${process.env.PIDDIR}/${r}.pid`, 'utf8').trim())
      : dockerCpu(r);
  }
  return out;
}
module.exports = { snapshot, ROLES };
if (require.main === module) console.log(JSON.stringify(snapshot()));
