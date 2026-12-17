"""Comparison of the method variants (M1-M3), of the closest analogues (Heidelberger-Trivedi, MMT of
Dobre-Niu-Casale; as published - exponential task times, and with the phase-type E[max]) against the
precise simulation (results/sim_precise_<cfg>_o<order>.csv) and the testbed measurements.
Also the decomposition of the fork-time error of M3: model E[max] vs simulated E[max] for independent
branches (same marginals) vs actual simulated E[max] (effect of the dependence between branches).
Usage: python3 scripts/compare_methods.py  ->  results/compare_methods.csv, results/compare_summary.csv,
results/fork_decomposition.csv"""
import json, sys, time
import numpy as np
import pandas as pd
sys.path.insert(0, 'model')
import qnmodel as qm
import analogs as an

CFG = {'A': 'config/system.json', 'B': 'config/system_B_scaled.json'}
cal = json.load(open('results/calibration.json'))['scale']
raw = pd.read_csv('results/measurements_raw.csv')
meas = raw.groupby(['cfg', 'N'])[['X', 'R']].mean()

VAR = {
    'M1':            lambda m, N: qm.solve(m, N, 'seq'),
    'M2':            lambda m, N: qm.solve(m, N, 'fj'),
    'M2+w':          lambda m, N: qm.solve(m, N, 'fjs', corr={'w'}, w_mode='order'),
    'M2+s':          lambda m, N: qm.solve(m, N, 'fjs', corr={'s'}),
    'M3':            lambda m, N: qm.solve(m, N, 'fjs', w_mode='order'),
    'M3 (w averaged)': lambda m, N: qm.solve(m, N, 'fjs', w_mode='mean'),
    'M3 (fixed point)': lambda m, N: qm.solve(m, N, 'fjs', w_mode='order', sib_step='fp'),
    'M2 (FCFS)':     lambda m, N: qm.solve(m, N, 'fj', disc='fcfs'),
    'M3 (FCFS)':     lambda m, N: qm.solve(m, N, 'fjs', w_mode='order', disc='fcfs'),
    'HT':            lambda m, N: an.solve_ht(m, N, emax='exp'),
    'HT + PH E[max]': lambda m, N: an.solve_ht(m, N, emax='ph'),
    'MMT':           lambda m, N: an.solve_mmt(m, N, emax='exp'),
    'MMT + PH E[max]': lambda m, N: an.solve_mmt(m, N, emax='ph'),
}
SERIES = {'M1', 'M2', 'M2+w', 'M2+s', 'M3', 'M3 (w averaged)', 'M3 (fixed point)', 'M2 (FCFS)', 'M3 (FCFS)'}   # recursive in N: one call gives all N

rows, timing, decomp = [], [], []
for tag, path in CFG.items():
    m = qm.load(path, demand_scale=cal)
    sims = {o: pd.read_csv(f'results/sim_precise_{tag}_o{o}.csv').drop(columns=['cfg']).groupby('N').mean()
            for o in (0, 1)}
    Ns = list(sims[0].index)
    for name, f in VAR.items():
        t0 = time.time()
        if name in SERIES:
            sol = f(m, max(Ns))
            res = {N: (sol['series'][N][1], sol['series'][N][0], sol['detail'][N]) for N in Ns}
        else:
            res = {}
            for N in Ns:
                s = f(m, N)
                res[N] = (s['R'], s['X'], dict(Efork=s['fork'], Eb=s['branch_means']))
        timing.append(dict(cfg=tag, variant=name, seconds=time.time() - t0))
        for N in Ns:
            R, X, det = res[N]
            row = dict(cfg=tag, variant=name, N=N, R=R, X=X)
            for o in (0, 1):
                row[f'R_sim{o}'] = sims[o].loc[N, 'R']
                row[f'eR_sim{o}'] = (R - sims[o].loc[N, 'R']) / sims[o].loc[N, 'R'] * 100
            if (tag, N) in meas.index:
                row['R_meas'] = meas.loc[(tag, N), 'R']; row['X_meas'] = meas.loc[(tag, N), 'X']
                row['eR_meas'] = (R - row['R_meas']) / row['R_meas'] * 100
                row['eX_meas'] = (X - row['X_meas']) / row['X_meas'] * 100
            rows.append(row)
            if name in ('M2', 'M3', 'M3 (w averaged)') and det.get('Efork') is not None:
                o = 1 if name == 'M3 (w averaged)' else 0
                sp = sims[o].loc[N]
                decomp.append(dict(cfg=tag, variant=name, order=o, N=N, Efork_model=det['Efork'],
                                   Efork_sim_indep=sp.Efork_indep, Efork_sim=sp.Efork,
                                   e_shape_means=(det['Efork'] / sp.Efork_indep - 1) * 100,
                                   e_dependence=(sp.Efork_indep / sp.Efork - 1) * 100,
                                   e_total=(det['Efork'] / sp.Efork - 1) * 100,
                                   e_branch_means=np.mean([(det['Eb'][i] / sp[f'Eb{i + 1}'] - 1) * 100 for i in range(3)]),
                                   corr_mean=np.mean([sp.c12, sp.c13, sp.c23])))
df = pd.DataFrame(rows)
df.to_csv('results/compare_methods.csv', index=False)
g = df[df.N > 1].groupby(['cfg', 'variant'], sort=False)
summ = pd.DataFrame({
    'MAPE_R_sim0': g.eR_sim0.apply(lambda s: s.abs().mean()),
    'max_R_sim0': g.eR_sim0.apply(lambda s: s.abs().max()),
    'MAPE_R_sim1': g.eR_sim1.apply(lambda s: s.abs().mean()),
    'MAPE_R_meas': g.eR_meas.apply(lambda s: s.abs().mean()),
    'max_R_meas': g.eR_meas.apply(lambda s: s.abs().max()),
    'MAPE_X_meas': g.eX_meas.apply(lambda s: s.abs().mean())})
n1 = df[df.N == 1].set_index(['cfg', 'variant'])[['eR_sim0', 'eR_sim1']].rename(columns=lambda c: c + '_N1')
summ = summ.join(n1).join(pd.DataFrame(timing).set_index(['cfg', 'variant'])).round(2)
summ.to_csv('results/compare_summary.csv')
pd.DataFrame(decomp).round(3).to_csv('results/fork_decomposition.csv', index=False)
print(summ.to_string())
