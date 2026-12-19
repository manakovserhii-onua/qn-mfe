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


# ---------------------------------------------------------------------------------------------
# N2b: non-exponential service times (squared coefficient of variation cs2 of every station).
# cs2 = 1 for all stations reproduces the N2 method exactly (same code path for E[max]).
KMAX = 20          # largest Erlang order of the two-moment fit; smaller cs2 -> shifted Erlang-KMAX


def ph_fit(d, cs2):
    """Two-moment phase-type fit of a nonnegative time with mean d and squared coefficient of
    variation cs2. Returns (shift, alpha, T): constant shift plus PH(alpha, T) (alpha may be empty).
      cs2 = 0                 -> constant d;
      0 < cs2 < 1/KMAX        -> shift d(1 - sqrt(KMAX cs2)) + Erlang(KMAX);
      1/KMAX <= cs2 < 1       -> mixture of Erlang(k-1) and Erlang(k) with a common rate (Tijms);
      cs2 = 1                 -> exponential;
      cs2 > 1                 -> two-phase hyperexponential with balanced means."""
    if d <= 1e-12:
        return 0.0, np.zeros(0), np.zeros((0, 0))
    if cs2 <= 1e-12:
        return d, np.zeros(0), np.zeros((0, 0))
    if abs(cs2 - 1.0) < 1e-12:
        return 0.0, np.array([1.0]), np.array([[-1.0 / d]])
    if cs2 > 1.0:
        p1 = 0.5 * (1.0 + np.sqrt((cs2 - 1.0) / (cs2 + 1.0)))
        return 0.0, np.array([p1, 1.0 - p1]), np.diag([-2.0 * p1 / d, -2.0 * (1.0 - p1) / d])
    if cs2 < 1.0 / KMAX:
        k = KMAX; delta = d * (1.0 - np.sqrt(k * cs2)); mu = k / (d - delta)
        alpha = np.zeros(k); alpha[0] = 1.0
        return delta, alpha, np.diag([-mu] * k) + np.diag([mu] * (k - 1), 1)
    k = int(np.ceil(1.0 / cs2 - 1e-12))
    if k <= 1:
        return 0.0, np.array([1.0]), np.array([[-1.0 / d]])
    p = (k * cs2 - np.sqrt(k * (1.0 + cs2) - k * k * cs2)) / (1.0 + cs2)
    mu = (k - p) / d
    alpha = np.zeros(k); alpha[0] = 1.0 - p; alpha[1] += p      # p: Erlang(k-1), 1-p: Erlang(k)
    return 0.0, alpha, np.diag([-mu] * k) + np.diag([mu] * (k - 1), 1)


def _ph_compose(blocks):
    """Sum of independent (possibly defective) PH blocks [(alpha_i, T_i)] -> one PH (alpha, T).
    A defect 1 - sum(alpha_i) is the probability that block i is skipped (atom at zero)."""
    blocks = [(a, T) for a, T in blocks if len(a)]
    if not blocks:
        return np.zeros(0), np.zeros((0, 0))
    sizes = [len(a) for a, _ in blocks]; off = np.cumsum([0] + sizes); n = off[-1]
    E = [None] * len(blocks)                     # entry vector from block i onwards
    nxt = np.zeros(n)
    for i in range(len(blocks) - 1, -1, -1):
        a = blocks[i][0]
        e = np.zeros(n); e[off[i]:off[i + 1]] = a; e += (1.0 - a.sum()) * nxt
        E[i] = e; nxt = e
    T = np.zeros((n, n))
    for i, (a, Ti) in enumerate(blocks):
        T[off[i]:off[i + 1], off[i]:off[i + 1]] = Ti
        if i + 1 < len(blocks):
            t = -Ti.sum(axis=1)
            T[off[i]:off[i + 1], :] += np.outer(t, E[i + 1])
    return E[0], T


def _ph_max_mean(branches, m_seg=100, tol=1e-14):
    """E[max_b (c_b + PH_b)] for independent branches [(c_b, alpha_b, T_b)], PH_b possibly defective.
    Before the latest shift c_max some branch has not started, so 1 - prod F = 1 there; after it the
    survival of every branch, alpha_b exp(T_b tau) 1, is stepped exactly by exp(T_b h) and the integral
    of 1 - prod F is taken by Simpson's rule on segments of 2*m_seg steps whose step doubles
    (capped by a tenth of the largest phase mean) until all survivals are below tol."""
    if not branches:
        return 0.0, []
    cmax = max(c for c, _, _ in branches)
    means = [c + (float(-a @ np.linalg.solve(T, np.ones(len(a)))) if len(a) else 0.0) for c, a, T in branches]
    st = []
    for c, a, T in branches:
        if len(a) == 0:
            continue
        v = a @ expm(T * (cmax - c)) if cmax > c else a.copy()
        st.append((v, T))
    if not st:
        return cmax, means
    rates = np.concatenate([-np.diag(T) for _, T in st])
    h = 0.05 / rates.max(); hcap = 0.1 / rates.min()
    def g(vs):
        surv = np.array([max(0.0, float(v.sum())) for v in vs])
        if surv.max() >= 1.0:
            return 1.0, surv.max()
        return -np.expm1(np.sum(np.log1p(-surv))), surv.max()
    vs = [v for v, _ in st]; total = cmax
    g0, smax = g(vs)
    while smax > tol:
        Es = [expm(T * h) for _, T in st]
        vals = [g0]
        for _ in range(2 * m_seg):
            vs = [v @ Eh for v, Eh in zip(vs, Es)]
            gv, smax = g(vs); vals.append(gv)
        w = np.ones(2 * m_seg + 1); w[1:-1:2] = 4; w[2:-1:2] = 2
        total += h / 3 * float(np.dot(w, vals))
        g0 = vals[-1]; h = min(2 * h, hcap)
    return total, means


