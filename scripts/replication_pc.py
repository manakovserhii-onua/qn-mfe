"""Repetition of the measurement campaign on a different computer (AMD Ryzen 5 5500,
Windows 11, WSL2; 18.12.2026; raw data in results/replication_pc). The model is calibrated
on these measurements in the same way (utilisation law at the lowest load of config A)
and M1-M3 are compared with them; the measurements are also compared with the original ones.
Usage: python3 scripts/replication_pc.py   (from the repository root)"""
import glob, json, re, sys
import pandas as pd
sys.path.insert(0, 'model')
import qnmodel as qm

CFG = {'A': 'config/system.json', 'B': 'config/system_B_scaled.json'}
rows = []
for f in glob.glob('results/replication_pc/raw/*.json'):
    tag, N, rep = re.match(r'.*/([AB])_N(\d+)_r(\d+)\.json', f).groups()
    r = json.load(open(f))
    row = dict(cfg=tag, N=int(N), X=r['X'], R=r['R_mean'])
    for k, s in r['stations'].items():
        row['D_' + k] = s['D_ms']
    rows.append(row)
raw = pd.DataFrame(rows)
meas = raw.groupby(['cfg', 'N']).mean()
st = [c[2:] for c in raw.columns if c.startswith('D_')]
base = qm.station_demands(qm.load(CFG['A']))
low = raw[(raw.cfg == 'A') & (raw.N == raw[raw.cfg == 'A'].N.min())]
scale = {k: low['D_' + k].mean() / base[k] for k in st}
out = []
for tag, path in CFG.items():
    m = qm.load(path, demand_scale=scale)
    Ns = sorted(raw[raw.cfg == tag].N.unique())
    for model in ('seq', 'fj', 'fjs'):
        ser = qm.solve(m, max(Ns), model)['series']
        for N in Ns:
            mX, mR = meas.loc[(tag, N), 'X'], meas.loc[(tag, N), 'R']
            out.append(dict(cfg=tag, N=N, model=model, X_meas=mX, R_meas=mR, X_pred=ser[N][0], R_pred=ser[N][1],
                            eR=abs(ser[N][1] - mR) / mR * 100, eX=abs(ser[N][0] - mX) / mX * 100))
o = pd.DataFrame(out)
o.to_csv('results/replication_pc/comparison.csv', index=False)
mape = o.groupby(['cfg', 'model'])[['eR', 'eX']].mean().round(2)
mape.to_csv('results/replication_pc/mape.csv')
print(mape)
old = pd.read_csv('results/measurements_raw.csv').groupby(['cfg', 'N'])[['X', 'R']].mean()
diff = pd.DataFrame({'dR_%': (meas.R - old.R) / old.R * 100, 'dX_%': (meas.X - old.X) / old.X * 100}).round(2)
diff.to_csv('results/replication_pc/vs_original.csv')
print(diff)
