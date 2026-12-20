"""Policy sees immutable local snapshots, not the environment instance."""
from dataclasses import dataclass
from actions import distance
@dataclass(frozen=True)
class View:
    tick:int
    pos:tuple
    sat:int
    bag:int
    cells:tuple
    peers:tuple
    events:tuple=()
    @property
    def here(self):
        return next((k,n) for p,k,n in self.cells if p==self.pos)
def sense(world,i,events=(),radius=None):
    a=world.agents[i]
    p=a['pos']
    radius=(2 if a['wide'] else 1) if radius is None else radius
    cells=tuple((q,*world.stock.get(q,('empty',0))) for q in world.cells if distance(p,q)<=radius)
    peers=tuple((j,b['pos']) for j,b in enumerate(world.agents)
                if i!=j and b['alive'] and distance(p,b['pos'])<=radius)
    # No backpack or satiety of another agent and no unseen events.
    seen=tuple((j,at,act,ok) for j,at,act,ok in events if j!=i and distance(p,at)<=radius)
    return View(world.tick,p,a['sat'],a['bag'],cells,peers,seen)
