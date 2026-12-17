"""Fork-join approximations of the closest analogues, implemented on the same closed network and with
the same treatment of multi-server stations (Seidmann) as M1-M3, for a like-for-like comparison:

  HT  - Heidelberger & Trivedi (IEEE TC, 1983): every parallel task is a separate closed class with
        the same population N; the join is replaced by delays (primary class: E[D0]; task i:
        E[D0] - E[R_i] plus the time the primary class spends outside the fork-join);
        E[D0] = E[max] of independent exponential task times (inclusion-exclusion).
  MMT - Dobre, Niu & Casale (ICPE'24 Companion): the fork is replaced by a router (1/F to each path),
        an auxiliary open class with rate (F-1)X carries the remaining tasks, the join is replaced by a
        delay E[max] - mean_p R_p (homogeneous approximation); path response times merge the closed and
        open classes; E[max] as in HT.

The multi-class (HT) and mixed (MMT) networks are solved by the Linearizer approximate MVA
(Chandy & Neuse, 1982) - the default inner solver of the LINE implementation of both methods -
inside the outer fixed point on the synchronisation delays. Times in ms; solve_* return X in pages/s.
"""
from itertools import combinations
import numpy as np


def emax_exp(means):
    """E[max] of independent exponential variables with the given means (inclusion-exclusion)."""
    rates = [1.0 / m for m in means if m > 0]
    tot = 0.0
    for k in range(1, len(rates) + 1):
        for sub in combinations(rates, k):
            tot += (-1) ** (k + 1) / sum(sub)
    return tot


def _core(n, Dq, Dd, Zc, Dcorr, Uo, Q0, tol=1e-10, it_max=20000):
    """Linearizer core: closed classes with populations n (C), queueing-part demands Dq (C x K),
    delay parts Dd (C x K), pure delays Zc (C), correction Dcorr (K x C x C), open utilisation Uo (K).
    Returns Q (K x C, queueing-part populations), X (C), R (C x K residence times)."""
    C, K = Dq.shape
    Q = Q0.copy()
    X = np.zeros(C)
    Aall = np.zeros((C, K))
    for _ in range(it_max):
        R = np.zeros((C, K))
        for c in range(C):
            if n[c] <= 0:
                continue
            nm = n.copy(); nm[c] -= 1
            frac = np.where(n > 0, Q / np.maximum(n, 1e-300), 0.0)          # K x C
            A = (nm[None, :] * (frac + Dcorr[:, :, c])).sum(axis=1)         # seen queue, K
            Aall[c] = np.maximum(A, 0)
            R[c] = Dd[c] + Dq[c] * (1 + Aall[c]) / (1 - Uo)
        Xn = np.where(n > 0, n / (Zc + R.sum(axis=1)), 0.0)
        Qn = (Xn[:, None] * (R - Dd)).T
        if np.max(np.abs(Qn - Q)) < tol:
            return Qn, Xn, R, Aall
        Q, X = Qn, Xn
    return Q, X, R, Aall


def linearizer(n, Dq, Dd, Zc, Uo=None, Q0=None):
    n = np.asarray(n, float)
    C, K = Dq.shape
    Uo = np.zeros(K) if Uo is None else Uo
    Q0 = np.tile(n / K, (K, 1)) if Q0 is None else Q0
    Dcorr = np.zeros((K, C, C))
    for _ in range(3):
        Q, X, R, _ = _core(n, Dq, Dd, Zc, Dcorr, Uo, Q0)
        newD = np.zeros_like(Dcorr)
        for c in range(C):
            if n[c] <= 0:
                continue
            nm = n.copy(); nm[c] -= 1
            Qm, _, _, _ = _core(nm, Dq, Dd, Zc, Dcorr, Uo, Q)
            fm = np.where(nm > 0, Qm / np.maximum(nm, 1e-300), 0.0)
            f = np.where(n > 0, Q / np.maximum(n, 1e-300), 0.0)
            newD[:, :, c] = fm - f
        Dcorr = newD
        Q0 = Q
    return _core(n, Dq, Dd, Zc, Dcorr, Uo, Q0)


def _demands(m, visits_per_class, weights=None):
    S = m['servers']; st = list(S); idx = {s: i for i, s in enumerate(st)}
    C = len(visits_per_class)
    Dq = np.zeros((C, len(st))); Dd = np.zeros((C, len(st)))
    for c, visits in enumerate(visits_per_class):
        w = 1.0 if weights is None else weights[c]
        for s, d in visits:
            Dq[c, idx[s]] += w * d / S[s]
            Dd[c, idx[s]] += w * d * (S[s] - 1) / S[s]
    return Dq, Dd


