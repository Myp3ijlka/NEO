"""Adaptive information value; no payoff for particular stock levels or deposits."""
from actions import COST,MAX_SAT,distance
def safety(v,mem):
    # Hunger and a feasible route lower the urgency of exploration.
    slack=max((v.sat-distance(v.pos,p)*COST for p,(k,n,t) in mem.map.items()
               if k!='empty' and n>0),default=0)
    return max(0.,min(1., (v.sat/MAX_SAT)*.6 + max(0,slack)/MAX_SAT*.4))
def value(mem,p,action,kind,amount,count,unknown,fresh,security=1.,uncertainty=0.,novel=0):
    if not fresh:return 0.
    # Persistent uncertainty and new local observations are different signals.
    # No bonus for energy spent, repetitive actions, or a particular type of resource.
    info=.24/(1+count/8)**.5
    info+=.12*min(6,unknown) if action=='inspect' else .14*min(3,novel)
    info+=.50*uncertainty if action in ('inspect','wait','load','unload','eat') and kind!='empty' else 0
    return info*security**2/(1+mem.visits.get(p,0)/8)**.5
