"""Long simulation runs with the fast simulator (model/fjsim.c): precise reference values of R and
the decomposition of the fork time (actual E[max] vs E[max] for independent branches with the same
marginals). Usage: python3 scripts/sim_precise.py A|B [order]  -> results/sim_precise_<cfg>_o<order>.csv
order 0: simultaneous branch requests reach a station in the fixed branch order (as sim.py); 1: random order."""
import json, sys
import numpy as np, pandas as pd
sys.path.insert(0, 'model')
import fjsim
CFG = {'A': 'config/system.json', 'B': 'config/system_B_scaled.json'}
tag = sys.argv[1]; path = CFG[tag]
order = int(sys.argv[2]) if len(sys.argv) > 2 else 0
scale = json.load(open('results/calibration.json'))['scale']
rows = []
for N in (1, 10, 30, 50, 70, 90, 110, 140):
    T = 2e9 if N == 1 else 2e8
    for seed in (11, 12, 13):
        r = fjsim.simulate(path, N, T=T, warm=1e6, seed=seed, demand_scale=scale, nbatch=50, order=order)
        rows.append(dict(cfg=tag, order=order, N=N, seed=seed, X=r['X'], R=r['R'], R_se=r['R_se'], seq=r['seq'],
                         Efork=r['Efork'], Efork_indep=r['Efork_indep'],
                         Eb1=r['Eb'][0], Eb2=r['Eb'][1], Eb3=r['Eb'][2],
                         c12=r['corr'][1], c13=r['corr'][2], c23=r['corr'][5], pages=r['pages']))
        print(tag, N, seed, round(r['R'], 2), round(r['Efork'], 2), round(r['Efork_indep'], 2), flush=True)
pd.DataFrame(rows).to_csv(f'results/sim_precise_{tag}_o{order}.csv', index=False)
