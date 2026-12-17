"""Variants proposed by O. Ye. Chepurna (17.12.2026) checked against the precise simulation:
disc='fcfs' - waiting by the work of the requests found (2'); sib_step='explicit' - sibling occupancy
from the M2 solution of the same step (no iteration); w_mode='mean' - averaged first-visit wait.
Also MAPE against the testbed without the calibration point (A, N = 10).
Usage: python3 scripts/chep_variants.py -> results/chep_variants.csv, results/chep_summary.csv"""
import json, sys, time
import pandas as pd
sys.path.insert(0, 'model')
import qnmodel as qm

CFG = {'A': 'config/system.json', 'B': 'config/system_B_scaled.json'}
cal = json.load(open('results/calibration.json'))['scale']
raw = pd.read_csv('results/measurements_raw.csv')
meas = raw.groupby(['cfg', 'N'])[['X', 'R']].mean()
CAL = ('A', 10)

V = {
    'M2 (PS)':                       dict(model='fj'),
    'M2 (FCFS)':                     dict(model='fj', disc='fcfs'),
    'M2+w (FCFS)':                   dict(model='fjs', corr={'w'}, disc='fcfs'),
    'M2+s (FCFS)':                   dict(model='fjs', corr={'s'}, disc='fcfs'),
    'M3 17.12 (PS, fp, w order)':    dict(model='fjs'),
    'M3 (FCFS, fp, w order)':        dict(model='fjs', disc='fcfs'),
    'M3 (PS, explicit, w order)':    dict(model='fjs', sib_step='explicit'),
    'M3 (FCFS, explicit, w order)':  dict(model='fjs', sib_step='explicit', disc='fcfs'),
    'M3 08.12 (PS, fp, w mean)':     dict(model='fjs', w_mode='mean'),
    'M3 Chepurna (PS, explicit, w mean)': dict(model='fjs', sib_step='explicit', w_mode='mean'),
    'M3 (FCFS, explicit, w mean)':   dict(model='fjs', sib_step='explicit', w_mode='mean', disc='fcfs'),
}
rows, tim = [], []
for tag, path in CFG.items():
    m = qm.load(path, demand_scale=cal)
    sim = pd.read_csv(f'results/sim_precise_{tag}_o0.csv').drop(columns=['cfg']).groupby('N').mean()
    Ns = sorted(set(sim.index) | {N for (c, N) in meas.index if c == tag})
    for name, kw in V.items():
        kw = dict(kw); model = kw.pop('model')
        t0 = time.time(); sol = qm.solve(m, max(Ns), model, **kw); tim.append(time.time() - t0)
        for N in Ns:
            X, R = sol['series'][N]
            row = dict(cfg=tag, variant=name, N=N, R=R, X=X)
            if N in sim.index:
                row['eR_sim'] = (R / sim.loc[N, 'R'] - 1) * 100
                row['eX_sim'] = (X / sim.loc[N, 'X'] - 1) * 100
            if (tag, N) in meas.index:
                row['eR_meas'] = (R / meas.loc[(tag, N), 'R'] - 1) * 100
                row['eX_meas'] = (X / meas.loc[(tag, N), 'X'] - 1) * 100
                row['cal'] = (tag, N) == CAL
            rows.append(row)
df = pd.DataFrame(rows)
df.to_csv('results/chep_variants.csv', index=False)
out = []
for (tag, name), g in df.groupby(['cfg', 'variant'], sort=False):
    s = g[g.N > 1].dropna(subset=['eR_sim'])
    mm = g.dropna(subset=['eR_meas'])
    mn = mm[~mm.cal.astype(bool)]
    out.append(dict(cfg=tag, variant=name,
                    MAPE_R_sim=s.eR_sim.abs().mean(), max_R_sim=s.eR_sim.abs().max(),
                    MAPE_R_meas=mm.eR_meas.abs().mean(), MAPE_R_meas_nocal=mn.eR_meas.abs().mean(),
                    MAPE_X_meas=mm.eX_meas.abs().mean(), MAPE_X_meas_nocal=mn.eX_meas.abs().mean(),
                    e_N1=g[g.N == 1].eR_sim.iloc[0] if (g.N == 1).any() else None))
summ = pd.DataFrame(out).round(2)
summ.to_csv('results/chep_summary.csv', index=False)
print(summ.to_string(index=False))
print('time per solve, s: %.1f-%.1f' % (min(tim), max(tim)))
