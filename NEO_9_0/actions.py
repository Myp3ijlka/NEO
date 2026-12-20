"""Declared public interface; production and world layout are not here."""
SIZE=10
MAX_SAT=300
BAG=3
COST=15
DIR={'N':(0,-1),'E':(1,0),'S':(0,1),'W':(-1,0)}
ACT=tuple(DIR)+('eat','load','unload','inspect','wait','share')
def inside(p): return all(0<=v<SIZE for v in p)
def move(p,a): return tuple(x+y for x,y in zip(p,DIR[a]))
def distance(a,b): return abs(a[0]-b[0])+abs(a[1]-b[1])
def legal(p,bag,kind,amount,peer):
    yield from (a for a in DIR if inside(move(p,a)))
    if amount>0 and kind in ('source','warehouse'):
        yield 'eat'
        if bag<BAG: yield 'load'
    if kind=='warehouse' and amount<100 and bag: yield 'unload'
    yield 'inspect'
    yield 'wait'
    if peer: yield 'share'
