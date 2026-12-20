"""Physics only. Full state is available to the recorder, not to the policy."""
import random
from collections import Counter
from actions import COST,MAX_SAT,BAG,SIZE,DIR,inside,move,distance
from perception import sense
from memory import Memory
from learning import observe_transition,observe_dynamics
from planner import choose
from social import share
THRESHOLD=3
PERIOD=10
CAP=100
NAMES=('Нео','Андерсон')
class World:
    def __init__(self,seed,states=None,limit=500,mode='planner',curious=True,social=True,record=True):
        self.seed=seed; self.tick=0; self.limit=limit;self.mode=mode;self.curious=curious
        self.social=social;self.record=record
        self.cells=tuple((x,y) for y in range(SIZE) for x in range(SIZE))
        rng=random.Random(seed)
        points=rng.sample(self.cells,18)
        initial=[3,2,1,0];rng.shuffle(initial)
        self.stock={p:('source',rng.randint(1,20)) for p in points[:12]}
        self.stock.update({p:('warehouse',n) for p,n in zip(points[12:16],initial)})
        self.cycles={p:0 for p in points[12:16]}
        self.agents=[dict(pos=p,sat=MAX_SAT,bag=0,alive=True,wide=False,death=None) for p in points[16:]]
        self.memory=[Memory(m) for m in (states if states is not None else (None,None))]
        self.production=Counter();self.deposits=[Counter(),Counter()]
        self.tallies=[Counter(),Counter()];self.eaten=0;self.overflow=0;self.metabolism=0
        self.start=[a['pos'] for a in self.agents]
        self.start_food=tuple(p for p,(_,n) in self.stock.items() if n>0)
        self.initial_total=self.total()
        self.frames=[]
        self.frame([],[])
    @property
    def done(self):return self.tick>=self.limit or not any(a['alive'] for a in self.agents)
    def total(self):
        return 100*sum(n for _,n in self.stock.values())+sum(a['sat']+100*a['bag'] for a in self.agents)
    def feasibility(self):
        # Sound global upper bound only; not a path oracle or proof of a viable route.
        first=[min((distance(p,q) for q in self.start_food),default=100) for p in self.start]
        return {'indefinite_pair':'excluded_by_supply' if len(self.cycles)*100 < 2*COST*PERIOD else 'unknown',
                'first_bite_moves_ignoring_competition':first,
                'initial_first_bite_individual':['reachable' if n*COST<MAX_SAT else 'impossible' for n in first],
                'finite_horizon':'unknown','best_production_units_per_tick':len(self.cycles)/PERIOD}
    def apply(self,i,act):
        a=self.agents[i];p=a['pos'];k,n=self.stock.get(p,('empty',0))
        ok=False;delta=0;messages=[]
        if act in DIR and inside(move(p,act)):a['pos']=move(p,act);ok=True
        elif act=='eat' and n>0:
            added=min(100,MAX_SAT-a['sat']);self.overflow+=100-added;self.eaten+=1
            a['sat']+=added;delta=-1;ok=True
        elif act=='load' and n>0 and a['bag']<BAG:a['bag']+=1;delta=-1;ok=True
        elif act=='unload' and k=='warehouse' and n<CAP and a['bag']:
            a['bag']-=1;delta=1;ok=True;self.deposits[i][p]+=1
        elif act=='inspect' or act=='wait':ok=True
        elif act=='share' and self.social and any(j!=i and b['alive'] and distance(p,b['pos'])<=1 for j,b in enumerate(self.agents)):
            messages=share(i,[b['pos'] for b in self.agents],self.memory,[b['alive'] for b in self.agents]);ok=True
        a['wide']=act=='inspect'
        if k!='empty':self.stock[p]=(k,n+delta)
        paid=min(COST,a['sat']);self.metabolism+=paid;a['sat']-=paid
        if not a['sat']:a['alive']=False;a['death']=self.tick+1
        self.tallies[i][act+('' if ok else ':failed')]+=1
        return ok,p,delta,messages
    def step(self,forced=None):
        if self.done:return False
        active=[i for i,a in enumerate(self.agents) if a['alive']]
        before={i:sense(self,i) for i in active}
        choices={}
        for i in active:
            v=before[i];mem=self.memory[i]
            rng=random.Random(f'{self.seed}:{self.tick}:{i}:decision')
            if forced is None:choices[i]=choose(v,mem,rng,self.mode,self.curious,self.social)
            else:
                from planner import forecast
                mem.observe(v);a=forced.get(i,'wait');choices[i]=(a,{'selected':a,'pred':forecast(v,mem,a)})
        order=active[:];random.Random(f'{self.seed}:{self.tick}:order').shuffle(order)
        applied={};events=[]
        for i in order:
            act,_=choices[i];ok,p,d,msg=self.apply(i,act)
            applied[i]=(ok,p,d,msg);events.append((i,p,act,ok))
        produced=[]
        for p in self.cycles:
            _,n=self.stock[p]
            self.cycles[p]=self.cycles[p]+1 if THRESHOLD<=n<CAP else 0
            if self.cycles[p]==PERIOD:
                self.stock[p]=('warehouse',n+1);self.production[p]+=1;self.cycles[p]=0;produced.append(p)
        self.tick+=1;records=[]
        for i in active:
            v=before[i];a,decision=choices[i];ok,p,d,msg=applied[i];after=sense(self,i,events)
            # Known own transfer and only local, witnessed transfers by the peer.
            changes=Counter({p:d})
            for j,q,other,success in after.events:
                if distance(v.pos,q)<=1 and success:
                    changes[q]+=int(other=='unload')-int(other in ('eat','load'))
            mem=self.memory[i];updates=observe_dynamics(mem,v,after,changes)
            transition=observe_transition(mem,v,after,a,ok,decision['pred']);mem.observe(after)
            if not self.agents[i]['alive']:mem.incident()
            records.append(dict(agent=i,action=a,ok=ok,origin=p,target=after.pos,order=order.index(i),
                        decision=decision,transition=transition,shared=msg,dynamics_evidence=updates))
        self.frame(records,produced)
        return True
    def frame(self,records,produced):
        if self.record:
            self.frames.append(dict(t=self.tick,agents=[dict(a) for a in self.agents],
                stock=[[p,k,n,self.cycles.get(p)] for p,(k,n) in sorted(self.stock.items())],
                events=records,produced=produced))
    def summary(self):
        balance=self.initial_total+100*sum(self.production.values())-self.total()-self.overflow-self.metabolism
        return dict(seed=self.seed,ticks=self.tick,mode=self.mode,curious=self.curious,social=self.social,
                 termination='limit' if self.tick>=self.limit and any(a['alive'] for a in self.agents) else 'death',
                 survival=[a['death'] or self.tick for a in self.agents], alive=[a['alive'] for a in self.agents],
                 actions=[dict(c) for c in self.tallies], deposits=[[[p,n] for p,n in sorted(c.items())] for c in self.deposits],
                 produced=[[p,n] for p,n in sorted(self.production.items())], eaten=self.eaten,
                 discarded_satiety=self.overflow,metabolism=self.metabolism,balance=balance,
                 feasibility=self.feasibility())
