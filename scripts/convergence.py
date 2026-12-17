"""Convergence of the fixed-point iteration for the sibling-overlap correction s_{b,k} (method M3).
Sufficient condition (Banach contraction on the box 0 <= s <= K-1):
    q = (A_max + (K - 1) L) / T_low < 1,
A_max = max_{b,k} sum over later visits v of the other branches to the station k of d_v/c_k;
L     = sum over later visits of all branches to shared stations of d_v/c_k;
T_low = max_b (h_b tau + sum_{v in b} d_v) - a lower bound of E[max] (r_v >= d_v).
Also records the observed number of iterations and contraction ratios |dE_{i+1}| / |dE_i|.
Usage: python3 scripts/convergence.py  -> results/convergence.json"""
import json, sys
from collections import defaultdict
sys.path.insert(0, 'model')
import qnmodel as qm

cal = json.load(open('results/calibration.json'))['scale']
out = {}
for tag, path in (('A', 'config/system.json'), ('B', 'config/system_B_scaled.json')):
    m = qm.load(path, demand_scale=cal)
    S, K = m['servers'], len(m['br'])
    later = defaultdict(float)                       # (branch, station) -> sum d/c of its later visits
    for b, br in enumerate(m['br']):
        for vi, (s, d) in enumerate(br):
            if vi > 0:
                later[(b, s)] += d / S[s]
    shared = lambda b, k: any(bb != b and kk == k for (bb, kk) in later)
    A = max(sum(v for (bb, kk), v in later.items() if kk == k and bb != b) for (b, k) in later)
    L = sum(v for (b, k), v in later.items() if shared(b, k))
    T_low = max(m['rtt'] * h + sum(d for _, d in br) for h, br in zip(m['br_http'], m['br']))
    q = (A + (K - 1) * L) / T_low
    tr = []
    qm.solve(m, 140, 'fjs', trace=tr)
    per_n = defaultdict(list)
    for n, x in tr:
        per_n[n].append(x)
    ratios = [v[i + 1] / v[i] for v in per_n.values() for i in range(len(v) - 1) if v[i] > 1e-10 and v[i + 1] > 1e-10]
    its = [len(v) for v in per_n.values()]
    out[tag] = dict(K=K, A_max=A, L=L, T_low=T_low, q=q, iterations_min=min(its), iterations_max=max(its),
                    ratio_max=max(ratios), ratio_median=sorted(ratios)[len(ratios) // 2])
json.dump(out, open('results/convergence.json', 'w'), indent=1)
print(json.dumps(out, indent=1))
