from pathlib import Path
import sys,json,unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from chainshield.research.eda import build_profiles
class DatasetSplitTests(unittest.TestCase):
 def profile(self,dataset,canonical,manifest=None):
  seen=[]
  def read(path):
   seen.append(path)
   self.assertEqual(path.parent.name,dataset)
   return canonical if path.name=='canonical.csv' else (manifest or [])
  config={'ml':{'numeric_features':['x'],'categorical_features':['mode']}}
  with patch('chainshield.research.eda.rows',side_effect=read),patch('chainshield.research.eda.verified_bundle',return_value={}),patch('chainshield.research.eda.digest',return_value='fixture'),patch.object(Path,'read_text',return_value=json.dumps(config)):
   result=build_profiles(ROOT,prepared_root=ROOT/'data/fixture',datasets=(dataset,))
  self.assertTrue(seen);return result
 def test_dataco_never_reads_text_datasets(self):
  rows=[{'split':'train','eligible':'1','x':'2','mode':'a','label':str(i),'order_date':'2020-01-01'} for i in (0,1)]
  result=self.profile('dataco',rows)
  self.assertEqual(set(result['datasets']),{'dataco'});self.assertEqual(result['text_tasks'],{})
 def test_india_nepal_never_reads_other_datasets(self):
  rows=[{'split':'train','eligible':'1','task':'disaster_type','record_id':'1','group_id':'g','text':'earthquake rescue','label':'earthquake','collection':'india'}]
  result=self.profile('india_nepal',rows)
  self.assertFalse(result['datasets']);self.assertEqual(set(result['text_tasks']),{'india_nepal/disaster_type'})
 def test_crisismmd_reads_only_its_shared_tasks(self):
  canonical=[{'tweet_id':'1','text_normalized':'Flood rescue','event_name':'event'}]
  manifest=[{'split':'train','eligible':'1','view':'shared','task':task,'record_id':'1','group_id':'g','label':label} for task,label in [('informative','informative'),('humanitarian','rescue')]]
  result=self.profile('crisismmd',canonical,manifest)
  self.assertEqual(set(result['text_tasks']),{'crisismmd/informative','crisismmd/humanitarian'})
 def test_empty_dataset_selection_rejected(self):
  with self.assertRaises(ValueError):build_profiles(ROOT,datasets=())
if __name__=='__main__':unittest.main()
