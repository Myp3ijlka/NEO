"""User entry point: GUI, lineage, or independent paired controls."""
import argparse,csv
from pathlib import Path
from storage import Repository,Lock,save,read,VERSION
from world import World
DEFAULT_OUT=Path(__file__).resolve().parent/'output_v90'
def advance(w,batch=1):
    for _ in range(batch):
        if not w.step():break
    return w.done
def pilot(path,count,limit,snapshot=None):
    specs=(('full','planner',True,True),('reactive','reactive',True,True),
           ('no_curiosity','planner',False,True),('no_social','planner',True,False),
           ('random','random',False,False))
    rows=[]
    states=None
    if snapshot is not None:
        saved=read(snapshot)
        if saved.get('version') not in ('8.0','8.1',VERSION) or len(saved.get('agents',[]))!=2:
            raise ValueError('The frozen comparison requires a NEO 8.0 or 8.1 memory.json.')
        states=saved['agents']
        specs=specs+(('frozen_start','planner',True,True),)
    for seed in range(8100000,8100000+count):
        for label,mode,curious,social in specs:
            w=World(seed,states=states if label=='frozen_start' else None,limit=limit,
                    mode=mode,curious=curious,social=social,record=False)
            while w.step():pass
            s=w.summary()
            if s['balance']:raise AssertionError(s)
            rows.append(dict(condition=label,**s))
        print(f'paired seed {seed}: {len(specs)} conditions',flush=True)
    path=Path(path);path.mkdir(parents=True,exist_ok=True)
    save(path/'paired.json',{'seeds':count,'horizon':limit,'initial_memory':'empty independently per run, except frozen_start if present',
                             'snapshot_lives':None if states is None else [m['lives'] for m in states],'rows':rows})
    with (path/'paired.csv').open('w',newline='',encoding='utf-8') as f:
        out=csv.writer(f);out.writerow(['seed','condition','neo_ticks','anderson_ticks','production','producing_sites','end','feasibility'])
        for r in rows:out.writerow([r['seed'],r['condition'],*r['survival'],sum(n for _,n in r['produced']),
                                  len(r['produced']),r['termination'],r['feasibility']['indefinite_pair']])
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=['gui','life','pilot'])
    p.add_argument('--out',type=Path)
    p.add_argument('--count',type=int)
    p.add_argument('--limit',type=int)
    p.add_argument('--seed',type=int)
    p.add_argument('--import-v80',type=Path,help='optional path to an existing output_v80 directory')
    p.add_argument('--snapshot',type=Path,help='optional NEO 8.0/8.1 memory.json for the paired frozen-start control')
    a=p.parse_args()
    if a.limit is None:a.limit=250 if a.command=='pilot' else 3000
    if a.limit<1 or (a.count is not None and a.count<1):p.error('limit and count must be positive')
    source=a.import_v80 if a.import_v80 is not None else (DEFAULT_OUT.parent/'output_v81' if a.out is None else None)
    if a.command=='gui':
        from gui import main
        main(a.out or DEFAULT_OUT,a.limit,source)
    elif a.command=='pilot':pilot(a.out or DEFAULT_OUT/'controls',a.count or 12,a.limit,a.snapshot)
    else:
        repo=Repository(a.out or DEFAULT_OUT)
        with Lock(repo.path):
            if source is not None:repo.initialize_from_v80(source)
            for i in range(a.count or 1):
                w,s=repo.start(None if a.seed is None else a.seed+i,a.limit)
                try:
                    while w.step():
                        if w.tick%25==0:repo.mark(w,s)
                except KeyboardInterrupt:
                    repo.mark(w,s);return
                f=repo.commit(w,s); print(f'{f.name}: {w.summary()["survival"]}',flush=True)
if __name__=='__main__':main()