def first_departure_mean(d, cs2, c):
    """E[min of c i.i.d. service times] (mean d, SCV cs2): the wait of the first request that finds
    all c servers just occupied by simultaneous siblings. Exponential: d/c; constant: d."""
    if c == 1:
        return d
    delta, a, T = ph_fit(d, cs2)
    if len(a) == 0:
        return delta
    f = lambda t: float(a @ expm(T * t) @ np.ones(len(a))) ** c
    return delta + quad(f, 0, np.inf, limit=200)[0]


def visit_blocks(d, r, cs2, sched):
    """Residence time of one visit (mean r, service mean d) as (shift, [PH blocks]).
    FCFS: R = S + W, S - service (two-moment fit), W - waiting: zero with probability 1 - pi,
          exponential with mean theta with probability pi, where s_res = d (1 + cs2) / 2,
          pi = w / (w + s_res), theta = w + s_res, w = r - d.  For cs2 = 1, R ~ Exp(r) exactly;
          for M/G/1 with the Pollaczek-Khinchine w, pi equals the utilisation.
    PS:   R = (r / d) S (the conditional mean residence of a job of size x is proportional to x)."""
    if abs(cs2 - 1.0) < 1e-12:
        return 0.0, [(np.array([1.0]), np.array([[-1.0 / r]]))]
    if sched == 'ps':
        delta, a, T = ph_fit(d, cs2)
        k = r / d
        return delta * k, [(a, T / k)]
    delta, a, T = ph_fit(d, cs2)
    out = [(a, T)]
    w = r - d
    if w > 1e-12:
        s_res = d * (1.0 + cs2) / 2.0
        pi = w / (w + s_res); th = w + s_res
        out.append((np.array([pi]), np.array([[-1.0 / th]])))
    return delta, out


