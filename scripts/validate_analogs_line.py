"""Check of the H-T and MMT implementations (model/analogs.py) against the LINE library on small
fork-join networks (requires: pip install line-solver). Usage: python3 scripts/validate_analogs_line.py"""
import sys, json; sys.path.insert(0, 'model')
METHOD = 'default'
import analogs, fjsim
from line_solver import Network, Delay, Queue, Fork, Join, ClosedClass, Exp, SchedStrategy, SolverMVA
def line_fj(N, Z, means, servers):
    model = Network('fj'); delay = Delay(model, 'Delay'); fork = Fork(model, 'Fork'); join = Join(model, 'Join', fork)
    c = ClosedClass(model, 'c', N, delay); delay.setService(c, Exp(1/Z))
    qs=[]
    for i,(mu,cs) in enumerate(zip(means,servers)):
        q=Queue(model,f'Q{i}',SchedStrategy.FCFS); q.setNumberOfServers(cs); q.setService(c, Exp(1/mu)); qs.append(q)
    P = model.init_routing_matrix(); P.set(c,c,delay,fork,1.0)
    for q in qs: P.set(c,c,fork,q,1.0); P.set(c,c,q,join,1.0)
    P.set(c,c,join,delay,1.0); model.link(P)
    out={}
    for meth in ('ht','mmt'):
        s=SolverMVA(model, fork_join=meth, method=METHOD, verbose=False); t=s.getAvgSysTable()
        out[meth]=(float(t['SysRespT'].iloc[0]), float(t['SysTput'].iloc[0]))
    return out
cases=[(5,1.0,[0.3,0.5,0.8],[1,1,1]),(10,1.0,[0.3,0.5,0.8],[1,1,1]),(10,2.0,[0.5,0.5],[1,1]),(20,1.0,[0.2,0.4,0.6],[1,1,2])]
for N,Z,means,servers in cases:
    m=dict(servers={f'Q{i}':c for i,c in enumerate(servers)},Z=Z,rtt=0.0,seq=[],seq_http=0,br=[[(f'Q{i}',mu)] for i,mu in enumerate(means)],br_http=[0]*len(means))
    ht=analogs.solve_ht(m,N); mmt=analogs.solve_mmt(m,N)
    L=line_fj(N,Z,means,servers)
    cfg={'think_time_ms':Z,'client_rtt_ms':0.0,'stations':{f'Q{i}':{'servers':c} for i,c in enumerate(servers)},
         'architectures':{'mfe':{'sequential':[],'parallel':[{'name':f'b{i}','requests':[{'chain':[[f'Q{i}',mu]]}]} for i,mu in enumerate(means)]}}}
    json.dump(cfg,open('/tmp/fjcfg.json','w'))
    sim=fjsim.simulate('/tmp/fjcfg.json',N,T=2e7,warm=1e4,seed=3)
    print(f"N={N} Z={Z} {means} c={servers}: HT mine R={ht['R']:.4f} X={ht['X']/1000:.4f} LINE R={L['ht'][0]:.4f} X={L['ht'][1]:.4f} N/X-Z={N/L['ht'][1]-Z:.4f} | MMT mine R={mmt['R']:.4f} X={mmt['X']/1000:.4f} LINE R={L['mmt'][0]:.4f} X={L['mmt'][1]:.4f} N/X-Z={N/L['mmt'][1]-Z:.4f} | sim R={sim['R']:.4f} X={sim['X']/1000:.4f}")
