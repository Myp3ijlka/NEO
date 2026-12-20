import unittest,tempfile,random
from pathlib import Path
from cognition import fit,estimate
from storage import Repository,read
from memory import Memory
from planner import choose
from perception import View
class Nine(unittest.TestCase):
 def test_learn_arbitrary_split(self):
  m=fit({'x:2':[0,1000],'x:5':[0,1000],'x:7':[200,1000],'x:9':[200,1000]},'x')
  self.assertEqual(m[1],7);self.assertGreater(estimate(m,8)[0],estimate(m,4)[0])
 def test_empty(self):self.assertIsNone(fit({},'x'))
 def test_migration(self):
  source=Path(__file__).parent/'output_v81';old=read(source/'memory.json')
  with tempfile.TemporaryDirectory() as d:
   r=Repository(d);self.assertTrue(r.initialize_from_v80(source));s=r.state();self.assertEqual(s['number'],old['number']);self.assertEqual(s['agents'][0]['production'],old['agents'][0]['production']);self.assertEqual(s['lineage']['source_version'],'8.1')
   w,spec=r.start(limit=2);self.assertEqual(spec['number'],old['number']+1)
   while w.step():pass
   r.commit(w,spec);self.assertEqual(r.state()['number'],old['number']+1)
 def test_plan_reconsidered(self):
  m=Memory();m.plan=('E','eat');m.plan_tick=0
  v=View(1,(0,0),150,0,(((0,0),'empty',0),((1,0),'empty',0)),())
  a,d=choose(v,m,random.Random(1));self.assertEqual(d['previous_plan'],('E','eat'));self.assertTrue(all('eat' not in route for row in d['candidates'] for route in row['routes']))
