# PROTOTYPE (19.12.2026) for article N2b, SUPERSEDED by model/qnmodel.py (solve(..., cs2=, sched=)), see results/n2b: model/qnmodel.py extended with the squared coefficient
# of variation of service times cs2 per station (default 1 = the N2 method).
# - branch phases (phases="gen"): service of a visit = Erlang-k with k = round(1/cs2) (constant if cs2 = 0),
#   waiting part stays exponential;
# - MVA waiting: the request in service contributes d(1+cs2)/2 instead of d (residual service time).
# Not reviewed, not part of N2. Test: python3 standc/analysis/try_cs2.py (from the repository root).
"""Analytical closed queueing-network models of a micro-frontend page load.

One analytical model (closed QN with a fork-join page graph) solved by three variants
of mean value analysis (ablation):
  M1  'seq'  - classic MVA, the page is treated as a sequence of all its requests
               (approximate for multi-server stations because of Seidmann's approximation);
  M2  'fj'   - MVA + fork-join: page time = sequential part + E[max of branch times];
  M3  'fjs'  - M2 + correction for sibling sub-requests of the same page that meet
               in a shared station: w - simultaneous first visits (FCFS in the order the
               requests are sent: the j-th of them waits for max(0, j - c + 1) departures);
               s - time-overlap of siblings later in the branches (fixed point at the current
               population; contraction condition in scripts/convergence.py).
Multi-server stations use Seidmann's approximation (queueing part d/c,
delay part d(c-1)/c). Branch time distribution: constant client delay plus a sum
of exponential residence times (hypoexponential, phase-type representation);
E[max] by adaptive quadrature. Using the population n-1 state (arrival theorem) is an
approximation here, because fork-join networks are not product-form.
"""
import json
import numpy as np
from scipy.integrate import quad
from scipy.linalg import expm


def load(cfg_path, arch='mfe', demand_scale=None):
    cfg = json.load(open(cfg_path))
    A = cfg['architectures'][arch]
    st = {k: v['servers'] for k, v in cfg['stations'].items()}
    sc = demand_scale or {}

    def visits(reqs):
        out = []
        for r in reqs:
            for s, d in r['chain']:
                out.append((s, d * sc.get(s, 1.0)))
        return out
    seq = visits(A['sequential'])
    seq_http = len(A['sequential'])
    br = [visits(b['requests']) for b in A.get('parallel', [])]
    br_http = [len(b['requests']) for b in A.get('parallel', [])]
    return dict(cfg=cfg, servers=st, Z=cfg['think_time_ms'], rtt=cfg['client_rtt_ms'],
                seq=seq, seq_http=seq_http, br=br, br_http=br_http)


def station_demands(m):
    D = {k: 0.0 for k in m['servers']}
    for s, d in m['seq'] + [v for b in m['br'] for v in b]:
        D[s] += d
    return D


def _branch_cdf(c, ms):
    """CDF of a branch time: constant delay c plus a sum of exponential stages with means ms.
    Phase-type (hypoexponential) representation with a bidiagonal generator S and initial
    vector alpha = (1, 0, ..., 0): F(t) = 1 - alpha exp(S (t - c)) 1 for t >= c.
    Equal stage rates are handled exactly (no partial fractions)."""
    lam = [1.0 / mu for mu in ms if mu > 1e-12]
    if not lam:
        return lambda t: 1.0 if t >= c else 0.0
    S = np.diag([-l for l in lam]) + np.diag(lam[:-1], 1)
    return lambda t: 0.0 if t < c else 1.0 - float(expm(S * (t - c))[0].sum())


def _hypo_max_mean(branches, eps=1e-9):
    """E[max_b (c_b + sum_i Exp(mean_i))] for independent branches.
    Exact branch CDFs (phase-type) and adaptive quadrature of the survival function of the
    maximum, int_0^inf (1 - prod_b F_b(t)) dt. Returns (E[max], list of branch means).
    Note: an earlier version discretised the exponential densities on a 0.2 ms grid; its
    left-Riemann probability masses summed to more than one, which overstated the branch CDFs
    and underestimated E[max] (by about 10 ms for the calibrated configuration A)."""
    if not branches:
        return 0.0, []
    Fs = [_branch_cdf(c, ms) for c, ms in branches]
    g = lambda t: 1.0 - float(np.prod([F(t) for F in Fs]))
    cs = sorted({c for c, _ in branches})
    pts = cs + [cs[-1] + 4 * max(sum(ms) for _, ms in branches) + 1.0]
    total = cs[0]                                   # 1 - prod F = 1 before the earliest delay
    for a, b in zip(pts[:-1], pts[1:]):
        if b > a:
            total += quad(g, a, b, epsabs=eps, epsrel=1e-10, limit=200)[0]
    total += quad(g, pts[-1], np.inf, epsabs=eps, epsrel=1e-10, limit=200)[0]
    return total, [c + sum(ms) for c, ms in branches]


def _first_visit_sibling_wait(m_arr, c, d):
    """Mean wait of one of m_arr simultaneous sibling arrivals at an idle c-server station."""
    return (d / c) * np.mean([max(0, j - c + 1) for j in range(m_arr)])


