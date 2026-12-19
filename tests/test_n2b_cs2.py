"""N2b: checks of the extension to non-exponential service times (cs2).
Usage: python3 -m pytest -q tests   (from the repository root)"""
import json, sys
import numpy as np
sys.path.insert(0, 'model')
import qnmodel as qm

SCALE = json.load(open('results/calibration.json'))['scale']


def _moments(d, cs2):
    delta, a, T = qm.ph_fit(d, cs2)
    if len(a) == 0:
        return delta, 0.0
    Ti = np.linalg.inv(-T); one = np.ones(len(a))
    m1 = a @ Ti @ one; m2 = 2 * a @ Ti @ Ti @ one
    M1 = delta + m1; M2 = delta ** 2 + 2 * delta * m1 + m2
    return M1, (M2 - M1 ** 2) / M1 ** 2


def test_ph_fit_two_moments():
    for cs2 in (0.0, 0.01, 0.05, 0.07, 0.2, 0.25, 0.4, 0.6, 0.99, 1.0, 1.5, 4.0):
        m, c = _moments(7.0, cs2)
        assert abs(m - 7.0) < 1e-9 and abs(c - cs2) < 1e-9


def test_nested_n2_bitwise():
    # cs2 = 1 for all stations: the extended method is the N2 method, number for number
    for cfg in ('config/system.json', 'config/system_B_scaled.json'):
        m = qm.load(cfg, demand_scale=SCALE)
        a = qm.solve(m, 140, 'fjs')
        b = qm.solve(m, 140, 'fjs', cs2={k: 1.0 for k in m['servers']},
                     sched={k: 'ps' for k in m['servers']})
        assert a['series'] == b['series']


def test_exponential_visit_is_exp_r():
    # FCFS visit with cs2 = 1: service Exp(d) + waiting (atom, Exp(r)) is exactly Exp(r)
    sh, bl = qm.visit_blocks(5.0, 17.0, 1.0, 'fcfs')
    assert sh == 0.0 and len(bl) == 1 and abs(bl[0][1][0, 0] + 1 / 17.0) < 1e-15
    # the same distribution from the explicit two-block form: compare survival functions
    a, T = qm._ph_compose([(np.array([1.0]), np.array([[-1 / 5.0]])),
                           (np.array([12.0 / 17.0]), np.array([[-1 / 17.0]]))])
    from scipy.linalg import expm
    for t in (0.5, 5.0, 30.0, 100.0):
        assert abs(a @ expm(T * t) @ np.ones(2) - np.exp(-t / 17.0)) < 1e-12


def test_waiting_probability_mg1():
    # M/G/1 with the Pollaczek-Khinchine waiting time: pi = w / (w + d(1 + cs2)/2) equals rho
    d = 10.0
    for rho in (0.2, 0.6, 0.9):
        for cs2 in (0.0, 0.3, 2.0):
            w = rho * d * (1 + cs2) / 2 / (1 - rho)
            sh, bl = qm.visit_blocks(d, d + w, cs2, 'fcfs')
            assert abs(bl[-1][0][0] - rho) < 1e-12


def test_ph_max_equals_hypoexponential():
    br = [(60.0, [4., 10., 5., 15., 8.]), (60.0, [4., 10., 5., 20., 10.]), (60.0, [4., 10., 5., 28., 16.])]
    e1 = qm._hypo_max_mean(br)[0]
    e2 = qm._ph_max_mean([(c,) + qm._ph_compose([(np.array([1.]), np.array([[-1 / x]])) for x in ms])
                          for c, ms in br])[0]
    assert abs(e1 - e2) < 1e-6


def test_ph_max_deterministic():
    br = [(12.0,) + qm._ph_compose([]), (20.0,) + qm._ph_compose([])]
    assert qm._ph_max_mean(br)[0] == 20.0


def test_ph_max_monte_carlo():
    rng = np.random.default_rng(11); n = 600_000
    spec = [(0.0, [(5.0, 5.0, 0.0, 'fcfs')]), (0.0, [(3.0, 9.0, 2.0, 'fcfs')]),
            (10.0, [(4.0, 4.5, 0.2, 'ps')]), (2.0, [(3.0, 7.0, 0.3, 'fcfs'), (2.0, 2.5, 0.04, 'fcfs')])]
    br = []; X = []
    for c, vis in spec:
        c0 = c; bl = []; x = np.full(n, c)
        for d, r, cs2, sch in vis:
            sh, b = qm.visit_blocks(d, r, cs2, sch); c0 += sh; bl += b
            a, T = qm._ph_compose(b)
            # sample the visit from its own PH representation (embedded jump chain)
            x = x + sh + _sample_ph(rng, a, T, n)
        br.append((c0,) + qm._ph_compose(bl)); X.append(x)
    M = np.max(X, axis=0)
    e, means = qm._ph_max_mean(br)
    assert abs(e - M.mean()) < 4 * M.std() / np.sqrt(n)
    assert abs(means[1] - 9.0) < 1e-9 and abs(means[2] - 14.5) < 1e-9


def _sample_ph(rng, a, T, n):
    k = len(a)
    if k == 0:
        return np.zeros(n)
    rates = -np.diag(T); P = T / rates[:, None]; np.fill_diagonal(P, 0.0)
    exitp = 1 - P.sum(axis=1)
    out = np.zeros(n)
    state = rng.choice(k + 1, size=n, p=np.append(a, max(0.0, 1 - a.sum())))
    alive = state < k
    while alive.any():
        s = state[alive]
        out[alive] += rng.exponential(1 / rates[s])
        u = rng.random(s.size)
        cum = np.cumsum(np.hstack([P, exitp[:, None]]), axis=1)[s]
        state[alive] = (u[:, None] > cum).sum(axis=1)
        alive = state < k
    return out


def test_first_departure():
    assert abs(qm.first_departure_mean(6.0, 1.0, 2) - 3.0) < 1e-8
    assert abs(qm.first_departure_mean(6.0, 0.0, 2) - 6.0) < 1e-12
    assert qm.first_departure_mean(6.0, 0.3, 1) == 6.0


def test_residual_correction_reduces_response_time():
    m = qm.load('config/system.json', demand_scale=SCALE)
    r1 = qm.solve(m, 90, 'fjs')['R']
    r0 = qm.solve(m, 90, 'fjs', cs2={k: 0.0 for k in m['servers']})['R']
    rp = qm.solve(m, 90, 'fjs', cs2={k: 0.0 for k in m['servers']}, sched={k: 'ps' for k in m['servers']},
                  cs2_parts={'mva'})['R']
    assert r0 < r1 and rp == r1          # PS: MVA is insensitive to the service distribution
