import copy, json, random,tempfile,unittest
from pathlib import Path
from actions import COST,legal
from world import World
from memory import fresh,Memory
from planner import choose,DEPTH,WIDTH
from perception import sense
from storage import Repository,Lock,read
from experiment import advance,pilot
class Tests(unittest.TestCase):
    def one(self):
        w=World(11,limit=60)
        w.agents[1].update(alive=False,death=0)
        w.agents[0].update(pos=(0,0),sat=150,bag=0)
        w.stock={(0,0):('source',3)}
        w.cycles={};w.initial_total=w.total()
        return w
    def test_seed_no_overlaps_and_distributions(self):
        mixed=set()
        for seed in range(25):
            w=World(seed);other=World(seed)
            self.assertEqual(w.stock,other.stock)
            self.assertEqual(len(w.stock),16)
            self.assertEqual(len({*w.stock,*(a['pos'] for a in w.agents)}),18)
            self.assertEqual(sorted(n for k,n in w.stock.values() if k=='warehouse'),[0,1,2,3])
            self.assertTrue(all(1<=n<=20 for k,n in w.stock.values() if k=='source'))
            mixed.add(tuple(w.stock[p][1] for p in sorted(w.cycles)))
        self.assertGreater(len(mixed),10)
    def test_eat_load_no_auto_unpack_move_same_cost(self):
        w=self.one()
        w.step({0:'eat'});self.assertEqual(w.agents[0]['sat'],235);self.assertEqual(w.agents[0]['bag'],0)
        w.step({0:'load'});self.assertEqual(w.agents[0]['sat'],220);self.assertEqual(w.agents[0]['bag'],1)
        w.step({0:'E'});self.assertEqual(w.agents[0]['sat'],205);self.assertEqual(w.agents[0]['bag'],1)
        w.step({0:'eat'});self.assertEqual(w.agents[0]['sat'],190);self.assertEqual(w.agents[0]['bag'],1)
        self.assertEqual(w.summary()['balance'],0)
    def test_unload_is_opt_in_and_shared_food(self):
        w=self.one();w.agents[0]['bag']=1
        w.stock[(0,0)]=('warehouse',2);w.cycles={(0,0):0}
        w.step({0:'wait'})
        self.assertEqual(w.stock[(0,0)][1],2);self.assertEqual(w.agents[0]['bag'],1)
        w.step({0:'unload'})
        self.assertEqual(w.stock[(0,0)][1],3);self.assertEqual(w.agents[0]['bag'],0)
        w.agents[1].update(alive=True,pos=(0,0),sat=150)
        w.step({0:'wait',1:'load'})
        self.assertEqual(w.stock[(0,0)][1],2);self.assertEqual(w.agents[1]['bag'],1)
    def test_conflict_for_one_item(self):
        w=self.one();w.agents[1].update(alive=True,sat=150,pos=(0,0))
        w.stock={(0,0):('source',1)};w.initial_total=w.total()
        w.step({0:'load',1:'load'})
        self.assertEqual([0,1],sorted(a['bag'] for a in w.agents))
        self.assertEqual(w.stock[(0,0)][1],0)
        self.assertEqual(w.summary()['balance'],0)
        self.assertEqual([0,1],sorted(e['order'] for e in w.frames[-1]['events']))
    def test_no_rescue_from_bag(self):
        w=self.one();w.agents[0].update(sat=15,bag=3,pos=(1,1))
        w.initial_total=w.total()
        w.step({0:'eat'})
        self.assertFalse(w.agents[0]['alive']);self.assertEqual(w.agents[0]['bag'],3)
        self.assertEqual(w.summary()['balance'],0)
    def test_production_and_interruption(self):
        w=self.one();w.agents[0]['sat']=300
        w.stock={(0,0):('warehouse',3)};w.cycles={(0,0):0};w.initial_total=w.total()
        self.assertEqual(w.memory[0].data['production'],{})
        for _ in range(9):w.step({0:'wait'})
        self.assertEqual(w.stock[(0,0)][1],3)
        w.step({0:'wait'});self.assertEqual(w.stock[(0,0)][1],4)
        self.assertEqual(w.memory[0].data['production']['warehouse:3'],[1,10])
        self.assertEqual(w.summary()['balance'],0)
        w.stock[(0,0)]=('warehouse',2);w.cycles[(0,0)]=9
        w.step({0:'wait'});self.assertEqual(w.cycles[(0,0)],0)
    def test_spill_from_eating_at_cap_accounted(self):
        w=self.one();w.agents[0]['sat']=280;w.initial_total=w.total()
        w.step({0:'eat'})
        self.assertEqual(w.overflow,80);self.assertEqual(w.summary()['balance'],0)
    def test_no_oracle(self):
        w=World(51);w2=World(51);v=sense(w,0)
        hidden=next(p for p in w2.cells if p not in {q for q,_,_ in v.cells})
        w2.stock[hidden]=('warehouse',52);w2.cycles[hidden]=9
        self.assertEqual(v,sense(w2,0))
        self.assertEqual(choose(v,w.memory[0],random.Random(42)),
                         choose(sense(w2,0),w2.memory[0],random.Random(42)))
        self.assertEqual(w.memory[1].data,fresh())
    def test_all_legal_root_candidates_and_budget(self):
        w=self.one();w.agents[0].update(bag=1)
        w.stock[(0,0)]=('warehouse',2)
        v=sense(w,0);_,d=choose(v,w.memory[0],random.Random(5))
        self.assertEqual(set(x['action'] for x in d['candidates']),set(legal((0,0),1,'warehouse',2,False)))
        self.assertTrue(all(len(p)<=DEPTH for x in d['candidates'] for p in x['routes']))
        self.assertEqual(d['width'],WIDTH)
        self.assertIn('unload',[row['action'] for row in d['candidates']])
    def test_share_provenance(self):
        w=self.one();w.agents[1].update(alive=True,sat=150,pos=(0,0))
        w.memory[0].data['production']['warehouse:3']=[1,10]
        w.step({0:'share',1:'wait'})
        self.assertEqual(w.memory[1].data['inbox']['0|warehouse:3'],[1,10])
        self.assertNotIn('warehouse:3',w.memory[1].data['production'])
    def test_same_speed_independent(self):
        a=World(97,limit=32);b=World(97,limit=32);c=World(97,limit=32,record=False)
        while not advance(a,1):pass
        while not advance(b,16):pass
        while c.step():pass
        self.assertEqual(a.frames,b.frames)
        self.assertEqual(a.summary(),c.summary())
        self.assertEqual(a.summary()['balance'],0)
    def test_recovery_and_replay(self):
        with tempfile.TemporaryDirectory() as p:
            repo=Repository(p);w,spec=repo.start(seed=33,limit=35)
            advance(w,13);repo.mark(w,spec)
            again,s2=repo.start(seed=888,limit=100)
            self.assertEqual(again.frames,w.frames)
            while w.step():pass
            while again.step():pass
            self.assertEqual(again.frames,w.frames)
            file=repo.commit(again,s2);arch=read(file)
            self.assertEqual(arch['summary']['balance'],0)
            repo.memfile.unlink()
            self.assertEqual(repo.state()['agents'][0]['lives'],1)
            w3,_=repo.start(limit=25)
            self.assertEqual(w3.memory[0].data,arch['after']['agents'][0])
            self.assertEqual(w3.memory[0].map,{})
            self.assertIsNot(w3.memory[0].data,w3.memory[1].data)
    def test_death_archived_independently(self):
        w=self.one();w.agents[0]['sat']=15;w.step({0:'wait'})
        self.assertEqual(len(w.memory[0].data['incidents']),1)
        self.assertEqual(len(w.memory[1].data['incidents']),0)
    def test_lock(self):
        with tempfile.TemporaryDirectory() as p:
            with Lock(p),self.assertRaises((RuntimeError,FileExistsError)):
                with Lock(p):pass
            with Lock(p):self.assertTrue((Path(p)/'session.lock').exists())
    def test_paired_cli_data(self):
        with tempfile.TemporaryDirectory() as p:
            pilot(p,1,4); data=read(Path(p)/'paired.json')
            self.assertEqual(len(data['rows']),5);self.assertEqual(len({r['seed'] for r in data['rows']}),1)
            self.assertTrue(all(r['balance']==0 for r in data['rows']))
    def test_gui_batches_and_series_without_display(self):
        from gui import App
        class FakeRoot:
            def title(self,s): self.last=s
        with tempfile.TemporaryDirectory() as p:
            app=App.__new__(App);app.repo=Repository(p);app.limit=5
            app.world,app.spec=app.repo.start(limit=5)
            app.root=FakeRoot();app.left=2;app.play=True;app.select_latest=lambda:None
            app.batch(1);self.assertEqual(app.world.tick,1)
            app.batch(16);self.assertEqual(app.world.tick,0);self.assertEqual(app.left,1)
            app.batch(16);self.assertFalse(app.play);self.assertIsNone(app.world)
            self.assertEqual(len(app.repo.files()),2)
    def test_frozen_comparison_does_not_change_snapshot(self):
        from storage import save
        with tempfile.TemporaryDirectory() as p:
            snapshot=Path(p)/'memory.json'
            save(snapshot,{'version':'8.0','agents':[fresh(),fresh()]})
            saved=snapshot.read_bytes()
            pilot(Path(p)/'paired',1,3,snapshot)
            self.assertEqual(snapshot.read_bytes(),saved)
            self.assertEqual(len(read(Path(p)/'paired'/'paired.json')['rows']),6)
