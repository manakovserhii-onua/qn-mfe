"""N2b, second campaign (19.12.2026, AMD Ryzen 5 5500, Windows 11 + WSL2): emulated testbed with
non-exponential service times (cs2 = 0 and 0.25, two-moment fit; configs A and B; 7 levels x 2 runs).
The model is calibrated as in N2 (utilisation law at the lowest load of config A of the same cs2) and
the N2 method (exponential assumption) is compared with the extended method (known cs2).
Usage: python3 scripts/n2b_emu_check.py   (from the repository root)
Output: results/n2b/campaign2/emu_comparison.csv, emu_mape.csv"""
import glob, json, re, sys
import pandas as pd
sys.path.insert(0, 'model')
import qnmodel as qm

OUT = 'results/n2b/campaign2'
CFG = {'A': 'config/system.json', 'B': 'config/system_B_scaled.json'}
rows = []
for f in glob.glob(f'{OUT}/emu_raw/*.json'):
    tag, cs, N, rep = re.match(r'.*/([AB])_(cs0|cs025)_N(\d+)_r(\d+)\.json', f).groups()
    r = json.load(open(f))
    row = dict(cfg=tag, cs2={'cs0': 0.0, 'cs025': 0.25}[cs], N=int(N), X=r['X'], R=r['R_mean'])
    for k, s in r['stations'].items():
        row['D_' + k] = s['D_ms']; row['cs2r_' + k] = s.get('cs2_realised')
    rows.append(row)
raw = pd.DataFrame(rows)
meas = raw.groupby(['cfg', 'cs2', 'N']).mean().reset_index()
st = [c[2:] for c in raw.columns if c.startswith('D_')]
base = qm.station_demands(qm.load(CFG['A']))
out = []
for cs, gcs in meas.groupby('cs2'):
    lowA = gcs[gcs.cfg == 'A'].sort_values('N').iloc[0]
    scale = {k: lowA['D_' + k] / base[k] for k in st}
    for tag, g in gcs.groupby('cfg'):
        m = qm.load(CFG[tag], demand_scale=scale)
        Ns = sorted(g.N)
        sers = {'N2 (M3)': qm.solve(m, max(Ns), 'fjs')['series'],
                'M3+cs2': qm.solve(m, max(Ns), 'fjs', cs2={k: cs for k in m['servers']})['series']}
        for name, ser in sers.items():
            for r in g.itertuples():
                out.append(dict(cfg=tag, cs2=cs, N=r.N, method=name, R_meas=r.R, X_meas=r.X, R_pred=ser[r.N][1], X_pred=ser[r.N][0],
                                sR=(ser[r.N][1] - r.R) / r.R * 100, eR=abs(ser[r.N][1] - r.R) / r.R * 100, eX=abs(ser[r.N][0] - r.X) / r.X * 100))
o = pd.DataFrame(out); o.to_csv(f'{OUT}/emu_comparison.csv', index=False)
mape = o.groupby(['cfg', 'cs2', 'method']).agg(MAPE_R=('eR', 'mean'), max_R=('eR', 'max'), MAPE_X=('eX', 'mean')).round(2)
mape.to_csv(f'{OUT}/emu_mape.csv')
pd.set_option('display.width', 200)
print(mape)
print(o.pivot_table(index=['cfg', 'cs2', 'N'], columns='method', values='sR').round(1))
print('realised cs2 (mean over levels):', {k: round(raw['cs2r_' + k].mean(), 3) for k in st})
