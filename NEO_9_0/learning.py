"""Learn from observable transitions; forecast and evidence are separate."""
from actions import COST
def context(kind,n,action,peer):
    # Stock quantities are public on observed tiles; unknown tiles are not data.
    return f'{kind}:{min(n,100)}:{action}:{int(peer)}'
def success_probability(mem,key):
    good,total=mem.data['transitions'].get(key,(0,0))
    return (good+4)/(total+5)
def observe_transition(mem,before,after,action,ok,pred):
    k,n=before.here
    key=context(k,n,action,bool(before.peers))
    obs=mem.data['transitions'].setdefault(key,[0,0]);obs[0]+=int(ok);obs[1]+=1
    risk=mem.data['survival'].setdefault(f'{key}:{before.sat//30}',[0,0])
    risk[0]+=int(after.sat==0);risk[1]+=1
    entry={'t':before.tick,'pos':before.pos,'action':action,'here':before.here,
           'observed_before':before.cells,'observed_after':after.cells,
           'prediction':pred,'outcome':bool(ok),'sat_error':after.sat-pred['sat'],
           'success_brier':(int(ok)-pred['p_success'])**2,
           'cost':COST,'sat_after':after.sat,'bag_after':after.bag,
           'result_outside_vision':'unknown','prior_count':obs[1]-1,'posterior_count':obs[1]}
    entry['sat_before']=before.sat;entry['bag_before']=before.bag
    record_delayed(mem,before,after,action)
    cal=mem.data["calibration"].setdefault(key,[0,0.,0.])
    cal[0]+=1;cal[1]+=entry["success_brier"];cal[2]+=abs(entry["sat_error"])
    mem.remember(entry)
    return entry
def observe_dynamics(mem,before,after,changes):
    old={p:(k,n) for p,k,n in before.cells}
    updates=[]
    for p,k,n in after.cells:
        if k not in ('warehouse','source') or p not in old or old[p][0]!=k: continue
        prev=old[p][1]
        here_changes=changes.get(p,0)
        # Reconstruct the stock immediately before passive world dynamics.
        level=prev+here_changes
        gain=n-level
        # An unexplained decrease may be another agent outside vision;
        # do not count it as evidence against passive production.
        if not (0<=level<=100 and 0<=gain<=1): continue
        key=f'{k}:{level}'
        stats=mem.data['production'].setdefault(key,[0,0])
        before_count,before_gain=stats[1],stats[0]
        stats[0]+=gain;stats[1]+=1
        if gain or p==before.pos:
            updates.append(dict(cell=p,hypothesis=key,gain=gain,prior=[before_gain,before_count],
                          posterior=stats[:],reason='visible stock change net of locally witnessed actions'))
    for j,p,a,ok in after.events:
        key=f'{j}:{a}';v=mem.data['social'].setdefault(key,[0,0])
        v[0]+=int(ok);v[1]+=1
    updates.extend(observe_timing(mem,before,after,changes))
    return updates
def gain_rate(mem,kind,n,optimistic=False):
    key=f'{kind}:{int(n)}'
    gain,total=mem.data['production'].get(key,(0,0))
    foreign=[(v[0],v[1]) for k,v in mem.data['inbox'].items() if k.endswith('|'+key)]
    if not total:
        for delta in (-1,1):
            g,t=mem.data['production'].get(f'{kind}:{int(n)+delta}',(0,0))
            gain+=g*.35; total+=t*.35
    for g,t in foreign: gain+=g*.2;total+=t*.2
    mean=gain/(total+6)
    return min(.30,mean+(.035/(1+total/12) if optimistic else 0))

# Learned, delayed consequences; exposures ending by a live horizon are censored.
from actions import DIR,distance
RISK_WINDOW=8
TIMING_WINDOW=24
def risk_context(v,mem,action):
    # Relative, transferable context; no map coordinates escape a life.
    slack=max((v.sat-distance(v.pos,p)*COST for p,(k,n,_) in mem.map.items()
               if k!='empty' and n>0),default=-1)
    margin=0 if slack<=0 else min(4,1+slack//75)
    return f'{v.here[0]}:{action if action not in DIR else "move"}:{v.sat//60}:{v.bag}:{margin}'
def delayed_risk(mem,v,action):
    key=risk_context(v,mem,action)
    dead,total=mem.data['delayed'].get(key,(0,0))
    sat=max(0,(min(300,v.sat+100) if action=='eat' else v.sat)-COST)
    past=mem.incident_patterns.get((v.here[0],action if action not in DIR else 'move',min(4,sat//60)),0)
    prior=min(.12,.012*past)
    return (dead+prior*4)/(total+4),total,prior
def record_delayed(mem,before,after,action):
    mem.pending_risk.append((before.tick,risk_context(before,mem,action)))
    keep=[]
    for tick,key in mem.pending_risk:
        if after.sat==0 or after.tick-tick>=RISK_WINDOW:
            c=mem.data['delayed'].setdefault(key,[0,0])
            c[0]+=int(after.sat==0);c[1]+=1
        else:keep.append((tick,key))
    mem.pending_risk=keep

def observe_timing(mem,before,after,changes):
    """Question tested: does a changed observable state predict a delayed gain?
    Track only uninterrupted local observations without a nearby peer.
    A known intervention or observed gain establishes age zero; a lost view
    never establishes a phase. These are associations, not a hidden timer.
    """
    old={p:(k,n) for p,k,n in before.cells}
    new={p:(k,n) for p,k,n in after.cells}
    updates=[]
    for p in list(mem.phase):
        if p not in old or p not in new:mem.phase.pop(p,None)
    for p,(k,n) in new.items():
        if k not in ('warehouse','source') or p not in old or old[p][0]!=k:continue
        prev=old[p][1];delta=changes.get(p,0);level=prev+delta;gain=n-level
        if not (0<=level<=100 and 0<=gain<=1) or any(distance(p,q)<=1 for _,q in before.peers+after.peers):
            mem.phase.pop(p,None);continue
        phase=mem.phase.get(p)
        if delta:
            phase=(before.tick,level,0,'intervention',prev,delta)
        elif phase is None or phase[0]!=before.tick or phase[1]!=prev:
            phase=None
        if phase is not None:
            _,_,age,origin,start,change=phase
            age+=1
            if age<=TIMING_WINDOW:
                key=f'{k}:{level}:{origin}:{age}'
                c=mem.data['timing'].setdefault(key,[0,0]);c[0]+=gain;c[1]+=1
                if origin=='intervention':
                    ekey=f'{k}:{start}:{change}'
                    e=mem.data['effects'].setdefault(ekey,[0,0]);e[0]+=gain;e[1]+=1
                    if gain or age==1:updates.append(dict(kind='intervention',key=ekey,age=age,gain=gain,samples=e[1]))
                if gain:updates.append(dict(kind='timing',key=key,gain=gain,samples=c[1]))
            phase=(after.tick,n,age,origin,start,change)
        if gain:phase=(after.tick,n,0,'gain',n,0)
        if phase is None:mem.phase.pop(p,None)
        else:mem.phase[p]=phase
    return updates

def intervention_rate(mem,kind,level,previous,delta,optimistic=False):
    base=gain_rate(mem,kind,level,optimistic)
    g,n=mem.data['effects'].get(f'{kind}:{previous}:{delta}',(0,0))
    # Shrink sparse interventions towards the general observable-state model.
    return (base*12+g)/(12+n) if delta else base
