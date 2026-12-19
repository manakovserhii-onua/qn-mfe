"""Stand C with the cs2 prototype: cs2 = 1 (N2 method), 0.25, 0 for all stations; calibrated and realised demands.
Run from the repository root after standc/analysis/analyze_c.py (it writes the model configs to standc/analysis/out)."""
import sys,json; sys.path.insert(0,'standc/analysis'); import qnmodel_cs2_prototype as qm
import pandas as pd
OUT='standc/analysis/out'
meas=pd.read_csv(OUT+'/C_measurements.csv'); cal=json.load(open(OUT+'/C_calibration.json'))
base=cal['D_profiled']; ST=list(base)
for cs in [1.0,0.25,0.0]:
  for (t,a),g in meas.groupby(['cfg','arch']):
    m=qm.load(OUT+f'/_m_{t}.json',arch=a,demand_scale=cal['scale'])
    for ph in (['one'] if cs==1 else ['gen']):
      ser=qm.solve(m,int(g.N.max()),'fjs',phases=ph,cs2={k:cs for k in ST})['series']
      e=[abs(ser[int(r.N)][1]-r.R)/r.R*100 for r in g.itertuples()]; ex=[abs(ser[int(r.N)][0]-r.X)/r.X*100 for r in g.itertuples()]
      # realised
      er=[]
      for r in g.itertuples():
        sc={k:getattr(r,'D_'+k)/base[k] for k in ST}
        mm=qm.load(OUT+f'/_m_{t}.json',arch=a,demand_scale=sc); sr=qm.solve(mm,int(r.N),'fjs',phases=ph,cs2={k:cs for k in ST})['series'][int(r.N)]
        er.append(abs(sr[1]-r.R)/r.R*100)
      print(f'cs2={cs} {t} {a}: cal eR={sum(e)/len(e):.1f} max={max(e):.1f} eX={sum(ex)/len(ex):.1f} | realised eR={sum(er)/len(er):.1f} max={max(er):.1f}', [round(x) for x in e])
