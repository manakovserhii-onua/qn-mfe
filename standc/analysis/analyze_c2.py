"""N2b, stand C, second campaign (19.12.2026): the N2 method and the extended method against the
measurements of configs A, B and the monolith. Demand measures of every Node.js station: the CPU time
of the container (cgroup, helper threads included), the CPU time of the main threads and the busy time
of the event loops (ELU); the squared coefficients of variation cs2 of the service time come from the
per-request service times of profiling (Node.js) and from pg_stat_statements (PostgreSQL, PS station).
Variants (model calibrated at the lowest load of config A, as in N2):
  N2            - container CPU demands, exponential service (the N2 method, as in the first campaign);
  N2+cs2        - the same demands, measured cs2 (residual correction, phase-type branches, bound);
  N2b           - main-thread demands minus idle background, measured cs2, and the throughput bound from
                  the container CPU demands (a CPU quota limits all threads of the container);
  N2b-realised  - as N2b, but with the main-thread demands realised at the same level;
  N2b-realised-ELU - as N2b, but with the effective service demands realised at the same level (busy time of the
                  event loops, which includes throttling by the CPU quota): the error of the method alone;
  N2-realised-ELU - the N2 method with the same effective demands (the same comparison for the N2 method).
Usage: python3 standc/analysis/analyze_c2.py [campaign folder, default standc/results_20261219]"""
import glob, json, os, sys
import pandas as pd
sys.path.insert(0, 'model')
import qnmodel as qm

RES = sys.argv[1] if len(sys.argv) > 1 else 'standc/results_20261219'
OUT = os.path.join('standc', 'analysis', 'out2'); os.makedirs(OUT, exist_ok=True)
SC = json.load(open('standc/config.json'))
PROF = json.load(open(os.path.join(RES, 'C', 'profile_A.json')))
STATIONS = list(SC['stations']); NODE = [k for k in STATIONS if k != 'db']
IDLE_CPU = PROF['idle_ms_per_s']; IDLE_MAIN = {k: (v or 0.0) for k, v in PROF['idle_elu_ms_per_s'].items()}


def visit_demand(name, st, measure):
    r = PROF['requests'][name]
    if measure == 'main' and st != 'db':
        return r['demand_main_thread_ms'][st]
    return r['demand_ms'][st]


def chain(name, measure):
    st = SC['requests'][name]['station']
    if st == 'edge':
        return [['edge', visit_demand(name, 'edge', measure)]]
    svc = SC['requests'][name]['path'].split('/')[-1]
    return [[s, visit_demand(name, s, measure)] for s in ('gateway', svc, 'db')]


def model_cfg(tag, measure):
    servers = {k: v['servers'] for k, v in SC['stations'].items()}
    for k, v in SC['configs'].get(tag, {}).items():
        servers[k] = v['servers']
    cfg = dict(think_time_ms=SC['think_time_ms'], client_rtt_ms=SC['client_rtt_ms'],
               stations={k: dict(servers=c) for k, c in servers.items()}, architectures={})
    for arch, A in SC['architectures'].items():
        cfg['architectures'][arch] = dict(
            sequential=[dict(name=n, chain=chain(n, measure)) for n in A['sequential']],
            parallel=[dict(name=b[-1].split('.')[0], requests=[dict(name=n, chain=chain(n, measure)) for n in b]) for b in A['parallel']])
    path = os.path.join(OUT, f'_m_{tag}_{measure}.json'); json.dump(cfg, open(path, 'w'))
    return path


# cs2 of every station: service-time weighted mean over its request types (profiling)
cs2 = {}
for k in NODE:
    num = den = 0.0
    for r in PROF['requests'].values():
        for key, t in r['service'].items():
            if key.startswith(k + ':') and 'down:' not in key and t['n'] > 1:
                num += t['mean'] * t['cs2']; den += t['mean']
    cs2[k] = num / den
num = den = 0.0
for r in PROF['requests'].values():
    q = r.get('db_query')
    if q and q['calls'] > 1:
        num += q['mean_ms'] * q['cs2']; den += q['mean_ms']
cs2['db'] = num / den
SCHED = {k: ('ps' if k == 'db' else 'fcfs') for k in STATIONS}

# measurements
rows = []
for f in glob.glob(os.path.join(RES, 'C', 'raw*', '*.json')):
    r = json.load(open(f))
    row = dict(cfg=r['config'], arch=r['arch'], N=r['N'], X=r['X'], R=r['R_mean'], hostU=r['host']['U'])
    for k, s in r['stations'].items():
        row['Dcpu_' + k] = s['D_ms']; row['U_' + k] = s['U']
        row['Dmain_' + k] = s.get('D_main_thread_ms') if k != 'db' else None
        row['Delu_' + k] = s.get('D_elu_ms') if k != 'db' else None
    rows.append(row)
raw = pd.DataFrame(rows)
meas = raw.groupby(['cfg', 'arch', 'N']).mean().reset_index()
meas.to_csv(os.path.join(OUT, 'C2_measurements.csv'), index=False)


