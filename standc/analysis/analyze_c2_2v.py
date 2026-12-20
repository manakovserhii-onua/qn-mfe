"""N2b, stand C, second campaign: the model of the testbed with TWO visits of a request to every
Node.js service that calls a downstream station (the gateway and the four services): the part of the
main-thread work before the downstream call, and the rest, which waits in the event-loop queue again
after the response (pre shares - standc/analysis/pre_share.json). Waiting times use the FCFS form of
the method (disc='fcfs': a visit waits for the work found ahead of it, whatever its own size).
The effective service demands are those realised at the same level (busy time of the event loops,
which includes throttling by the CPU quota; PostgreSQL - container CPU minus idle background), so the
comparison shows the error of the methods, not of the demands:
  N2-2v  - the N2 method (exponential service);
  N2b-2v - the extended method (measured cs2, PostgreSQL as a PS station, throughput bound from the
           container CPU demands).
Usage: python3 standc/analysis/analyze_c2_2v.py [low|mid|high] [campaign folder]   (pre shares, default mid)"""
import json, os, sys
import pandas as pd
sys.path.insert(0, 'model')
import qnmodel as qm

LEVEL = sys.argv[1] if len(sys.argv) > 1 else 'mid'
RES = sys.argv[2] if len(sys.argv) > 2 else 'standc/results_20261219'
OUT = os.path.join('standc', 'analysis', 'out2')
P = json.load(open(os.path.join(OUT, 'C2_parameters.json')))
cs2, SCHED, base_cpu, base_main = P['cs2'], P['sched'], P['base_cpu'], P['base_main']
PRE = {k: v[LEVEL] for k, v in json.load(open('standc/analysis/pre_share.json'))['stations'].items()}
SC = json.load(open('standc/config.json'))
PROF = json.load(open(os.path.join(RES, 'C', 'profile_A.json')))
STATIONS = list(SC['stations'])
IDLE_CPU = PROF['idle_ms_per_s']; IDLE_MAIN = {k: (v or 0.0) for k, v in PROF['idle_elu_ms_per_s'].items()}
meas = pd.read_csv(os.path.join(OUT, 'C2_measurements.csv'))


def vd(name, st, measure):
    r = PROF['requests'][name]
    return r['demand_main_thread_ms'][st] if (measure == 'main' and st != 'db') else r['demand_ms'][st]


def chain(name, measure, two):
    st = SC['requests'][name]['station']
    if st == 'edge':
        return [['edge', vd(name, 'edge', measure)]]
    svc = SC['requests'][name]['path'].split('/')[-1]
    g, s, d = (vd(name, x, measure) for x in ('gateway', svc, 'db'))
    if not two:
        return [['gateway', g], [svc, s], ['db', d]]
    pg, ps = PRE['gateway'], PRE[svc]
    return [['gateway', g * pg], [svc, s * ps], ['db', d], [svc, s * (1 - ps)], ['gateway', g * (1 - pg)]]


def model_cfg(tag, measure, two):
    servers = {k: v['servers'] for k, v in SC['stations'].items()}
    for k, v in SC['configs'].get(tag, {}).items():
        servers[k] = v['servers']
    cfg = dict(think_time_ms=SC['think_time_ms'], client_rtt_ms=SC['client_rtt_ms'],
               stations={k: dict(servers=c) for k, c in servers.items()}, architectures={})
    for arch, A in SC['architectures'].items():
        cfg['architectures'][arch] = dict(
            sequential=[dict(name=n, chain=chain(n, measure, two)) for n in A['sequential']],
            parallel=[dict(name=b[-1].split('.')[0], requests=[dict(name=n, chain=chain(n, measure, two)) for n in b]) for b in A['parallel']])
    path = os.path.join(OUT, f'_m2v_{LEVEL}_{tag}_{measure}_{int(two)}.json'); json.dump(cfg, open(path, 'w'))
    return path


def no_bg(row, k, measure):
    X = row['X']
    if measure == 'elu' and k != 'db':
        return max(0.0, row['Delu_' + k] - IDLE_MAIN[k] / X)
    return max(0.0, row['Dcpu_' + k] - IDLE_CPU[k] / X)


rows = []
for (tag, arch), g in meas.groupby(['cfg', 'arch']):
    for _, row in g.iterrows():
        N = int(row.N)
        se = {k: no_bg(row, k, 'elu') / (base_main[k] if k != 'db' else base_cpu[k]) for k in STATIONS}
        Dcr = qm.station_demands(qm.load(model_cfg(tag, 'cpu', False), arch=arch,
                                         demand_scale={k: no_bg(row, k, 'cpu') / base_cpu[k] for k in STATIONS}))
        m = qm.load(model_cfg(tag, 'main', True), arch=arch, demand_scale=se)
        for name, kw in (('N2-2v', dict(disc='fcfs')),
                         ('N2b-2v', dict(disc='fcfs', cs2=cs2, sched=SCHED, bound_demands=Dcr))):
            X, R = qm.solve(m, N, 'fjs', **kw)['series'][N]
            rows.append(dict(cfg=tag, arch=arch, N=N, variant=name, X_pred=X, R_pred=R, X_meas=row.X, R_meas=row.R))
c = pd.DataFrame(rows)
c['sR'] = (c.R_pred - c.R_meas) / c.R_meas * 100; c['eR'] = c.sR.abs(); c['eX'] = (c.X_pred - c.X_meas).abs() / c.X_meas * 100
c.to_csv(os.path.join(OUT, f'C2v_{LEVEL}_comparison.csv'), index=False)
mape = c.groupby(['cfg', 'arch', 'variant']).agg(MAPE_R=('eR', 'mean'), max_R=('eR', 'max'), MAPE_X=('eX', 'mean')).round(2)
mape.to_csv(os.path.join(OUT, f'C2v_{LEVEL}_mape.csv'))
pd.set_option('display.width', 200)
print('pre shares', LEVEL, PRE); print(mape); print(c.pivot_table(index=['cfg', 'arch', 'N'], columns='variant', values='sR').round(1))
