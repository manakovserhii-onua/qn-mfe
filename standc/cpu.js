// CPU time (ms) consumed so far by every station of stand C.
// Docker (default): cpu.stat of each container's cgroup, read directly from the
// host (no process is started inside the container, so reading adds no CPU to it);
// if the host path is not found, falls back to `docker exec cat` (adds ~0.03 s CPU).
// CPU_MODE=proc (test without Docker): sum over the process tree whose root pid
// is written in $PIDDIR/<role>.pid.
'use strict';
const { execSync } = require('node:child_process');
const fs = require('node:fs');
const ROLES = ['edge', 'gateway', 'profile', 'schedule', 'grades', 'electives', 'db'];

const hostPath = {};
function resolveHost(role) {
  if (role in hostPath) return hostPath[role];
  let p = null;
  try {
    const id = execSync(`docker inspect -f '{{.Id}}' qnmfe-${role}`, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();
    for (const c of [`/sys/fs/cgroup/system.slice/docker-${id}.scope/cpu.stat`, `/sys/fs/cgroup/docker/${id}/cpu.stat`,
                     `/sys/fs/cgroup/cpuacct/docker/${id}/cpuacct.usage`])
      if (fs.existsSync(c)) { p = c; break; }
  } catch (e) { /* container not found */ }
  return (hostPath[role] = p);
}
function dockerCpu(role) {
  const p = resolveHost(role);
  if (p) {
    const s = fs.readFileSync(p, 'utf8');
    if (p.endsWith('cpuacct.usage')) return Number(s.trim()) / 1e6;
    return Number(s.match(/usage_usec\s+(\d+)/)[1]) / 1000;
  }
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
function source() { return process.env.CPU_MODE === 'proc' ? 'proc' : ROLES.map(r => `${r}:${resolveHost(r) ? 'host' : 'exec'}`).join(' '); }
module.exports = { snapshot, ROLES, source };
if (require.main === module) { console.log(JSON.stringify(snapshot())); console.log(source()); }
