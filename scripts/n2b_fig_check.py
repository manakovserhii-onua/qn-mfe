"""N2b, Fig. 1: signed relative error of the response time against the simulation, configs A and B,
constant service (cs2 = 0): the N2 method (exponential assumption) and the extended method. Usage: python3 scripts/n2b_fig_check.py <out dir>"""
import sys, os
import pandas as pd, matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
out = sys.argv[1] if len(sys.argv) > 1 else 'results/n2b/fig'; os.makedirs(out, exist_ok=True)
d = pd.read_csv('results/n2b/check_cs2.csv'); d = d[(d.cs2 == 0) & (d.family == 0)]
plt.rcParams.update({'font.family': 'DejaVu Serif', 'font.size': 9, 'axes.linewidth': 0.6})
fig, axs = plt.subplots(1, 2, figsize=(6.7, 2.7), sharey=True)
for ax, tag, lab in zip(axs, ('A', 'B'), ('а', 'б')):
    g = d[d.cfg == tag]
    s = g[g.method == 'N2 (M3)'].sort_values('N')
    e = g[g.method == 'M3+cs2'].sort_values('N')
    ax.axhline(0, color='#555555', lw=0.8)
    ax.plot(s.N, s.sR, '--', color='#f47230', lw=1.6, marker='s', ms=4, label='Вихідний метод')
    ax.plot(e.N, e.sR, '-', color='#257de0', lw=1.8, marker='o', ms=4, label='Удосконалений метод')
    ax.set_xlabel('Кількість користувачів N')
    ax.grid(True, lw=0.4, color='#dddddd'); ax.set_axisbelow(True)
    for sp in ('top', 'right'): ax.spines[sp].set_visible(False)
    ax.text(0.5, -0.30, lab, transform=ax.transAxes, ha='center', va='top', fontsize=10)
axs[0].set_ylabel('Відносна похибка R, %')
axs[1].legend(frameon=False, fontsize=8, loc='upper right')
fig.tight_layout(rect=(0, 0.0, 1, 1), h_pad=0)
for ext in ('png', 'tif'):
    fig.savefig(f'{out}/Fig_1.{ext}', dpi=300, **({'pil_kwargs': {'compression': 'tiff_lzw'}} if ext == 'tif' else {}))
print('ok')
