"""Accuracy of the MVA variants on random fork-join networks relative to the discrete-event simulator fjsim.
Usage (from the root of qn-mfe):  python3 scripts/random_networks.py [networks=200] [runs=3] [output=results/random_networks.csv]
The run is resumable: networks already in the output file are skipped. Seeds are fixed, so results are reproducible.

Network i (generator random.Random(i)): 2-5 branches; client delay 5, 20, 50 or 100 ms; think time 2000 ms;
servers: shared edge 1-3, gateway 1-2, database 1-3, own service of a branch 1 (2/3 of cases) or 2;
mean service times, ms: first visit of a branch (edge, equal for all branches) 2-8, second visit (edge) 4-15,
gateway 2-8, own service 8-35, database 3-15; sequential part: edge 3-10, gateway 4, database 4. Service is exponential.
Load: 0.3, 0.7, 1.0 and 1.4 of N* = (Z + R_min) / D_max. Each simulation run lasts 6000 s after a 200 s warm-up."""
import os
os.environ['OMP_NUM_THREADS'] = os.environ['OPENBLAS_NUM_THREADS'] = '1'
import sys, csv, json, random, tempfile, time
from multiprocessing import Pool
from statistics import mean, stdev
sys.path.insert(0, os.path.join(os.getcwd(), 'model'))
import qnmodel as q, analogs as an, fjsim as s

LOADS = (0.3, 0.7, 1.0, 1.4)
VAR = {'M1': dict(model='seq'), 'M2': dict(model='fj'), 'M2+w': dict(model='fjs', corr={'w'}),
       'M2+s': dict(model='fjs', corr={'s'}), 'M3': dict(model='fjs')}
AN = {'H-T': lambda m, n: an.solve_ht(m, n, emax='exp'), 'MMT': lambda m, n: an.solve_mmt(m, n, emax='exp'),
      'MMT+PH': lambda m, n: an.solve_mmt(m, n, emax='ph')}
NAMES = list(VAR) + list(AN)
FIELDS = ['net', 'K', 'c_edge', 'c_gw', 'c_db', 'rtt', 'edge_bottleneck', 'load', 'N', 'R_sim', 'R_sim_sd'] + \
         ['R_' + k for k in NAMES] + ['U_M3']
TMP = tempfile.mkdtemp()

def network(i):
    r = random.Random(i)
    K = r.choice([2, 3, 4, 5]); ce = r.choice([1, 2, 3]); cg = r.choice([1, 2]); cd = r.choice([1, 2, 3])
    st = {'edge': {'servers': ce}, 'gw': {'servers': cg}, 'db': {'servers': cd}}
    first = r.uniform(2, 8); par = []
    for b in range(K):
        st[f's{b}'] = {'servers': r.choice([1, 1, 2])}
        par.append({'name': str(b), 'requests': [
            {'name': 'r', 'chain': [['edge', first]]},
            {'name': 'c', 'chain': [['edge', r.uniform(4, 15)]]},
            {'name': 'a', 'chain': [['gw', r.uniform(2, 8)], [f's{b}', r.uniform(8, 35)], ['db', r.uniform(3, 15)]]}]})
    cfg = {'think_time_ms': 2000, 'client_rtt_ms': r.choice([5, 20, 50, 100]), 'stations': st,
           'architectures': {'mfe': {'sequential': [{'name': 'sh', 'chain': [['edge', r.uniform(3, 10)]]},
                                                    {'name': 'p', 'chain': [['gw', 4], ['db', 4]]}], 'parallel': par}}}
    p = os.path.join(TMP, f'{i}.json'); json.dump(cfg, open(p, 'w'))
    return p, dict(net=i, K=K, c_edge=ce, c_gw=cg, c_db=cd, rtt=cfg['client_rtt_ms'])

def job(a):
    i, runs = a
    p, info = network(i); m = q.load(p); D = q.station_demands(m)
    per = {k: D[k] / m['servers'][k] for k in D}; dmax = max(per.values())
    info['edge_bottleneck'] = int(max(per, key=per.get) == 'edge')
    nstar = (m['Z'] + q.solve(m, 1, model='fj')['R']) / dmax
    ns = [max(1, round(nstar * f)) for f in LOADS]
    ser = {k: q.solve(m, max(ns), **v)['series'] for k, v in VAR.items()}
    out = []
    for f, n in zip(LOADS, ns):
        R = [s.simulate(p, n, T=6e6, warm=2e5, seed=1000 * (i + 1) + j)['R'] for j in range(runs)]
        row = dict(info, load=f, N=n, R_sim=round(mean(R), 4), R_sim_sd=round(stdev(R), 4) if runs > 1 else '')
        for k in VAR: row['R_' + k] = round(ser[k][n][1], 4)
        for k, fn in AN.items():
            try: row['R_' + k] = round(fn(m, n)['R'], 4)
            except Exception: row['R_' + k] = ''
        row['U_M3'] = round(ser['M3'][n][0] * dmax / 1000, 6)
        out.append(row)
    return out

if __name__ == '__main__':
    a = sys.argv[1:]; n = int(a[0]) if a else 200; runs = int(a[1]) if len(a) > 1 else 3
    path = a[2] if len(a) > 2 else 'results/random_networks.csv'
    done = {int(r['net']) for r in csv.DictReader(open(path))} if os.path.exists(path) else set()
    s._build(); new = not os.path.exists(path); t = time.time()
    with open(path, 'a', newline='') as fh, Pool() as pool:
        w = csv.DictWriter(fh, FIELDS)
        if new: w.writeheader()
        for c, rows in enumerate(pool.imap_unordered(job, [(i, runs) for i in range(n) if i not in done]), 1):
            w.writerows(rows); fh.flush()
            print(f'{c} networks, {time.time() - t:.0f} s', flush=True)
