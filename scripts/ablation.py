"""Ablation of the M3 sibling corrections and recomputation with the exact E[max].
Compares M2, M2+w, M2+s and M3 (w+s; siblings counted in the queueing part, fixed point at the
current population) and the earlier M3 form (whole residence time, step n-1) against the
testbed and the simulation model; N = 1 is checked against long simulation runs.
Usage: python3 scripts/ablation.py   (from the repository root)"""
import json, sys
import numpy as np
import pandas as pd
sys.path.insert(0, 'model')
import qnmodel as qm
import sim as qs

CFG = {'A': 'config/system.json', 'B': 'config/system_B_scaled.json'}
cal = json.load(open('results/calibration.json'))
pred = pd.read_csv('results/predictions.csv')
raw = pd.read_csv('results/measurements_raw.csv')
meas = raw.groupby(['cfg', 'N'])[['X', 'R']].mean()

VARIANTS = {'M2': ('fj', None, 'queue', 'fp'),
            'M2+w': ('fjs', {'w'}, 'queue', 'fp'),
            'M2+s': ('fjs', {'s'}, 'queue', 'fp'),
            'M3': ('fjs', {'w', 's'}, 'queue', 'fp'),
            'M3 (s: full residence, step n-1)': ('fjs', {'w', 's'}, 'full', 'lag')}
rows = []
for tag, path in CFG.items():
    m = qm.load(path, demand_scale=cal['scale'])
    Ns = sorted(meas.loc[tag].index)
    # exact single-page reference (N = 1) from long simulation runs
    s1 = [qs.simulate(path, 1, T=200_000_000, warm=100_000, seed=s, demand_scale=cal['scale']) for s in (1, 2, 3)]
    sim1 = np.mean([r['R'] for r in s1])
    for name, (model, corr, part, step) in VARIANTS.items():
        ser = qm.solve(m, max(Ns), model, corr=corr, sib_part=part, sib_step=step)['series']
        rows.append(dict(cfg=tag, variant=name, N=1, R=ser[1][1], X=ser[1][0], R_sim=sim1, R_meas=np.nan, X_meas=np.nan))
        for N in Ns:
            sp = pred[(pred.cfg == tag) & (pred.N == N) & (pred.model == 'sim')].iloc[0]
            rows.append(dict(cfg=tag, variant=name, N=N, R=ser[N][1], X=ser[N][0], R_sim=sp.R,
                             R_meas=meas.loc[(tag, N), 'R'], X_meas=meas.loc[(tag, N), 'X']))
df = pd.DataFrame(rows)
df['eR_meas'] = (df.R - df.R_meas) / df.R_meas * 100
df['eX_meas'] = (df.X - df.X_meas) / df.X_meas * 100
df['eR_sim'] = (df.R - df.R_sim) / df.R_sim * 100
df.to_csv('results/ablation.csv', index=False)
g = df[df.N > 1].groupby(['cfg', 'variant'])
summ = pd.DataFrame({'MAPE_R_meas': g.eR_meas.apply(lambda s: s.abs().mean()),
                     'max_R_meas': g.eR_meas.apply(lambda s: s.abs().max()),
                     'MAPE_X_meas': g.eX_meas.apply(lambda s: s.abs().mean()),
                     'MAPE_R_sim': g.eR_sim.apply(lambda s: s.abs().mean())}).round(2)
n1 = df[df.N == 1].set_index(['cfg', 'variant'])[['R', 'R_sim', 'eR_sim']].round(2)
summ = summ.join(n1.rename(columns={'R': 'R_N1', 'R_sim': 'Rsim_N1', 'eR_sim': 'e_N1_%'}))
summ.to_csv('results/ablation_summary.csv')
print(summ.to_string())
