"""Regression checks for calibration and the sealed-test gate."""
import importlib.util,json,tempfile,unittest
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("research_closeout",ROOT/"scripts/research_closeout.py")
engine=importlib.util.module_from_spec(spec);spec.loader.exec_module(engine)
SOURCE=ROOT/"artifacts/research-v2/local_runs/cpu_research_v2_20261114T155629Z/workspace"
class CloseoutTests(unittest.TestCase):
 def test_decision_labels_can_be_preserved_for_probability_calibration(self):
  m=engine.metrics([0,1],np.array([[.2,.8],[.7,.3]]),[0,1],predicted=[0,1])
  self.assertEqual(m["accuracy"],1.0);self.assertGreater(m["log_loss"],0)
 def test_identity_preserves_probabilities(self):
  p=np.array([[.2,.8],[.7,.3]])
  np.testing.assert_array_equal(engine.apply_calibration(p,{"method":"identity"}),p)
 def test_binary_sigmoid_orientation_and_row_sums(self):
  p=np.array([[.1,.9],[.8,.2],[.2,.8],[.9,.1]]*8);y=np.array(["yes","no","yes","no"]*8)
  fitted=engine.sigmoid_fit(p,y,["no","yes"]);out=engine.apply_calibration(p,fitted)
  self.assertTrue(np.isfinite(out).all());np.testing.assert_allclose(out.sum(axis=1),1)
  self.assertTrue((out.argmax(axis=1)==np.array([1,0,1,0]*8)).all())
 def test_multiclass_extremes_stay_finite_normalized(self):
  p=np.array([[1.,0,0],[0,1,0],[0,0,1]]*5);y=np.array(["a","b","c"]*5)
  out=engine.apply_calibration(p,engine.sigmoid_fit(p,y,["a","b","c"]))
  self.assertTrue(np.isfinite(out).all());np.testing.assert_allclose(out.sum(axis=1),1)
 def test_missing_calibration_class_rejected(self):
  with self.assertRaises(ValueError):engine.sigmoid_fit(np.array([[.8,.2],[.7,.3]]),["a","a"],["a","b"])
 def test_test_access_rejected_before_data_read(self):
  with tempfile.TemporaryDirectory(dir=ROOT/".tmp") as folder:
   engine.write(Path(folder)/"protocol.json",{"models":[]})
   worker=engine.Closeout(ROOT,SOURCE,folder)
   with self.assertRaises(PermissionError):worker.load({"dataset":"dataco","task":"shipment_late_risk"},("test",))
 def test_freeze_detects_modified_bound_file(self):
  with tempfile.TemporaryDirectory(dir=ROOT/".tmp") as folder:
   folder=Path(folder);engine.write(folder/"protocol.json",{"models":[]})
   item=folder/"bound.txt";item.write_text("original")
   engine.write(folder/"freeze.json",{"test_results_seen_before_freeze":False,"file_sha256":{str(item.relative_to(ROOT)):engine.sha(item)}})
   worker=engine.Closeout(ROOT,SOURCE,folder);worker.verify_freeze();item.write_text("changed")
   with self.assertRaises(ValueError):worker.verify_freeze()
 def test_evidence_cannot_be_overwritten(self):
  with tempfile.TemporaryDirectory(dir=ROOT/".tmp") as folder:
   p=Path(folder)/"evidence.json";engine.write(p,{"a":1});engine.write(p,{"a":1})
   with self.assertRaises(ValueError):engine.write(p,{"a":2})
if __name__=="__main__":unittest.main()

