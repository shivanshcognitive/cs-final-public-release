from pathlib import Path
import sys,unittest,json
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from chainshield.research.experiments import inner_indices,candidates,winner
class ExperimentTests(unittest.TestCase):
 def test_whole_dates_and_future_validation(self):
  rows=[{'order_date':f'2020-01-{day:02d}','label':str(label)} for day in range(1,11) for label in (0,1)]
  fit,valid=inner_indices(rows,'dataco')
  self.assertEqual(len(valid),4)
  self.assertLess(max(rows[i]['order_date'] for i in fit),min(rows[i]['order_date'] for i in valid))
 def test_group_isolation(self):
  rows=[{'group_id':str(g),'label':str(label)} for g in range(100) for label in (0,1)]
  fit,valid=inner_indices(rows,'text')
  self.assertFalse({rows[i]['group_id'] for i in fit}&{rows[i]['group_id'] for i in valid})
  self.assertEqual((fit,valid),inner_indices(rows,'text'))
 def test_missing_label_coverage_stops(self):
  with self.assertRaises(ValueError):inner_indices([{'order_date':'2020-01-01','label':'rare'}],'dataco')
 def test_bounded_counts_unique(self):
  p=json.loads((ROOT/'configs/research-v2/experiment-protocol.json').read_text())
  for dataset,count in [('dataco',24),('india_nepal',8),('crisismmd',16)]:
   specs=list(candidates(p,dataset));self.assertEqual(len(specs),count);self.assertEqual(len({s['id'] for s in specs}),count)
 def test_tie_prefers_control_and_rejects_failures(self):
  def result(v,f,status='success'):return {'candidate':{'variant':v,'kind':'text','C':1,'id':v},'macro_f1':f,'dimension':50,'status':status}
  self.assertEqual(winner([result('control',.800),result('url_mentions',.801)])['candidate']['variant'],'control')
  self.assertEqual(winner([result('control',.9,'failed'),result('url_mentions',.8)])['candidate']['variant'],'url_mentions')
if __name__=='__main__':unittest.main()
