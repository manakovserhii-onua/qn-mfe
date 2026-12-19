"""Python wrapper of fjsim.c (fast simulation of the same network as sim.py).
simulate(cfg_path, N, T, warm, seed, demand_scale, nbatch) -> dict with X (pages/s), R (ms), R_se,
U, and for fork-join pages: seq, Efork (mean fork time = E[max] of branch times), Eb (branch means),
corr (correlation matrix of branch times, row-major), Efork_indep (E[max] for independent branches
with the same empirical marginal distributions)."""
import json, os, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.path.join(HERE, 'fjsim')


def _build():
    src = os.path.join(HERE, 'fjsim.c')
    if not os.path.exists(BIN) or os.path.getmtime(BIN) < os.path.getmtime(src):
        subprocess.run(['gcc', '-O3', '-march=native', '-o', BIN, src, '-lm'], check=True)


def model_text(cfg_path, N, arch='mfe', T=3e6, warm=2e5, seed=1, demand_scale=None, nbatch=20, order=0, cs2=None, family=0):
    cfg = json.load(open(cfg_path))
    A = cfg['architectures'][arch]
    sc = demand_scale or {}
    st = list(cfg['stations'])
    rtt = cfg['client_rtt_ms']

    def steps(reqs):
        out = []
        for r in reqs:
            out.append((0, 0, rtt / 2))
            out += [(1, st.index(s), d * sc.get(s, 1.0)) for s, d in r['chain']]
            out.append((0, 0, rtt / 2))
        return out
    segs = [steps(A['sequential'])] + [steps(b['requests']) for b in A.get('parallel', [])]
    lines = [f"{len(st)} {N} {cfg['think_time_ms']} {T} {warm} {seed} {nbatch} {order}",
             ' '.join(str(cfg['stations'][k]['servers']) for k in st)]
    if cs2 is not None:                       # N2b: general service times ('fjsim gen')
        lines.append(f'{family} ' + ' '.join(repr(float(cs2.get(k, 1.0))) for k in st))
    lines.append(str(len(segs)))
    for sgm in segs:
        lines.append(str(len(sgm)) + ' ' + ' '.join(f'{a} {b} {c!r}' for a, b, c in sgm))
    return '\n'.join(lines) + '\n', st


def simulate(cfg_path, N, arch='mfe', T=3e6, warm=2e5, seed=1, demand_scale=None, nbatch=20, order=0, cs2=None, family=0):
    """order: 0 - simultaneous branch requests in the fixed branch order (as sim.py), 1 - random order.
    cs2 (N2b): {station: squared coefficient of variation of service}; family: 0 - two-moment fit as
    in qnmodel.ph_fit, 1 - lognormal, 2 - gamma. cs2=None: exponential service (N2)."""
    _build()
    txt, st = model_text(cfg_path, N, arch, T, warm, seed, demand_scale, nbatch, order, cs2, family)
    out = subprocess.run([BIN] + (['gen'] if cs2 is not None else []), input=txt, capture_output=True, text=True, check=True).stdout
    r = json.loads(out)
    r['U'] = dict(zip(st, r['U']))
    return r
