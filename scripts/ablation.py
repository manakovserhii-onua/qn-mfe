"""Ablation of the M3 sibling corrections: M2, M2+w, M2+s and M3 (w + s) against the testbed and the
precise simulation of the same network (results/sim_precise_<cfg>_o0.csv, see scripts/sim_precise.py;
N = 1 is included). Usage: python3 scripts/ablation.py   (from the repository root)"""
import json, sys
import numpy as np
import pandas as pd
sys.path.insert(0, 'model')
import qnmodel as qm

CFG = {'A': 'config/system.json', 'B': 'config/system_B_scaled.json'}
cal = json.load(open('results/calibration.json'))
raw = pd.read_csv('results/measurements_raw.csv')
meas = raw.groupby(['cfg', 'N'])[['X', 'R']].mean()

VARIANTS = {'M2': ('fj', None), 'M2+w': ('fjs', {'w'}), 'M2+s': ('fjs', {'s'}), 'M3': ('fjs', {'w', 's'})}
rows = []
for tag, path in CFG.items():
    m = qm.load(path, demand_scale=cal['scale'])
    sim = pd.read_csv(f'results/sim_precise_{tag}_o0.csv').groupby('N')[['X', 'R']].mean()
    Ns = list(sim.index)
    for name, (model, corr) in VARIANTS.items():
        ser = qm.solve(m, max(Ns), model, corr=corr)['series']
        for N in Ns:
            ok = (tag, N) in meas.index
            rows.append(dict(cfg=tag, variant=name, N=N, R=ser[N][1], X=ser[N][0], R_sim=sim.loc[N, 'R'],
                             R_meas=meas.loc[(tag, N), 'R'] if ok else np.nan,
                             X_meas=meas.loc[(tag, N), 'X'] if ok else np.nan))
df = pd.DataFrame(rows)
df['eR_meas'] = (df.R - df.R_meas) / df.R_meas * 100
df['eX_meas'] = (df.X - df.X_meas) / df.X_meas * 100
df['eR_sim'] = (df.R - df.R_sim) / df.R_sim * 100
df.to_csv('results/ablation.csv', index=False)
g = df[df.N > 1].groupby(['cfg', 'variant'], sort=False)
summ = pd.DataFrame({'MAPE_R_meas': g.eR_meas.apply(lambda s: s.abs().mean()),
                     'max_R_meas': g.eR_meas.apply(lambda s: s.abs().max()),
                     'MAPE_X_meas': g.eX_meas.apply(lambda s: s.abs().mean()),
                     'MAPE_R_sim': g.eR_sim.apply(lambda s: s.abs().mean()),
                     'max_R_sim': g.eR_sim.apply(lambda s: s.abs().max())}).round(2)
n1 = df[df.N == 1].set_index(['cfg', 'variant'])[['R', 'R_sim', 'eR_sim']].round(2)
summ = summ.join(n1.rename(columns={'R': 'R_N1', 'R_sim': 'Rsim_N1', 'eR_sim': 'e_N1_%'}))
summ.to_csv('results/ablation_summary.csv')
print(summ.to_string())