def solve_ht(m, N, tol=1e-8, it_max=500, emax='exp'):
    """emax: 'exp' - as published (exponential task times); 'ph' - shifted hypoexponential (as M2/M3)."""
    from qnmodel import _hypo_max_mean
    S = m['servers']; idx = {s_: i for i, s_ in enumerate(S)}
    tau, Z = m['rtt'], m['Z']
    K = len(m['br'])
    cls = [m['seq']] + m['br']
    h = [m['seq_http']] + m['br_http']
    Dq, Dd = _demands(m, cls)
    n = np.full(K + 1, float(N))
    D0, Rc = 0.0, None
    Q = None
    for it in range(it_max):
        Rseq_guess = h[0] * tau if Rc is None else Rc[0]
        Zc = np.array([Z + h[0] * tau + D0] +
                      [h[b] * tau + (D0 - (Rc[b] if Rc is not None else 0.0)) + Z + Rseq_guess for b in range(1, K + 1)])
        Zc = np.maximum(Zc, 0.0)
        Q, X, R, A = linearizer(n, Dq, Dd, Zc, Q0=Q)
        Rc_new = [h[c] * tau + R[c].sum() for c in range(K + 1)]
        if emax == 'ph':
            br = [(h[c] * tau, [d * (S[s_] - 1) / S[s_] + d / S[s_] * (1 + A[c, idx[s_]]) for s_, d in cls[c]])
                  for c in range(1, K + 1)]
            D0_new = _hypo_max_mean(br)[0]
        else:
            D0_new = emax_exp(Rc_new[1:])
        done = Rc is not None and abs(D0_new - D0) < tol and max(abs(a - b) for a, b in zip(Rc_new, Rc)) < tol
        if Rc is None:
            Rc, D0 = Rc_new, D0_new
        else:                       # damped update of the synchronisation delays (outer fixed point)
            Rc = [0.5 * a + 0.5 * b for a, b in zip(Rc, Rc_new)]
            D0 = 0.5 * D0 + 0.5 * D0_new
        if done:
            break
    Rtot = Rc[0] + D0
    return dict(N=N, X=N / (Z + Rtot) * 1000, R=Rtot, fork=D0, branch_means=Rc[1:], iterations=it + 1)


def solve_mmt(m, N, tol=1e-8, it_max=2000, emax='exp'):
    from qnmodel import _hypo_max_mean
    tau, Z = m['rtt'], m['Z']
    S = m['servers']; st = list(S); idx = {s: i for i, s in enumerate(st)}
    F = len(m['br'])
    # closed class: sequential part + each path with probability 1/F
    vis_closed = m['seq'] + [(s, d / F) for b in m['br'] for s, d in b]
    Dq, Dd = _demands(m, [vis_closed])
    # open class (per unit rate): each path with probability 1/F
    dq_open = np.zeros(len(st)); dd_open = np.zeros(len(st))
    for b in m['br']:
        for s, d in b:
            dq_open[idx[s]] += d / S[s] / F
            dd_open[idx[s]] += d * (S[s] - 1) / S[s] / F
    X, Dsync, Q = 0.0, 0.0, None
    path_http = sum(m['br_http']) / F
    for it in range(it_max):
        lam = (F - 1) * X
        Uo = np.minimum(lam * dq_open, 0.999)
        Zc = np.array([Z + m['seq_http'] * tau + path_http * tau + Dsync])
        Q, Xc, R, _ = linearizer(np.array([float(N)]), Dq, Dd, Zc, Uo=Uo, Q0=Q)
        Xn = Xc[0]
        Qc = Q[:, 0]
        # per-visit residence times of the two classes (Seidmann + mixed MVA)
        def r_closed(s, d):
            k = idx[s]
            seen = Qc[k] * (N - 1) / N
            return d * (S[s] - 1) / S[s] + d / S[s] * (1 + seen) / (1 - Uo[k])
        def r_open(s, d):
            k = idx[s]
            return d * (S[s] - 1) / S[s] + d / S[s] * (1 + Qc[k]) / (1 - Uo[k])
        Rp = [hb * tau + sum((1 / F) * r_closed(s, d) + ((F - 1) / F) * r_open(s, d) for s, d in b)
              for hb, b in zip(m['br_http'], m['br'])]
        if emax == 'ph':
            Emax = _hypo_max_mean([(hb * tau, [(1 / F) * r_closed(s, d) + ((F - 1) / F) * r_open(s, d) for s, d in b])
                                   for hb, b in zip(m['br_http'], m['br'])])[0]
        else:
            Emax = emax_exp(Rp)
        Dsync_new = Emax - np.mean(Rp)
        done = abs(Xn - X) < tol * 1e-3 and abs(Dsync_new - Dsync) < tol
        # damped update of the router throughput (average of the previous and new values, Algorithm 1)
        X, Dsync = (Xn if it == 0 else 0.5 * X + 0.5 * Xn), Dsync_new
        if done:
            break
    T_seq = m['seq_http'] * tau + sum(
        d * (S[s] - 1) / S[s] + d / S[s] * (1 + Qc[idx[s]] * (N - 1) / N) / (1 - Uo[idx[s]]) for s, d in m['seq'])
    Rtot = N / X - Z
    return dict(N=N, X=X * 1000, R=Rtot, fork=Emax, T_seq=T_seq, branch_means=Rp, iterations=it + 1)
