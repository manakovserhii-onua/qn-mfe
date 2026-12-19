"""Stand C: builds the analytical model from the profiled demands, calibrates it at
the lowest load of config A (utilisation law, as for the emulated testbed) and compares
M1 (seq), M2 (fj), M3 (fjs) with the measurements of configs A, B and the monolith.
Also solves each level with the demands realised at that level (utilisation law at the
same N), which separates the error of the method from the drift of the demands.
Usage: python3 standc/analysis/analyze_c.py [campaign folder, default standc/results_20261218]   (from the repository root)"""
import glob, json, os, sys, collections
import numpy as np, pandas as pd
sys.path.insert(0, 'model')
import qnmodel as qm

RES = sys.argv[1] if len(sys.argv) > 1 else 'standc/results_20261218'
OUT = os.path.join('standc', 'analysis', 'out'); os.makedirs(OUT, exist_ok=True)
SC = json.load(open('standc/config.json'))
PROF = json.load(open(os.path.join(RES, 'C', 'profile_A.json')))
STATIONS = list(SC['stations'])
MEMBERS = {'edge': ['edge'], 'gateway': ['gateway', None, 'db']}   # which stations a request visits

def chain(name):
    st = SC['requests'][name]['station']
    d = PROF['requests'][name]['demand_ms']
    if st == 'edge':
        return [['edge', d['edge']]]
    svc = SC['requests'][name]['path'].split('/')[-1]
    return [['gateway', d['gateway']], [svc, d[svc]], ['db', d['db']]]

def model_cfg(tag):
    servers = {k: v['servers'] for k, v in SC['stations'].items()}
    for k, v in SC['configs'].get(tag, {}).items():
        servers[k] = v['servers']
    cfg = dict(think_time_ms=SC['think_time_ms'], client_rtt_ms=SC['client_rtt_ms'],
               stations={k: dict(servers=c) for k, c in servers.items()}, architectures={})
    for arch, A in SC['architectures'].items():
        cfg['architectures'][arch] = dict(
            sequential=[dict(name=n, chain=chain(n)) for n in A['sequential']],
            parallel=[dict(name=b[-1].split('.')[0], requests=[dict(name=n, chain=chain(n)) for n in b]) for b in A['parallel']])
    return cfg

# measurements
rows = []
for f in glob.glob(os.path.join(RES, 'C', 'raw*', '*.json')):
    r = json.load(open(f))
    row = dict(cfg=r['config'], arch=r['arch'], N=r['N'], X=r['X'], R=r['R_mean'], load=r['host_load1'])
    for k, s in r['stations'].items(): row['D_' + k] = s['D_ms']; row['U_' + k] = s['U']
    rows.append(row)
raw = pd.DataFrame(rows)
meas = raw.groupby(['cfg', 'arch', 'N']).mean().reset_index()
meas.to_csv(os.path.join(OUT, 'C_measurements.csv'), index=False)

def solve_cfg(tag, arch, scale, Nmax, model):
    path = os.path.join(OUT, f'_m_{tag}.json'); json.dump(model_cfg(tag), open(path, 'w'))
    m = qm.load(path, arch=arch, demand_scale=scale)
    return qm.solve(m, Nmax, model)['series']

# demands of the model as profiled, and calibration scale at the lowest load of A (mfe)
base = qm.station_demands(qm.load((json.dump(model_cfg('A'), open(os.path.join(OUT, '_m_A.json'), 'w')), os.path.join(OUT, '_m_A.json'))[1]))
low = meas[(meas.cfg == 'A') & (meas.arch == 'mfe')].sort_values('N').iloc[0]
cal = {k: low['D_' + k] / base[k] for k in STATIONS}
json.dump(dict(D_profiled=base, D_lowest_A={k: low['D_' + k] for k in STATIONS}, scale=cal), open(os.path.join(OUT, 'C_calibration.json'), 'w'), indent=1)

pred = []
for (tag, arch), g in meas.groupby(['cfg', 'arch']):
    Ns = sorted(g.N)
    for label, scale in (('profiled', None), ('calibrated', cal)):
        for model in ('seq', 'fj', 'fjs'):
            ser = solve_cfg(tag, arch, scale, max(Ns), model)
            for N in Ns:
                pred.append(dict(cfg=tag, arch=arch, N=N, demands=label, model=model, X=ser[N][0], R=ser[N][1]))
    # demands realised at the same level (not a prediction: shows the error of the method alone)
    for _, row in g.iterrows():
        sc = {k: row['D_' + k] / base[k] for k in STATIONS}
        for model in ('seq', 'fj', 'fjs'):
            ser = solve_cfg(tag, arch, sc, int(row.N), model)
            pred.append(dict(cfg=tag, arch=arch, N=int(row.N), demands='realised', model=model, X=ser[int(row.N)][0], R=ser[int(row.N)][1]))
pred = pd.DataFrame(pred)
cmp = pred.merge(meas[['cfg', 'arch', 'N', 'X', 'R']], on=['cfg', 'arch', 'N'], suffixes=('_pred', '_meas'))
cmp['eR'] = (cmp.R_pred - cmp.R_meas).abs() / cmp.R_meas * 100
cmp['eX'] = (cmp.X_pred - cmp.X_meas).abs() / cmp.X_meas * 100
cmp['sR'] = (cmp.R_pred - cmp.R_meas) / cmp.R_meas * 100
cmp.to_csv(os.path.join(OUT, 'C_comparison.csv'), index=False)
mape = cmp.groupby(['cfg', 'arch', 'demands', 'model']).agg(eR=('eR', 'mean'), eR_max=('eR', 'max'), eX=('eX', 'mean'), eX_max=('eX', 'max')).round(2)
mape.to_csv(os.path.join(OUT, 'C_mape.csv'))
pd.set_option('display.width', 200)
print(mape)
