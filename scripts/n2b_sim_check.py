"""N2b, controlled check without real processing: the closed fork-join network of N2 (configs A and B,
calibrated demands) with non-exponential service times of a given squared coefficient of variation cs2
(the same for all stations, FCFS), simulated by model/fjsim.c, against the N2 method (M3, exponential
assumption) and the extended method (M3 + cs2, with the asymptotic throughput bound) and its ablation
(without the bound / only the residual correction of MVA / only the phase-type branch representation).
Simulation: one long run per level (5e7 ms, 2e8 ms at N = 1), batch means, standard error <= 0.27 %.
Usage: python3 scripts/n2b_sim_check.py [sim|model|all]   (from the repository root)
Output: results/n2b/sim_cs2.csv (simulation), results/n2b/check_cs2.csv, results/n2b/check_cs2_mape.csv"""
import json, os, sys
from multiprocessing import Pool
import pandas as pd
sys.path.insert(0, 'model')
import fjsim, qnmodel as qm
OUT = 'results/n2b'; os.makedirs(OUT, exist_ok=True)
CFG = {'A': 'config/system.json', 'B': 'config/system_B_scaled.json'}
SCALE = json.load(open('results/calibration.json'))['scale']
NS = (1, 10, 30, 50, 70, 90, 110, 140)
CASES = [(c, 0) for c in (0.0, 0.25, 0.5, 2.0)] + [(0.25, 1), (0.25, 2)]   # (cs2, family)


def run(job):
    tag, cs, fam, N = job
    st = json.load(open(CFG[tag]))['stations']
    T = 2e8 if N == 1 else 5e7
    r = fjsim.simulate(CFG[tag], N, T=T, warm=1e6, seed=21, demand_scale=SCALE, nbatch=50,
                       cs2={k: cs for k in st}, family=fam)
    return dict(cfg=tag, cs2=cs, family=fam, N=N, X=r['X'], R=r['R'], R_se=r['R_se'], Efork=r['Efork'], pages=r['pages'])


def sim():
    jobs = [(t, c, f, N) for t in CFG for c, f in CASES for N in NS]
    with Pool(2) as p:
        rows = p.map(run, jobs)
    pd.DataFrame(rows).to_csv(f'{OUT}/sim_cs2.csv', index=False)


VARIANTS = {'N2 (M3)': dict(), 'M3+cs2': dict(cs2=True),
            'M3+cs2 no bound': dict(cs2=True, xbound=None),
            'M3+cs2 MVA only': dict(cs2=True, cs2_parts={'mva'}),
            'M3+cs2 E[max] only': dict(cs2=True, cs2_parts={'emax'})}


def model():
    simr = pd.read_csv(f'{OUT}/sim_cs2.csv')
    rows = []
    for (tag, cs), g in simr.groupby(['cfg', 'cs2']):
        m = qm.load(CFG[tag], demand_scale=SCALE)
        for name, v in VARIANTS.items():
            kw = {}
            if v.get('cs2'):
                kw['cs2'] = {k: cs for k in m['servers']}
                if 'cs2_parts' in v: kw['cs2_parts'] = v['cs2_parts']
                if 'xbound' in v: kw['xbound'] = v['xbound']
            ser = qm.solve(m, max(NS), 'fjs', **kw)['series']
            for r in g.itertuples():
                rows.append(dict(cfg=tag, cs2=cs, family=r.family, N=r.N, method=name, R_model=ser[r.N][1], X_model=ser[r.N][0],
                                 R_sim=r.R, X_sim=r.X, eR=abs(ser[r.N][1] - r.R) / r.R * 100,
                                 sR=(ser[r.N][1] - r.R) / r.R * 100, eX=abs(ser[r.N][0] - r.X) / r.X * 100))
    d = pd.DataFrame(rows); d.to_csv(f'{OUT}/check_cs2.csv', index=False)
    s = d.groupby(['cfg', 'cs2', 'family', 'method']).agg(MAPE_R=('eR', 'mean'), max_R=('eR', 'max'),
                                                          MAPE_X=('eX', 'mean')).round(2).reset_index()
    s.to_csv(f'{OUT}/check_cs2_mape.csv', index=False)
    pd.set_option('display.width', 200); pd.set_option('display.max_rows', 200)
    print(s.pivot_table(index=['cfg', 'cs2', 'family'], columns='method', values='MAPE_R'))


if __name__ == '__main__':
    what = sys.argv[1] if len(sys.argv) > 1 else 'all'
    if what in ('sim', 'all'): sim()
    if what in ('model', 'all'): model()
