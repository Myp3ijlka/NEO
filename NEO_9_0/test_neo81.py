"""Focused 8.1 regressions, distinct from the original 8.0 test suite."""
import json,copy,random,tempfile,unittest
from pathlib import Path
from actions import COST
from perception import View,sense
from planner import choose,DEPTH
from curiosity import safety,value
from learning import delayed_risk,intervention_rate
from memory import Memory,fresh
from storage import Repository,save,read
from world import World
class PatchTests(unittest.TestCase):
    def make_view(self,sat,bag,cells):
        return View(0,(0,0),sat,bag,tuple(cells),())
    def test_long_route_tight_budget(self):
        m=Memory();m.map[(7,3)]=('source',6,0)
        v=self.make_view(165,0,[((0,0),'empty',0),((1,0),'empty',0),((0,1),'empty',0)])
        a,d=choose(v,m,random.Random(1),curious=False)
        self.assertIn(a,('E','S'));self.assertGreater(DEPTH,10)
        bite=d['candidates'][0]['parts'][0]['first_bite']
        self.assertEqual(tuple(bite['cell']),(7,3))
        self.assertEqual(bite['cost_before_bite'],1.5)
        self.assertEqual(bite['sat_before_bite'],.15)
    def test_bag_needs_reachable_unload_and_eat(self):
        m=Memory()
        v=self.make_view(45,1,[((0,0),'empty',0),((1,0),'warehouse',0),((0,1),'empty',0)])
        a,d=choose(v,m,random.Random(1),curious=False)
        self.assertEqual(a,'E')
        self.assertEqual(tuple(d['candidates'][0]['routes'][0][:3]),('E','unload','eat'))
        self.assertEqual(d['candidates'][0]['parts'][0]['first_bite']['sat_before_bite'],.15)
    def test_no_fake_eating_from_bag_when_unreachable(self):
        m=Memory();m.map[(2,0)]=('warehouse',0,0)
        v=self.make_view(30,1,[((0,0),'empty',0),((1,0),'empty',0),((0,1),'empty',0)])
        _,d=choose(v,m,random.Random(1))
        self.assertTrue(all('eat' not in x for row in d['candidates'] for x in row['routes']))
    def test_dynamic_information_suppressed_by_hunger(self):
        m=Memory();m.map[(0,0)]=('source',4,0)
        h=self.make_view(15,0,[((0,0),'source',4)])
        s=self.make_view(285,0,[((0,0),'source',4)])
        self.assertLess(safety(h,m),safety(s,m))
        self.assertLess(value(m,(0,0),'inspect','source',4,0,6,True,safety(h,m),1),
                        value(m,(0,0),'inspect','source',4,0,6,True,safety(s,m),1))
    def test_delayed_gain_observed_not_preloaded(self):
        w=World(11,limit=20);w.agents[1].update(alive=False,death=0)
        w.agents[0].update(pos=(0,0),sat=300,bag=1)
        w.stock={(0,0):('warehouse',2)};w.cycles={(0,0):0}
        m=w.memory[0]
        self.assertFalse(m.data['timing']);self.assertFalse(m.data['effects'])
        w.step({0:'unload'})
        for _ in range(9):w.step({0:'wait'})
        self.assertEqual(m.data['effects']['warehouse:2:1'],[1,10])
        self.assertEqual(m.data['timing']['warehouse:3:intervention:10'],[1,1])
        self.assertGreater(intervention_rate(m,'warehouse',3,2,1),intervention_rate(m,'warehouse',2,2,0))
    def test_lost_observation_does_not_infer_timer(self):
        w=World(6,limit=20);w.agents[1].update(alive=False,death=0)
        w.agents[0].update(pos=(0,0),sat=300,bag=1)
        w.stock={(0,0):('warehouse',2)};w.cycles={(0,0):0}
        w.step({0:'unload'});w.step({0:'E'});w.step({0:'E'})
        self.assertNotIn((0,0),w.memory[0].phase)
    def test_delayed_death_and_survival_exposures(self):
        w=World(11,limit=22);w.agents[1].update(alive=False,death=0)
        w.agents[0].update(pos=(0,0),sat=150,bag=0);w.stock={};w.cycles={}
        for _ in range(10):w.step({0:'wait'})
        values=w.memory[0].data['delayed'].values()
        self.assertEqual(sum(v[1] for v in values),10)
        self.assertEqual(sum(v[0] for v in values),8)
        self.assertEqual(len(w.memory[0].data['incidents']),1)
    def test_unfinished_risk_windows_are_censored(self):
        w=World(11,limit=3);w.agents[1].update(alive=False,death=0)
        for _ in range(3):w.step({0:'wait'})
        self.assertFalse(w.memory[0].data['delayed'])
    def test_old_incident_is_bounded_prior(self):
        m=Memory(fresh())
        m.data['incidents']=[[{'here':['empty',0],'action':'E','prediction':{'sat':60}}]*4]
        m=Memory(m.data)
        v=self.make_view(75,0,[((0,0),'empty',0)])
        prob,n,prior=delayed_risk(m,v,'E')
        self.assertEqual(n,0);self.assertGreater(prior,0);self.assertLessEqual(prob,.12)
    def test_migration_separate_history_and_recovery(self):
        with tempfile.TemporaryDirectory() as d:
            old=Path(d)/'output_v80';new=Path(d)/'output_v81';old.mkdir()
            a=fresh();b=fresh();a['lives']=b['lives']=1103
            a['production']['warehouse:3']=[2,20];b['production']['warehouse:4']=[1,10]
            original={'version':'8.0','number':1103,'agents':[a,b],'series':[]}
            save(old/'memory.json',original);before=(old/'memory.json').read_bytes()
            repo=Repository(new);self.assertTrue(repo.initialize_from_v80(old))
            self.assertFalse(repo.initialize_from_v80(old))
            w,s=repo.start(limit=3);self.assertEqual(s['number'],1104)
            self.assertEqual(w.memory[0].data['production'],a['production'])
            self.assertEqual(w.memory[1].data['production'],b['production'])
            self.assertEqual(w.memory[0].map,{})
            self.assertEqual(w.memory[0].data['timing'],{})
            while w.step():pass
            f=repo.commit(w,s);self.assertEqual(f.name,'life_001104.json.gz')
            self.assertEqual(repo.state()['series'][0]['number'],1104)
            self.assertEqual(repo.state()['lineage']['source_lives'],1103)
            self.assertEqual((old/'memory.json').read_bytes(),before)
            self.assertEqual(repo.state()['agents'][0]['lives'],1104)
    def test_refuse_source_running(self):
        with tempfile.TemporaryDirectory() as d:
            old=Path(d)/'output_v80';old.mkdir();(old/'session.lock').write_text('123')
            with self.assertRaises(ValueError):Repository(Path(d)/'output_v81').initialize_from_v80(old)
if __name__=='__main__':unittest.main()
