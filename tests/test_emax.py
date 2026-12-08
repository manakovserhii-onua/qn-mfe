"""Checks of the exact E[max] of independent shifted hypoexponential branches.
Usage: python3 -m pytest -q tests   (from the repository root)"""
import json, sys
import numpy as np
sys.path.insert(0, 'model')
import qnmodel as qm


def test_single_exponential():
    assert abs(qm._hypo_max_mean([(0.0, [5.0])])[0] - 5.0) < 1e-6


def test_shifted_erlang_equal_rates():
    # constant delay 3 + Erlang(2) with stage means 5: mean 13 (equal rates handled exactly)
    assert abs(qm._hypo_max_mean([(3.0, [5.0, 5.0])])[0] - 13.0) < 1e-6


def test_max_of_iid_exponentials():
    # E[max of k iid Exp(mean mu)] = mu * H_k
    for k in (2, 3, 5):
        exact = 4.0 * sum(1.0 / i for i in range(1, k + 1))
        assert abs(qm._hypo_max_mean([(0.0, [4.0])] * k)[0] - exact) < 1e-6


def test_max_of_two_different_exponentials():
    a, b = 3.0, 7.0                      # E[max] = a + b - ab/(a+b)
    assert abs(qm._hypo_max_mean([(0.0, [a]), (0.0, [b])])[0] - (a + b - a * b / (a + b))) < 1e-6


def test_deterministic_branches():
    assert abs(qm._hypo_max_mean([(12.0, []), (20.0, [])])[0] - 20.0) < 1e-9


def test_monte_carlo_calibrated_configuration():
    cal = json.load(open('results/calibration.json'))
    m = qm.load('config/system.json', demand_scale=cal['scale'])
    br = [(m['rtt'] * h, [d for _, d in b]) for h, b in zip(m['br_http'], m['br'])]
    exact = qm._hypo_max_mean(br)[0]
    rng = np.random.default_rng(123)
    n = 400_000
    T = np.max([c + sum(rng.exponential(mu, n) for mu in ms) for c, ms in br], axis=0)
    assert abs(exact - T.mean()) < 4 * T.std() / np.sqrt(n)
