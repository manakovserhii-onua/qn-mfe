"""What-if analysis with the calibrated model M3 (fjs), checked by simulation:
  W1  micro-frontend vs monolithic SPA, response time vs population N;
  W2  sensitivity of the page response time to client network delay tau;
  W3  scaling out the bottleneck service (variant B) - capacity and N*.
Simulation checks: model/fjsim.c (three runs of 5e7 ms, simultaneous requests in the branch order).
Usage: python3 scripts/whatif.py  (after scripts/analyze.py, uses results/calibration.json)"""
import copy, json, os, sys
import numpy as np
import pandas as pd
sys.path.insert(0, 'model')
import qnmodel as qm
import fjsim

scale = json.load(open('results/calibration.json'))['scale']
SEEDS = (21, 22, 23)


def sim(path, N, arch):
    r = [fjsim.simulate(path, N, arch, T=5e7, warm=1e6, seed=k, demand_scale=scale) for k in SEEDS]
    return np.mean([x['X'] for x in r]), np.mean([x['R'] for x in r])


out = {}

# W1: architectures vs N
rows = []
for arch in ('mfe', 'mono'):
    for tag, path in (('A', 'config/system.json'), ('B', 'config/system_B_scaled.json')):
        m = qm.load(path, arch, scale)
        ser = qm.solve(m, 160, 'fjs')['series']
        for N in range(5, 161, 5):
            rows.append(dict(arch=arch, cfg=tag, N=N, X=ser[N][0], R=ser[N][1]))
w1 = pd.DataFrame(rows); w1.to_csv('results/whatif_arch_N.csv', index=False)

# W2: RTT sensitivity at moderate load (N = 30)
rows = []
for rtt in (0, 10, 20, 40, 60, 80, 100, 150):
    for arch in ('mfe', 'mono'):
        m = qm.load('config/system.json', arch, scale); m['rtt'] = rtt
        R = qm.solve(m, 30, 'fjs')['R']
        rows.append(dict(arch=arch, rtt=rtt, R=R))
w2 = pd.DataFrame(rows)
# simulation check at three RTT values
cfg = json.load(open('config/system.json'))
for rtt in (20, 80, 150):
    cfg2 = copy.deepcopy(cfg); cfg2['client_rtt_ms'] = rtt
    p = f'/tmp/cfg_rtt{rtt}.json'; json.dump(cfg2, open(p, 'w'))
    for arch in ('mfe', 'mono'):
        w2.loc[(w2.arch == arch) & (w2.rtt == rtt), 'R_sim'] = sim(p, 30, arch)[1]
w2.to_csv('results/whatif_rtt.csv', index=False)

# W1b: simulation check of the monolith after scaling out the bottleneck (config B)
rows = []
for N in (50, 90, 110, 140):
    X, R = sim('config/system_B_scaled.json', N, 'mono')
    rows.append(dict(N=N, X=X, R=R))
pd.DataFrame(rows).to_csv('results/whatif_monoB_sim.csv', index=False)

# W3: bounds
for tag, path in (('A', 'config/system.json'), ('B', 'config/system_B_scaled.json')):
    for arch in ('mfe', 'mono'):
        m = qm.load(path, arch, scale)
        D = qm.station_demands(m); S = m['servers']
        Dmax = max(D[k] / S[k] for k in D)
        R1 = qm.solve(m, 1, 'fjs')['R']
        Rmin = qm.solve(m, 1, 'fj')['R']      # no queueing, no contention: strict lower bound of R(N)
        out[f'{tag}_{arch}'] = dict(Xmax=1000 / Dmax, bottleneck=max(D, key=lambda k: D[k] / S[k]),
                                    R1=R1, Rmin=Rmin, Nstar=(Rmin + m['Z']) / Dmax,
                                    Nstar_R1=(R1 + m['Z']) / Dmax)
json.dump(out, open('results/whatif_bounds.json', 'w'), indent=1)
print(json.dumps(out, indent=1)); print(w2.round(1))
