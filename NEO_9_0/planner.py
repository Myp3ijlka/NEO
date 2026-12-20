"""Bounded observation-only macro lookahead: no engine import or hidden production rules."""
from dataclasses import dataclass
from functools import lru_cache
import math
from actions import COST,DIR,MAX_SAT,SIZE,BAG,legal,move,distance,inside
from learning import context,success_probability,gain_rate,intervention_rate,delayed_risk
from curiosity import value,safety
from cognition import fit,estimate as general_estimate
DEPTH=48
WIDTH=4
ROUNDS=5
SCENARIOS=(False,True)
# Parameters of the decision algorithm, not world parameters.
# Score: survival ticks + reserve + reachable stock/expected future gains
# + adaptive information - learned risk. No reward for load/unload.
@lru_cache(maxsize=10000)
def path_to(p,q):
    x,y=p;u,v=q
    return ('E' if u>x else 'W',)*abs(u-x)+('S' if v>y else 'N',)*abs(v-y)
@dataclass
class Node:
    p:tuple
    sat:int
    bag:int
    t:int
    changes:dict
    path:tuple
    wasted:int=0
def forecast(v,mem,a):
    k,n=v.here;key=context(k,n,a,bool(v.peers))
    uncertain=bool(v.peers and a in ('eat','load','unload'))
    p=success_probability(mem,key) if uncertain else 1.
    sat=max(0,(min(MAX_SAT,v.sat+100) if a=='eat' else v.sat)-COST)
    level=max(0,n+int(a=='unload')-int(a in ('eat','load')))
    return {'p_success':p,'sat':sat,'assumes':'action succeeds','here':v.here,
            'predicted_passive_gain':gain_rate(mem,k,level),'hypothesis_tick':v.tick,
            'evidence_count':mem.data['production'].get(f'{k}:{level}',[0,0])[1]}
