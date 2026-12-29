"""Table and figure from random_networks.csv.
Usage: python3 scripts/random_networks_summary.py [results/random_networks.csv]   (needs numpy, pandas, matplotlib, Pillow)"""
import sys
import numpy as np, pandas as pd, matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

d = pd.read_csv(sys.argv[1] if len(sys.argv) > 1 else 'results/random_networks.csv').sort_values(['net', 'load']).reset_index(drop=True)
V = ['M1', 'M2', 'M2+w', 'M2+s', 'M3', 'H-T']
E = pd.DataFrame({k: (d['R_' + k] / d['R_sim'] - 1) * 100 for k in V}); A = E.abs()

def table(mask, title):
    a = A[mask]
    print(f'\n{title}, n = {int(mask.sum())}')
    print(pd.DataFrame({'mean': a.mean(), 'median': a.median(), 'p95': a.quantile(.95), 'max': a.max(),
                        '<=5%, share': (a <= 5).mean() * 100, '<=10%, share': (a <= 10).mean() * 100,
                        'mean signed': E[mask].mean()}).round(2).to_string())

table(d.net >= 0, 'All points')
for c in ('load', 'K', 'c_edge', 'rtt'):
    print(f'\nMean absolute error by {c}'); print(A.groupby(d[c]).mean().round(2).to_string())
rng = np.random.default_rng(1)
def boot(x, n=10000): return np.percentile(rng.choice(x, (n, len(x))).mean(axis=1), [2.5, 97.5])
P = A.groupby(d.net).mean()
for k in ('M2', 'M2+w', 'M2+s'):
    x = (P[k] - P['M3']).round(6).values; lo, hi = boot(x)
    print(f'{k} minus M3: {x.mean():.2f} pp, 95% CI [{lo:.2f}, {hi:.2f}]; M3 better/equal/worse in {(x > 0).sum()}/{(x == 0).sum()}/{(x < 0).sum()} networks')
    for l in sorted(d.load.unique()):
        y = (A[k] - A['M3'])[d.load == l].values; lo, hi = boot(y); print(f'   load {l}: {y.mean():.2f} [{lo:.2f}, {hi:.2f}]')
print(f"U of the bottleneck by M3 above 1: {(d.U_M3 > 1).sum()} points, maximum {d.U_M3.max():.4f}")

plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 9, 'axes.labelsize': 9, 'xtick.labelsize': 8, 'ytick.labelsize': 8,
                     'legend.fontsize': 8, 'axes.spines.top': False, 'axes.spines.right': False})
ST = {'M2': ('#7A7A7A', ':', 'o', 'M2'), 'M2+w': ('#B8651B', '-.', '^', r'M2 + $w_v$'),
      'M2+s': ('#3E7CB1', '--', 's', r'M2 + $s_{b,k}$'), 'M3': ('#111111', '-', 'D', 'M3')}
fig, (a, b) = plt.subplots(1, 2, figsize=(7.0, 3.0), layout='constrained')
L = sorted(d.load.unique())
for j, (k, (c, ls, m, lab)) in enumerate(ST.items()):
    g = [A[k][d.load == l].values for l in L]; mu = np.array([x.mean() for x in g]); ci = np.array([boot(x, 4000) for x in g])
    a.errorbar(np.array(L) + (j - 1.5) * .018, mu, yerr=[mu - ci[:, 0], ci[:, 1] - mu], color=c, ls=ls, marker=m, ms=4.5, lw=1.5, capsize=2, label=lab)
    s = np.sort(A[k].values); b.plot(s, np.arange(1, len(s) + 1) / len(s) * 100, color=c, ls=ls, lw=1.7, label=lab,
                                     marker=m, ms=4.5, markevery=(40 + 15 * j, 130))
a.set(xlabel=r'Load, $N/N^*$', ylabel='Mean absolute error of R, %', ylim=(0, 11.2), xlim=(.2, 1.5)); a.set_xticks(L)
b.set(xlabel='Absolute error of R, %', ylabel='Share of points, %', xlim=(0, 35), ylim=(0, 103)); b.axvline(5, color='#9A9A9A', lw=.8, zorder=0)
b.set_xticks([0, 5, 10, 15, 20, 25, 30, 35])
for x, t in ((a, 'a'), (b, 'b')): x.set_title(t, loc='left', fontweight='bold', fontsize=10); x.grid(axis='y', color='#E3E3E3', lw=.6); x.set_axisbelow(True)
fig.legend(*a.get_legend_handles_labels(), loc='outside lower center', ncols=4, frameon=False, handlelength=3.2)
fig.savefig('results/fig/en_random_networks.png', dpi=300)
from PIL import Image
Image.open('results/fig/en_random_networks.png').convert('RGB').save('results/fig/en_random_networks.tif', dpi=(300, 300), compression='tiff_lzw')
