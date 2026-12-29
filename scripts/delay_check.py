"""Slowdown of the micro-frontend page relative to the monolithic client at N = 30 for tau = 20, 80, 150 ms:
simulation (3 runs) and M3. Usage (from the root of qn-mfe): python3 scripts/delay_check.py"""
import json, os, sys, tempfile
sys.path.insert(0, 'model')
import qnmodel as q, fjsim as s
SC = json.load(open('results/calibration.json'))['scale']; TMP = tempfile.mkdtemp()
for tau in (20, 80, 150):
    c = json.load(open('config/system.json')); c['client_rtt_ms'] = tau
    p = os.path.join(TMP, f'{tau}.json'); json.dump(c, open(p, 'w'))
    r = {a: sum(s.simulate(p, 30, arch=a, T=3e7, warm=1e6, seed=i, demand_scale=SC)['R'] for i in (1, 2, 3)) / 3 for a in ('mfe', 'mono')}
    m = {a: q.solve(q.load(p, a, SC), 30)['R'] for a in ('mfe', 'mono')}
    print(tau, 'sim', round(r['mfe'], 1), round(r['mono'], 1), round((r['mfe'] / r['mono'] - 1) * 100, 1), '| M3', round(m['mfe'], 1), round(m['mono'], 1), round((m['mfe'] / m['mono'] - 1) * 100, 1), flush=True)