def solve(m, N, model='fjs', corr=None, sib_part='queue', sib_step='explicit', sib_excl='none', phases='one', trace=None, w_mode='order', disc='ps', cs2=None, sched=None, cs2_parts=None, xbound='auto', bound_demands=None):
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
    sib_step 'explicit': sibling occupancy from the M2 solution of the same step, no iteration.
    cs2 (N2b): {station: squared coefficient of variation of the service time}, default 1 (N2).
    sched (N2b): {station: 'fcfs' | 'ps'}, default 'fcfs'. FCFS stations get the residual-service
    correction of the waiting time (Reiser), applied to Seidmann's single-server queueing part;
    PS stations do not (insensitivity). Branch times use visit_blocks(); with cs2 = 1 everywhere the
    E[max] code path and every number coincide with the N2 method.
    cs2_parts (ablation): subset of {'mva', 'emax'} - residual correction of the waiting time and/or
    the phase-type branch representation; default both.
    xbound (N2b): 'auto' (default) - 'out' when the residual correction is active (some FCFS station
    with cs2 != 1), otherwise None, so that cs2 = 1 keeps the N2 numbers exactly; None - no bound; 'out' - the reported X(n) is limited by the asymptotic bound
    1/max_k(D_k/c_k) (and R(n) = n/X - Z); 'rec' - the limited X is also used in the recursion
    (queue lengths of step n). The residual correction can otherwise push X above the bound near
    the knee; with exponential service MVA respects it and the bound is never active.
    bound_demands (N2b): {station: demand per page} for the bound instead of the model demands, e.g. the
    whole CPU time of a container under a CPU quota (helper threads included), while the residence
    times use the main-thread service demand."""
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
    SCH = {k: 'fcfs' for k in stations}
    if sched: SCH.update(sched)
    parts = {'mva', 'emax'} if cs2_parts is None else set(cs2_parts)
    gen = any(abs(C2[k] - 1.0) > 1e-12 for k in stations) and 'emax' in parts
    # residual correction term (1 - cs2)/2 for FCFS stations, 0 for PS and exponential stations
    RC = {k: ((1.0 - C2[k]) / 2.0 if SCH[k] == 'fcfs' and 'mva' in parts else 0.0) for k in stations}
    Qq = {k: 0.0 for k in stations}       # queueing-part population (Seidmann)
    Wq = {k: 0.0 for k in stations}       # queueing-part work sum_u d_u Q~_u (FCFS)
    Uq = {k: 0.0 for k in stations}       # per-server utilisation at n-1 (residual correction)
    Vq = {k: 0.0 for k in stations}       # sum_u U_u d_u at n-1 (residual correction, disc='fcfs')
    sumd2 = {k: 0.0 for k in stations}
    for s_, d_ in allv:
        sumd2[s_] += d_ * d_
    if xbound == 'auto':
        xbound = 'out' if any(RC[k] != 0.0 for k in stations) else None
    DB = dict(D)
    if bound_demands: DB.update(bound_demands)
    Xb = min(S[k] / DB[k] for k in stations if DB[k] > 0) if xbound else np.inf
    hist = []
    for n in range(1, N + 1):
        def resid(s, d, extra=0.0):
            c = S[s]
            if disc == 'fcfs':
                return d + (Wq[s] + extra - RC[s] * Vq[s]) / c
            return d + (d / c) * (Qq[s] + extra - RC[s] * Uq[s])
        if model == 'seq':
            r = [resid(s, d) for s, d in allv]
            R = sum(r) + rtt * (m['seq_http'] + sum(m['br_http']))
            X = n / (Z + R)
            Xrep, Rrep = X, R
            if X > Xb:
                Xrep = Xb; Rrep = n / Xb - Z
                if xbound == 'rec':
                    X = Xb
            newQ = {k: 0.0 for k in stations}
            for (s, d), rv in zip(allv, r):
                newQ[s] += X * (rv - d * (S[s] - 1) / S[s])
            Qq = newQ
            Uq = {k: X * D[k] / S[k] for k in stations}
            Vq = {k: X * sumd2[k] / S[k] for k in stations}
            Wq = {k: 0.0 for k in stations}
            for (s, d), rv in zip(allv, r):
                Wq[s] += d * X * (rv - d * (S[s] - 1) / S[s])
            hist.append(dict(n=n, X=Xrep, R=Rrep))
            continue
        r_seq = [resid(s, d) for s, d in m['seq']]
        T_seq = sum(r_seq) + rtt * m['seq_http']
        def branch_pass(prev, prevF):
            allexp = True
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
                                    md = max(0, j - S[s] + 1)
                                    if md and gen and abs(C2[s] - 1.0) > 1e-12:
                                        # c = 1: j services, exact for any distribution; c > 1: md
                                        # first departures (exact for md = 1)
                                        extra_w = (d * md if S[s] == 1 else md * first_departure_mean(d, C2[s], S[s]))
                                    else:
                                        extra_w = (d / S[s]) * md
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
            elif gen:
                branches = []; allexp = True
                for h, b, rb in zip(m['br_http'], m['br'], r_br):
                    c0 = rtt * h; blks = []
                    for (s_, d_), rv in zip(b, rb):
                        sh, bl = visit_blocks(d_, rv, C2[s_], SCH[s_])
                        c0 += sh; blks += bl
                    allexp &= all(len(a_) == 1 and a_[0] == 1.0 for a_, _ in blks)
                    branches.append((c0, blks))
                if allexp:       # only stations with cs2 = 1 on the branches: N2 representation
                    branches = [(c0, [-1.0 / T_[0, 0] for _, T_ in bl]) for c0, bl in branches]
                else:
                    branches = [(c0,) + _ph_compose(bl) for c0, bl in branches]
            else:
                branches = [(rtt * h, rb) for h, rb in zip(m['br_http'], r_br)]
            if gen and not allexp:
                Emax, Eb = _ph_max_mean(branches)
            else:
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
        Xrep, Rrep = X, R
        if X > Xb:
            Xrep = Xb; Rrep = n / Xb - Z
            if xbound == 'rec':
                X = Xb
        newQ = {k: 0.0 for k in stations}
        for (s, d), rv in zip(m['seq'], r_seq):
            newQ[s] += X * (rv - d * (S[s] - 1) / S[s])
        for b, rb in zip(m['br'], r_br):
            for (s, d), rv in zip(b, rb):
                newQ[s] += X * (rv - d * (S[s] - 1) / S[s])
        Qq = newQ
        Uq = {k: X * D[k] / S[k] for k in stations}
        Vq = {k: X * sumd2[k] / S[k] for k in stations}
        Wq = {k: 0.0 for k in stations}
        for (s, d), rv in zip(m['seq'], r_seq):
            Wq[s] += d * X * (rv - d * (S[s] - 1) / S[s])
        for b, rb in zip(m['br'], r_br):
            for (s, d), rv in zip(b, rb):
                Wq[s] += d * X * (rv - d * (S[s] - 1) / S[s])
        hist.append(dict(n=n, X=Xrep, R=Rrep, T_seq=T_seq, Efork=Emax, Eb=Eb, br_res=br_res))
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