def solve(m, N, model='fjs', corr=None, sib_part='queue', sib_step='explicit', sib_excl='none', phases='one', trace=None, w_mode='order', disc='ps', cs2=None):
    """Returns dict with X (pages/s), R (ms), U and the series for population 1..N.
    Internally times are in ms and X in pages/ms. model: 'seq' (M1), 'fj' (M2), 'fjs' (M3).
    corr (ablation, M3 only): subset of {'w', 's'} - which sibling corrections to apply
    ('w' - simultaneous first visits, 's' - time-overlap of later visits); default both.
    sib_part: 'full' - siblings counted by their whole residence time in the station;
    'queue' - by the queueing part only (Seidmann), consistent with Q~.
    sib_step: 'lag' - sibling overlap from the step n-1 (s(0) = 0);
    'fp' - from the current step n (fixed-point iteration, active already at n = 1).
    w_mode: 'order' - FCFS, simultaneous first requests arrive in the branch order (as on the
    testbed and in the simulators); 'mean' - wait averaged over the arrival positions
    (random order of simultaneous arrivals). sib_excl, phases: options of the sensitivity study
    (excluding first visits from s; residence time as service + waiting phases).
    trace: list to collect (n, |change of E[max]|) of the fixed-point iterations.
    disc: 'ps' - waiting d/c * Q~ (Seidmann form of MVA); 'fcfs' - waiting (1/c) * sum_u d_u Q~_u
    (work of the requests found in the queueing part, O. Ye. Chepurna's variant (2')).
    sib_step 'explicit': sibling occupancy from the M2 solution of the same step, no iteration."""
    corr = {'w', 's'} if corr is None else set(corr)
    S = m['servers']; Z = m['Z']; rtt = m['rtt']
    stations = list(S)
    allv = m['seq'] + [v for b in m['br'] for v in b]
    D = station_demands(m)
    # stations that receive the first request of more than one branch simultaneously
    first = {}
    for b in m['br']:
        if b:
            first.setdefault(b[0][0], []).append(b[0][1])
    C2 = {k: 1.0 for k in stations}
    if cs2: C2.update(cs2)
    Uq = {k: 0.0 for k in stations}       # utilisation at n-1 (for the residual service correction)
    Qq = {k: 0.0 for k in stations}       # queueing-part population (Seidmann)
    Wq = {k: 0.0 for k in stations}       # queueing-part work sum_u d_u Q~_u (FCFS)
    hist = []
    for n in range(1, N + 1):
        def resid(s, d, extra=0.0):
            c = S[s]
            if disc == 'fcfs':
                return d + (Wq[s] + extra) / c
            return d + (d / c) * max(0.0, Qq[s] + extra - Uq[s] * (1 - C2[s]) / 2)
        if model == 'seq':
            r = [resid(s, d) for s, d in allv]
            R = sum(r) + rtt * (m['seq_http'] + sum(m['br_http']))
            X = n / (Z + R)
            newQ = {k: 0.0 for k in stations}
            for (s, d), rv in zip(allv, r):
                newQ[s] += X * (rv - d * (S[s] - 1) / S[s])
            Qq = newQ
            Wq = {k: 0.0 for k in stations}
            for (s, d), rv in zip(allv, r):
                Wq[s] += d * X * (rv - d * (S[s] - 1) / S[s])
            hist.append(dict(n=n, X=X, R=R))
            continue
        r_seq = [resid(s, d) for s, d in m['seq']]
        T_seq = sum(r_seq) + rtt * m['seq_http']
        def branch_pass(prev, prevF):
            r_br = []
            for bi, b in enumerate(m['br']):
                rb = []
                for vi, (s, d) in enumerate(b):
                    extra_w = 0.0; extra_q = 0.0
                    if model == 'fjs':
                        if vi == 0 and len(first.get(s, [])) > 1:
                            if 'w' in corr:
                                if w_mode == 'order':
                                    # FCFS, simultaneous requests arrive in the fixed branch order:
                                    # the j-th of them (j = 0, 1, ...) waits for max(0, j - c + 1) departures
                                    j = [bb for bb, bbr in enumerate(m['br']) if bbr and bbr[0][0] == s].index(bi)
                                    extra_w = (d / S[s]) * max(0, j - S[s] + 1)
                                else:
                                    extra_w = _first_visit_sibling_wait(len(first[s]), S[s], d)
                        elif prev is not None and prevF and 's' in corr:
                            # expected number of siblings found at s (time-overlap estimate)
                            key = 1 if sib_part == 'queue' else 0
                            sib = sum(prev[bj].get(s, (0.0, 0.0))[key] for bj in range(len(m['br'])) if bj != bi)
                            extra_q = sib / prevF
                    rb.append(resid(s, d, extra_q) + extra_w)
                r_br.append(rb)
            if phases == 'two':
                # residence = service time Exp(d) + waiting time Exp(r - d) (FCFS: service is not
                # affected by the queue; only the waiting part is approximated by an exponential)
                branches = [(rtt * h, [x for (s_, d_), rv in zip(b, rb) for x in (d_, rv - d_)])
                            for h, b, rb in zip(m['br_http'], m['br'], r_br)]
            elif phases == 'gen':
                branches = []
                for h, b, rb in zip(m['br_http'], m['br'], r_br):
                    c0 = rtt * h; ms = []
                    for (s_, d_), rv in zip(b, rb):
                        k = C2[s_]
                        if k <= 1e-6: c0 += d_
                        else:
                            ne = max(1, int(round(1 / k))); ms += [d_ / ne] * ne
                        if rv - d_ > 1e-9: ms.append(rv - d_)
                    branches.append((c0, ms))
            else:
                branches = [(rtt * h, rb) for h, rb in zip(m['br_http'], r_br)]
            Emax, Eb = _hypo_max_mean(branches)
            br_res = []
            for b, rb in zip(m['br'], r_br):
                acc = {}
                for vi, ((s, d), rv) in enumerate(zip(b, rb)):
                    if sib_excl == 'first' and vi == 0 and len(first.get(s, [])) > 1:
                        continue                    # synchronised first visits are covered by w
                    if sib_excl == 'w' and vi == 0 and len(first.get(s, [])) > 1 and 'w' in corr:
                        rv = rv - _first_visit_sibling_wait(len(first[s]), S[s], d)
                    full, qq = acc.get(s, (0.0, 0.0))
                    wgt = d if disc == 'fcfs' else 1.0
                    acc[s] = (full + wgt * rv, qq + wgt * (rv - d * (S[s] - 1) / S[s]))
                br_res.append(acc)
            return r_br, Emax, Eb, br_res

        if sib_step == 'explicit' and model == 'fjs':
            saved = corr; corr = set()
            r0, E0, Eb0, br0 = branch_pass(None, None)
            corr = saved
            r_br, Emax, Eb, br_res = branch_pass(br0, E0)
        elif sib_step == 'fp' and model == 'fjs' and 's' in corr:
            # sibling overlap within the same page: fixed point at the current population
            prev, prevF = (hist[-1]['br_res'], hist[-1]['Efork']) if hist else (None, None)
            r_br, Emax, Eb, br_res = branch_pass(prev, prevF)
            for _ in range(100):
                r_new, E_new, Eb, br_res_new = branch_pass(br_res, Emax)
                done = abs(E_new - Emax) < 1e-7
                if trace is not None:
                    trace.append((n, abs(E_new - Emax)))
                r_br, Emax, br_res = r_new, E_new, br_res_new
                if done:
                    break
        else:
            # initial condition s(0) = 0: no sibling-overlap correction at n = 1
            prev, prevF = (hist[-1]['br_res'], hist[-1]['Efork']) if hist else (None, None)
            r_br, Emax, Eb, br_res = branch_pass(prev, prevF)
        R = T_seq + Emax
        X = n / (Z + R)
        newQ = {k: 0.0 for k in stations}
        for (s, d), rv in zip(m['seq'], r_seq):
            newQ[s] += X * (rv - d * (S[s] - 1) / S[s])
        for b, rb in zip(m['br'], r_br):
            for (s, d), rv in zip(b, rb):
                newQ[s] += X * (rv - d * (S[s] - 1) / S[s])
        Qq = newQ
        Uq = {k: X * D[k] / S[k] for k in stations}
        Wq = {k: 0.0 for k in stations}
        for (s, d), rv in zip(m['seq'], r_seq):
            Wq[s] += d * X * (rv - d * (S[s] - 1) / S[s])
        for b, rb in zip(m['br'], r_br):
            for (s, d), rv in zip(b, rb):
                Wq[s] += d * X * (rv - d * (S[s] - 1) / S[s])
        hist.append(dict(n=n, X=X, R=R, T_seq=T_seq, Efork=Emax, Eb=Eb, br_res=br_res))
    last = hist[-1]
    U = {k: last['X'] * D[k] / S[k] for k in stations}
    return dict(N=N, X=last['X'] * 1000, R=last['R'], U=U,
                branch_means=last.get('Eb'), fork=last.get('Efork'), seq=last.get('T_seq'),
                series={h['n']: (h['X'] * 1000, h['R']) for h in hist},
                detail={h['n']: dict(T_seq=h.get('T_seq'), Efork=h.get('Efork'), Eb=h.get('Eb')) for h in hist})


def bounds(m):
    D = station_demands(m); S = m['servers']
    Dmax = max(D[k] / S[k] for k in D)
    return dict(Xmax=1000 / Dmax, bottleneck=max(D, key=lambda k: D[k] / S[k]))


if __name__ == '__main__':
    import sys
    m = load(sys.argv[1] if len(sys.argv) > 1 else 'config/system.json')
    print(station_demands(m), bounds(m))
    for N in (1, 10, 40, 80, 120, 150):
        print(N, {k: round(solve(m, N, k)['R'], 1) for k in ('seq', 'fj', 'fjs')},
              {k: round(solve(m, N, k)['X'], 2) for k in ('seq', 'fj', 'fjs')})