def choose(v,mem,rng,mode='planner',curious=True,sharing=True):
    mem.observe(v)
    stocks={p:(k,n,seen) for p,(k,n,seen) in mem.map.items() if k!='empty'}
    kind,n=v.here
    roots=[a for a in legal(v.pos,v.bag,kind,n,any(distance(v.pos,p)<=1 for _,p in v.peers)) if sharing or a!='share']
    if mode=='random':
        a=rng.choice(roots);return a,{'selected':a,'candidates':[],'pred':forecast(v,mem,a)}
    horizon=1 if mode=='reactive' else DEPTH
    rows={a:{'action':a,'scenario_scores':[],'routes':[],'parts':[],'hypotheses':[]} for a in roots}
    secure=safety(v,mem)
    models={k:fit(mem.data["production"],k) for k in ("source","warehouse")}
    previous=mem.plan if mem.plan_tick==v.tick-1 else ()
    for optimistic in SCENARIOS:
        @lru_cache(None)
        def rate(k,level,start,delta):
            base=intervention_rate(mem,k,level,start,delta,optimistic)
            p,n=general_estimate(models.get(k),level)
            local=mem.data["production"].get(f"{k}:{level}",(0,0))[1]
            weight=min(12,n)/(local+min(12,n)+1)
            return base*(1-weight)+p*weight
        @lru_cache(None)
        def growth(k,level,start,delta,origin,age,dt):
            if dt<=0 or level>=100:return 0.
            r=rate(k,level,start,delta)
            if origin not in ('gain','intervention') or age>=24:return dt*r
            # Estimate first gain using learned exposure-conditioned hazards.
            # Unseen intervals shrink to the mean; no baked-in cycle length/threshold.
            prob=1.;out=0.
            for j in range(1,dt+1):
                g,c=mem.data['timing'].get(f'{k}:{level}:{origin}:{age+j}',(0,0))
                h=min(1.,(g+8*r)/(c+8))
                chance=prob*h
                out+=chance*(1+(dt-j)*r);prob-=chance
                if prob<.0001:break
            return out
        @lru_cache(None)
        def options(p):
            return sorted(((distance(p,q),q) for q in stocks),key=lambda obj:obj)
        @lru_cache(maxsize=16384)
        def estimate(q,when,change):
            if q not in stocks:return 'empty',0.,0.
            k,n,seen=stocks[q]
            if change is not None:
                n,last,start,delta=change;origin='intervention';age=0
            else:
                last=seen-v.tick;start=int(n);delta=0;origin='unknown';age=0
                ph=mem.phase.get(q)
                if ph and ph[0]==v.tick and ph[1]==n:
                    _,_,age,origin,start,delta=ph
            dt=max(0,when-last)
            rr=rate(k,int(n),start,delta)
            return k,min(100.,n+growth(k,int(n),start,delta,origin,age,dt)),rr
        def details(q,node,when):
            return estimate(q,when,node.changes.get(q))
        def primitive(node,a):
            if not node.sat or node.t>=horizon:return None
            p,sat,bag,t,changes=node.p,node.sat,node.bag,node.t,node.changes;wasted=node.wasted
            if a in DIR:
                p=move(p,a)
                if not inside(p):return None
            elif a in ('eat','load','unload'):
                k,nn,_=details(p,node,t)
                if a in ('eat','load') and (k=='empty' or nn<1 or (a=='load' and bag>=BAG)):return None
                if a=='unload' and (not bag or k!='warehouse' or nn>=100):return None
                if a=='eat':
                    wasted+=max(0,sat+100-MAX_SAT);sat=min(MAX_SAT,sat+100)
                elif a=='load':bag+=1
                else:bag-=1
                delta=1 if a=='unload' else -1
                # Action is before passive growth of the current tick.
                changes=dict(changes);changes[p]=(max(0.,nn+delta),t,int(nn),delta)
            return Node(p,max(0,sat-COST),bag,t+1,changes,node.path+(a,),wasted)
        def travel(node,q):
            path=path_to(node.p,q);d=len(path)
            if node.t+d>horizon or node.sat<=d*COST:return None
            return Node(q,node.sat-d*COST,node.bag,node.t+d,node.changes,node.path+path,node.wasted)
        def idle(node,dt):
            dt=min(dt,horizon-node.t,max(0,(node.sat-1)//COST))
            if dt<=0:return None
            return Node(node.p,node.sat-dt*COST,node.bag,node.t+dt,node.changes,node.path+('wait',)*dt,node.wasted)
        grade_cache={}
        def grade(node,info=0.):
            sig=(node.p,node.sat,node.bag,node.t,node.wasted,tuple(sorted(node.changes.items())))
            if sig not in grade_cache:grade_cache[sig]=base_grade(node)
            score,parts=grade_cache[sig]
            parts=dict(parts);parts['information']=round(info,4)
            return score+info,parts
        def base_grade(node):
            info=0.
            # Real simulated survival is separate from the terminal estimate.
            if not node.sat:
                return node.t-1.-node.wasted/2000,{'alive_steps':node.t-1,'satiety':0.,'reachable_food':0.,'information':0.,'projected_steps':node.t-1,'route_margin':0.}
            reserve=node.sat/COST
            available=[];renew=[]
            margin=-1
            for d,q in options(node.p):
                if node.sat<=d*COST:continue
                k,nn,_=details(q,node,node.t+d)
                if nn>=1:
                    margin=max(margin,(node.sat-d*COST)/100)
                    available.append(min(6.,nn)/(1+d*.35))
                # Compare learned future resource trajectories across all known reachable sites.
                # This evaluates possible food, not a transfer or a particular tile.
                _,later,_=details(q,node,node.t+d+24)
                renew.append(max(0.,later-nn)/(1+d*.25))
            accessible=sum(sorted(available,reverse=True)[:3])
            potential=.68*min(12.,accessible)+1.15*min(10.,sum(renew))
            projected=node.t+min(max(0,horizon-node.t),reserve)
            score=projected+.20*reserve+potential+info-node.wasted/500.
            return score,{'alive_steps':node.t,'satiety':round(reserve*.20,4),'reachable_food':round(potential,4),
                          'information':round(info,4),'projected_steps':round(projected,2),'route_margin':round(max(0,margin),2)}
        def extensions(node):
            # All legal primitive actions at root; longer options are action sequences,
            # not tasks or directives. Every macro executes one primitive at a time in the real world.
            if not node.sat or node.t>=horizon:return []
            out=[]
            targets=[]
            for d,q in options(node.p):
                if node.t+d>=horizon or node.sat<=d*COST:continue
                k,nn,rr=details(q,node,node.t+d)
                if nn<1 and not (k=='warehouse' and node.bag) and rr<.015:continue
                quality=(min(5.,nn)+15*rr+int(k=='warehouse' and node.bag))/(1+.4*d)
                targets.append((quality,d,q))
            # Bound expensive expansions by observed reachability and utility, not a preferred location.
            targets.sort(key=lambda t:(-t[0],t[1],t[2]))
            for _,d,q in targets[:6]:
                arrived=travel(node,q)
                if arrived is None:continue
                k,nn,_=details(q,arrived,arrived.t)
                if q!=node.p:out.append(arrived)
                for a in ('eat','load','unload'):
                    x=arrived
                    for _ in range(3):
                        x=primitive(x,a)
                        if x is None:break
                        out.append(x)
                        if not x.sat:break
                # General passive observation/wait, including predicted changes.
                if q==node.p or nn<1:
                    for delay in (1,5,12):
                        x=idle(arrived,delay)
                        if x is not None:out.append(x)
            for a in DIR:
                x=primitive(node,a)
                if x is not None:out.append(x)
            for delay in (1,4,8):
                x=idle(node,delay)
                if x is not None:out.append(x)
            # Explore a few adjacent-to-unknown destinations without fictitious food.
            # Known map coordinates alone (no hidden resources).
            return out
        for a in roots:
            start=Node(v.pos,v.sat,v.bag,0,{},())
            first=primitive(start,a)
            if first is None:continue
            key=context(kind,n,a,bool(v.peers));num=mem.data['transitions'].get(key,(0,0))[1]
            target=first.p
            unknown=sum((x,y) not in mem.map for x in range(max(0,target[0]-2),min(SIZE,target[0]+3))
                        for y in range(max(0,target[1]-2),min(SIZE,target[1]+3)) if distance(target,(x,y))<=2)
            novel=sum(inside(move(target,b)) and move(target,b) not in mem.map for b in DIR) if a in DIR else 0
            count=mem.data['production'].get(f'{kind}:{n}',[0,0])[1]
            uncertainty=1/(1+count/8)**.5
            info=value(mem,target,a,kind,n,num,unknown,True,secure,uncertainty,novel) if curious else 0.
            # A tiny novelty term on a genuinely unvisited cell, never a movement reward.
            if curious and a in DIR:info+=secure**2*.06/(1+mem.visits.get(target,0))
            frontier=[first];best=first;bestscore=grade(first,info)[0]
            if previous and previous[0]==a:
                x=first
                for act in previous[1:]:
                    x=primitive(x,act)
                    if x is None:break
                    sc=grade(x,info)[0]
                    if sc>bestscore:best,bestscore=x,sc
            if horizon>1:
                for _ in range(ROUNDS):
                    branched=[]
                    for node in frontier:
                        for x in extensions(node):
                            sc=grade(x,info)[0]
                            if sc>bestscore:best,bestscore=x,sc
                            branched.append((sc,x))
                    if not branched:break
                    branched.sort(key=lambda pair:pair[0],reverse=True)
                    frontier=[];unique=set()
                    for sc,x in branched:
                        # Keep distinct outcomes, not duplicate equivalent routes.
                        sig=(x.p,x.sat,x.bag,x.t,tuple(sorted(x.changes.items())))
                        if sig in unique:continue
                        unique.add(sig);frontier.append(x)
                        if len(frontier)>=WIDTH:break
            merit,parts=grade(best,info)
            prob=success_probability(mem,key) if v.peers and a in ('eat','load','unload') else 1.
            contention=(1-prob)*2.
            risk,samples,prior=delayed_risk(mem,v,a)
            deaths,tries=mem.data['survival'].get(f'{key}:{v.sat//30}',(0,0))
            risk=2.5*risk+deaths/(tries+5)*.8
            parts.update(contention=round(-contention,4),learned_risk=round(-risk,4),
                         delayed_samples=samples,incident_prior=round(prior,4),curiosity_safety=round(secure,3))
            row=rows[a];row['scenario_scores'].append(round(merit-contention-risk,5))
            pos=v.pos;first_bite=None
            for j,act in enumerate(best.path):
                if act=='eat':
                    first_bite={'cell':pos,'travel_and_other_ticks':j,'cost_before_bite':round(j*COST/100,2),
                                'sat_before_bite':round((v.sat-j*COST)/100,2),
                                'last_seen_tick':stocks[pos][2] if pos in stocks else None}
                    break
                if act in DIR:pos=move(pos,act)
            parts['first_bite']=first_bite
            row['routes'].append(best.path);row['parts'].append(parts)
            if kind in ('warehouse','source'):
                delta=int(a=='unload')-int(a in ('eat','load'));level=max(0,n+delta)
                row['hypotheses'].append({'kind':kind,'stock':level,'gain_per_tick':rate(kind,level,n,delta),
                    'samples':mem.data['production'].get(f'{kind}:{level}',[0,0])[1],
                    'intervention_samples':mem.data['effects'].get(f'{kind}:{n}:{delta}',[0,0])[1],
                    'no_action_rate':rate(kind,n,n,0),'rate_difference':rate(kind,level,n,delta)-rate(kind,n,n,0),
                    'status':'estimate','alternative':'observational association; phase, peer consumption uncertain'})
    for row in rows.values():row['score']=sum(row['scenario_scores'])/len(row['scenario_scores'])
    ranked=sorted(rows.values(),key=lambda row:(row['score'],rng.random()),reverse=True)
    a=ranked[0]['action']
    mem.plan=tuple(ranked[0]['routes'][0][1:]);mem.plan_tick=v.tick
    return a,{'selected':a,'candidates':ranked,'pred':forecast(v,mem,a),'depth':horizon,'width':WIDTH,'scenarios':len(SCENARIOS),
              'macro_rounds':ROUNDS,'model':'9.0','generalization':models,'previous_plan':previous,'retained_plan':mem.plan,'curiosity_safety':round(secure,3)}
