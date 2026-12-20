"""Private persistent evidence. Coordinates and transient probes never cross lives."""
import copy
from collections import Counter
def fresh():
    return dict(lives=0,transitions={},production={},social={},incidents=[],inbox={},survival={},
                timing={},effects={},delayed={},calibration={})
class Memory:
    def __init__(self,state=None):
        self.data=copy.deepcopy(state) if state is not None else fresh()
        for k,v in fresh().items():self.data.setdefault(k,v)
        self.map={};self.seen={};self.peer={};self.recent=[];self.received=set();self.visits={}
        self.phase={};self.pending_risk=[];self.plan=();self.plan_tick=-2
        # Historical terminal traces are case reports, not a probability sample.
        # Extract a small generalised prior, without treating them as proof of causation.
        self.incident_patterns=Counter()
        for ep in self.data['incidents']:
            patterns=set()
            for e in ep[-8:-1]:
                try:
                    k,n=e['here'];a=e['action'];sat=e['prediction']['sat']
                    patterns.add((k, a if a not in ('N','S','E','W') else 'move',min(4,max(0,sat)//60)))
                except (KeyError,TypeError,ValueError):continue
            self.incident_patterns.update(patterns)
    def observe(self,v):
        self.map.update({p:(k,n,v.tick) for p,k,n in v.cells})
        self.visits[v.pos]=self.visits.get(v.pos,0)+1
    def finish(self):
        self.data['lives']+=1
        return copy.deepcopy(self.data)
    def remember(self,entry):
        self.recent=(self.recent+[entry])[-12:]
    def incident(self):
        self.data['incidents']=(self.data['incidents']+[self.recent[:]])[-20:]
    def delta(self):
        return sorted(self.data['production'].items(),key=lambda x:(-x[1][1],x[0]))[:2]
