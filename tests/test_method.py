"""Checks of the fast simulator (exact product-form case) and of the M3 fixed point."""
import json, os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'model'))
import fjsim, qnmodel as qm


def exact_mva(N, Z, demands):
    Q = np.zeros(len(demands))
    for n in range(1, N + 1):
        R = demands * (1 + Q)
        X = n / (Z + R.sum())
        Q = X * R
    return R.sum(), X


def test_fjsim_product_form(tmp_path):
    # closed network without fork-join, single-server FCFS exponential stations: exact MVA applies
    cfg = {'think_time_ms': 100.0, 'client_rtt_ms': 0.0,
           'stations': {'a': {'servers': 1}, 'b': {'servers': 1}},
           'architectures': {'mfe': {'sequential': [{'chain': [['a', 5.0], ['b', 8.0]]}], 'parallel': []}}}
    p = tmp_path / 'cfg.json'; p.write_text(json.dumps(cfg))
    for N in (1, 10, 20):
        R_exact, X_exact = exact_mva(N, 100.0, np.array([5.0, 8.0]))
        r = fjsim.simulate(str(p), N, T=2e7, warm=1e5, seed=5)
        assert abs(r['R'] / R_exact - 1) < 0.01
        assert abs(r['X'] / 1000 / X_exact - 1) < 0.01


def test_fixed_point_contraction():
    root = os.path.join(HERE, '..')
    cal = json.load(open(os.path.join(root, 'results', 'calibration.json')))['scale']
    m = qm.load(os.path.join(root, 'config', 'system_B_scaled.json'), demand_scale=cal)
    tr = []
    qm.solve(m, 140, 'fjs', trace=tr, sib_step='fp')
    steps = {}
    for n, x in tr:
        steps.setdefault(n, []).append(x)
    assert max(len(v) for v in steps.values()) <= 20
    for v in steps.values():
        for a, b in zip(v, v[1:]):
            if a > 1e-10:
                assert b < a                      # monotone decrease of the successive changes


def test_first_visit_wait_fcfs_order():
    # three simultaneous first visits at an idle 2-server station: only the third request waits d/c
    cfg = {'think_time_ms': 1e9, 'client_rtt_ms': 0.0,
           'stations': {'e': {'servers': 2}, 'x': {'servers': 1}},
           'architectures': {'mfe': {'sequential': [], 'parallel': [
               {'requests': [{'chain': [['e', 4.0]]}]}, {'requests': [{'chain': [['e', 4.0]]}]},
               {'requests': [{'chain': [['e', 4.0]]}]}]}}}
    import tempfile
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False) as f:
        json.dump(cfg, f)
    m = qm.load(f.name)
    r = qm.solve(m, 1, 'fjs', corr={'w'})
    assert r['branch_means'][:2] == [4.0, 4.0]
    assert abs(r['branch_means'][2] - 6.0) < 1e-12


def test_explicit_sibling_correction_close_to_fixed_point():
    # explicit form (default): sibling occupancy from the M2 solution of the same step, no iterations;
    # it must stay close to the fixed point of the iterative form
    root = os.path.join(HERE, '..')
    cal = json.load(open(os.path.join(root, 'results', 'calibration.json')))['scale']
    m = qm.load(os.path.join(root, 'config', 'system_B_scaled.json'), demand_scale=cal)
    tr = []
    a = qm.solve(m, 140, 'fjs', trace=tr)
    b = qm.solve(m, 140, 'fjs', sib_step='fp')
    assert tr == []
    for N in (1, 50, 110, 140):
        assert abs(a['series'][N][1] / b['series'][N][1] - 1) < 0.01


def test_fjsim_efork_indep_single_branch(tmp_path):
    # one branch: the expected maximum of "independent branches" is the mean branch duration itself,
    # so the histogram-based Efork_indep must reproduce Efork (checks the bin midpoint correction)
    cfg = {'think_time_ms': 100.0, 'client_rtt_ms': 0.0,
           'stations': {'a': {'servers': 1}, 'b': {'servers': 1}},
           'architectures': {'mfe': {'sequential': [{'chain': [['a', 2.0]]}],
                                     'parallel': [{'name': 'x', 'requests': [{'name': 'r', 'chain': [['b', 8.0]]}]}]}}}
    p = tmp_path / 'cfg.json'; p.write_text(json.dumps(cfg))
    r = fjsim.simulate(str(p), 5, T=2e7, warm=1e5, seed=5)
    assert abs(r['Efork_indep'] - r['Efork']) < 0.005