def no_bg(row, k, measure):
    """demand per page at a level minus the idle background of the station (ms/s divided by pages/s)"""
    X = row['X']                                      # pages/s
    if measure == 'main' and k != 'db':
        return max(0.0, row['Dmain_' + k] - IDLE_MAIN[k] / X)
    return max(0.0, row['Dcpu_' + k] - IDLE_CPU[k] / X)


base_cpu = qm.station_demands(qm.load(model_cfg('A', 'cpu')))
base_main = qm.station_demands(qm.load(model_cfg('A', 'main')))
low = meas[(meas.cfg == 'A') & (meas.arch == 'mfe')].sort_values('N').iloc[0]
cal_n2 = {k: low['Dcpu_' + k] / base_cpu[k] for k in STATIONS}                       # as in N2
cal_main = {k: no_bg(low, k, 'main') / base_main[k] for k in STATIONS}
bound_cal = {k: no_bg(low, k, 'cpu') for k in STATIONS}                                # per page, model A
json.dump(dict(cs2=cs2, sched=SCHED, scale_N2=cal_n2, scale_main=cal_main, bound_cpu_per_page=bound_cal,
               base_cpu=base_cpu, base_main=base_main), open(os.path.join(OUT, 'C2_parameters.json'), 'w'), indent=1)

pred = []
for (tag, arch), g in meas.groupby(['cfg', 'arch']):
    Ns = sorted(g.N); Nmax = int(max(Ns))
    mc = qm.load(model_cfg(tag, 'cpu'), arch=arch, demand_scale=cal_n2)
    mm = qm.load(model_cfg(tag, 'main'), arch=arch, demand_scale=cal_main)
    # bound: container CPU per page of this architecture = calibrated CPU demands of the model
    Dc = qm.station_demands(qm.load(model_cfg(tag, 'cpu'), arch=arch, demand_scale={k: bound_cal[k] / base_cpu[k] for k in STATIONS}))
    sers = {'N2': qm.solve(mc, Nmax, 'fjs')['series'],
            'N2+cs2': qm.solve(mc, Nmax, 'fjs', cs2=cs2, sched=SCHED)['series'],
            'N2b': qm.solve(mm, Nmax, 'fjs', cs2=cs2, sched=SCHED, bound_demands=Dc)['series']}
    for name, ser in sers.items():
        for N in Ns:
            pred.append(dict(cfg=tag, arch=arch, N=N, variant=name, X=ser[N][0], R=ser[N][1]))
    for _, row in g.iterrows():                       # demands realised at the same level
        N = int(row.N)
        sm = {k: no_bg(row, k, 'main') / base_main[k] for k in STATIONS}
        Dcr = qm.station_demands(qm.load(model_cfg(tag, 'cpu'), arch=arch, demand_scale={k: no_bg(row, k, 'cpu') / base_cpu[k] for k in STATIONS}))
        se = {k: (max(0.0, row['Delu_' + k] - IDLE_MAIN[k] / row['X']) if k != 'db' else no_bg(row, k, 'cpu')) / (base_main[k] if k != 'db' else base_cpu[k]) for k in STATIONS}
        for name, kw, mdl in (('N2b-realised-ELU', dict(cs2=cs2, sched=SCHED, bound_demands=Dcr), qm.load(model_cfg(tag, 'main'), arch=arch, demand_scale=se)),
                              ('N2-realised-ELU', {}, qm.load(model_cfg(tag, 'main'), arch=arch, demand_scale=se)),
                              ('N2-realised', {}, qm.load(model_cfg(tag, 'cpu'), arch=arch, demand_scale={k: row['Dcpu_' + k] / base_cpu[k] for k in STATIONS})),
                              ('N2b-realised', dict(cs2=cs2, sched=SCHED, bound_demands=Dcr), qm.load(model_cfg(tag, 'main'), arch=arch, demand_scale=sm))):
            ser = qm.solve(mdl, N, 'fjs', **kw)['series']
            pred.append(dict(cfg=tag, arch=arch, N=N, variant=name, X=ser[N][0], R=ser[N][1]))
pred = pd.DataFrame(pred)
cmp = pred.merge(meas[['cfg', 'arch', 'N', 'X', 'R']], on=['cfg', 'arch', 'N'], suffixes=('_pred', '_meas'))
cmp['eR'] = (cmp.R_pred - cmp.R_meas).abs() / cmp.R_meas * 100
cmp['sR'] = (cmp.R_pred - cmp.R_meas) / cmp.R_meas * 100
cmp['eX'] = (cmp.X_pred - cmp.X_meas).abs() / cmp.X_meas * 100
cmp.to_csv(os.path.join(OUT, 'C2_comparison.csv'), index=False)
mape = cmp.groupby(['cfg', 'arch', 'variant']).agg(MAPE_R=('eR', 'mean'), max_R=('eR', 'max'), MAPE_X=('eX', 'mean')).round(2)
mape.to_csv(os.path.join(OUT, 'C2_mape.csv'))
pd.set_option('display.width', 220); pd.set_option('display.max_rows', 200)
print('cs2:', {k: round(v, 3) for k, v in cs2.items()})
print(mape)
print(cmp.pivot_table(index=['cfg', 'arch', 'N'], columns='variant', values='sR').round(1))
