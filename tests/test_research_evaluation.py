from pathlib import Path
import sys,unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from chainshield.research.evaluation import bootstrap_pair
class ResearchEvaluationTests(unittest.TestCase):
 def test_identical_models_have_zero_paired_difference(self):
  r=bootstrap_pair(['a','b','a','b'],['a','a','a','b'],['a','a','a','b'],['g1','g1','g2','g2'],['a','b'],100)
  self.assertEqual(r['left_minus_right_macro_f1'],0);self.assertEqual(r['percentile_95_interval'],[0,0]);self.assertEqual(r['groups'],2)
 def test_better_model_positive_and_deterministic(self):
  args=(['a','b']*4,['a','b']*4,['b','a']*4,list('aabbccdd'),['a','b'],100)
  first=bootstrap_pair(*args);self.assertEqual(first,bootstrap_pair(*args));self.assertEqual(first['left_minus_right_macro_f1'],1)
 def test_unmatched_inputs_rejected(self):
  with self.assertRaises(ValueError):bootstrap_pair(['a'],[],['a'],['g'],['a'])
if __name__=='__main__':unittest.main()
