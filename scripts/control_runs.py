"""Control runs for the statements of Sections 5 and 6: branch distributions and dependence, bottleneck
utilization of the variants, first visits with unequal means, monolithic client, network delay crossover.
Usage (from the repository root): python3 scripts/control_runs.py   (about 9 min)"""
import csv, json, os, sys, tempfile
sys.path.insert(0, os.path.join(os.getcwd(), 'model'))
import qnmodel as q, fjsim as s
A, B = 'config/system.json', 'config/system_B_scaled.json'
SC = json.load(open('results/calibration.json'))['scale']
TMP = tempfile.mkdtemp()

def cfg(src, tau):
    c = json.load(open(src)); c['client_rtt_ms'] = tau
    p = os.path.join(TMP, f'{os.path.basename(src)}_{tau}.json'); json.dump(c, open(p, 'w')); return p

def sim(p, N, arch, T=3e7):
    return sum(s.simulate(p, N, arch=arch, T=T, warm=1e6, seed=i, demand_scale=SC)['R'] for i in (1, 2, 3)) / 3

def branches():
    print('E[max] vs independent branches (simulation), %: cfg N M2 M2+w M2+s M3 | effect of dependence')
    tot = {}
    for x in csv.DictReader(open('results/fork_decomposition.csv')):
        if x['variant'] != 'M3': continue
        m = q.load(A if x['cfg'] == 'A' else B, demand_scale=SC); ref = float(x['Efork_sim_indep'])
        v = [(q.solve(m, int(x['N']), model='fjs', corr=c)['fork'] / ref - 1) * 100
             for c in (set(), {'w'}, {'s'}, {'w', 's'})]
        print(x['cfg'], x['N'], *[f'{a:.2f}' for a in v], '|', f"{(ref / float(x['Efork_sim']) - 1) * 100:.2f}"); tot.setdefault(x['cfg'], []).append(v)
    for k, r in tot.items():
        print(k, 'mean |dev|:', *[f'{sum(abs(a[i]) for a in r) / len(r):.2f}' for i in range(4)])

def mono():
    print('monolithic client, deviation of R from simulation, %: cfg N R_sim M2 M3')
    for name, src in (('A', A), ('B', B)):
        p = cfg(src, 20); m = q.load(p, 'mono', SC)
        for n in (1, 10, 30, 50, 70, 90, 110, 140):
            r = sim(p, n, 'mono', 1e8 if n == 1 else 3e7)
            print(name, n, f'{r:.1f}', *[f"{(q.solve(m, n, model=k)['R'] / r - 1) * 100:.2f}" for k in ('fj', 'fjs')])

def delay():
    print('delay, N = 30: tau, R_mfe - R_mono by simulation, by M3, ms')
    for tau in (0, 2, 4, 5, 6, 7, 10, 20):
        p = cfg(A, tau)
        print(tau, f"{sim(p, 30, 'mfe') - sim(p, 30, 'mono'):.2f}",
              f"{q.solve(q.load(p, 'mfe', SC), 30)['R'] - q.solve(q.load(p, 'mono', SC), 30)['R']:.2f}")

def bound():
    print('largest utilisation of the bottleneck for N <= 400: cfg variant U')
    for name, src in (('A', A), ('B', B)):
        m = q.load(src, demand_scale=SC); D = q.station_demands(m)
        d = max(D[k] / m['servers'][k] for k in D)
        for v, kw in (('M2', dict(model='fj')), ('M2+w', dict(model='fjs', corr={'w'})),
                      ('M2+s', dict(model='fjs', corr={'s'})), ('M3', dict(model='fjs'))):
            print(name, v, f"{max(x for x, _ in q.solve(m, 400, **kw)['series'].values()) * d / 1000:.4f}")

def first_visits():
    print('test network: servers, first-visit means, wait of the third request by (13) and by simulation, ms;'
          ' error of R (M3), %, and U (M3) for N = 1, 5, 10, 20, 40')
    for c in (1, 2):
        for ds in ((10, 10, 10), (20, 5, 5), (5, 5, 20)):
            C = {'think_time_ms': 200, 'client_rtt_ms': 5, 'stations': {'edge': {'servers': c}, 'svc': {'servers': 4}},
                 'architectures': {'mfe': {'sequential': [{'name': 'a', 'chain': [['svc', 2]]}], 'parallel': [
                     {'name': str(i), 'requests': [{'name': 'r', 'chain': [['edge', d]]}, {'name': 'x', 'chain': [['svc', 10]]}]}
                     for i, d in enumerate(ds)]}}}
            p = os.path.join(TMP, 'test.json'); json.dump(C, open(p, 'w')); m = q.load(p)
            w = s.simulate(p, 1, T=3e7, warm=1e5, seed=1)['Eb'][2] - ds[2] - 20
            out = []
            for n in (1, 5, 10, 20, 40):
                z = q.solve(m, n); r = s.simulate(p, n, T=1e7, warm=1e5, seed=2)['R']
                out.append(f"{(z['R'] / r - 1) * 100:.1f}/{z['X'] * sum(ds) / c / 1000:.3f}")
            print(c, ds, f'{ds[2] / c * max(0, 2 - c + 1):.1f} {w:.1f}', *out)

if __name__ == '__main__':
    branches(); bound(); first_visits(); mono(); delay()
