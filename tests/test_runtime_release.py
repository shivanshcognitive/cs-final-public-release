from pathlib import Path
from tempfile import TemporaryDirectory
from importlib.util import spec_from_file_location,module_from_spec
import unittest,json,hashlib
ROOT=Path(__file__).resolve().parents[1]
spec=spec_from_file_location('release_builder_tested',ROOT/'scripts/build_runtime_release.py');builder=module_from_spec(spec);spec.loader.exec_module(builder)
class ReleasePackagingTests(unittest.TestCase):
 def setUp(self):
  self.parent=ROOT/'artifacts/deployment/release-v1/testscratch';self.parent.mkdir(parents=True,exist_ok=True);self.temp=TemporaryDirectory(dir=self.parent);self.directory=Path(self.temp.name).resolve();self.directory.relative_to(self.parent.resolve());self.addCleanup(self.temp.cleanup)
 def test_relative_paths_stay_in_root(self):self.assertEqual(builder.safe_path(self.directory,'a/b'),self.directory/'a/b')
 def test_windows_separators_normalize(self):self.assertEqual(builder.safe_path(self.directory,'a\\b'),self.directory/'a/b')
 def test_traversal_and_absolute_paths_rejected(self):
  for value in ['../escape','C:\\escape','/escape','..\\escape','x/../../escape']:
   with self.assertRaises(ValueError):builder.safe_path(self.directory,value)
 def test_invalid_paths_rejected(self):
  for value in ['',None,'x\x00y']:
   with self.assertRaises(ValueError):builder.safe_path(self.directory,value)
 def manifest(self):
  path=self.directory/'a.txt';path.write_bytes(b'original');manifest={'release_id':'test','files':{'a.txt':{'bytes':8,'sha256':builder.file_sha(path)}}};(self.directory/'runtime-manifest.json').write_text(json.dumps(manifest));return path
 def test_manifest_hashes_verified(self):self.manifest();self.assertEqual(builder.verify_tree(self.directory)['files_verified'],1)
 def test_same_size_tampering_rejected(self):
  path=self.manifest();path.write_bytes(b'tampered')
  with self.assertRaises(ValueError):builder.verify_tree(self.directory)
 def test_missing_file_rejected(self):
  self.manifest();manifest=json.loads((self.directory/'runtime-manifest.json').read_text());manifest['files']['missing.txt']=manifest['files'].pop('a.txt');(self.directory/'runtime-manifest.json').write_text(json.dumps(manifest))
  with self.assertRaises(ValueError):builder.verify_tree(self.directory)
 def test_manifest_cannot_escape_root(self):
  (self.directory/'runtime-manifest.json').write_text(json.dumps({'release_id':'bad','files':{'../outside':{'bytes':1,'sha256':'a'}}}))
  with self.assertRaises(ValueError):builder.verify_tree(self.directory)
 def test_scanner_records_only_value_hash_not_secret(self):
  value='sk-or-v1-'+'a'*40;(self.directory/'sample.txt').write_text(value);scan=builder.scan_files(self.directory,['sample.txt']);self.assertEqual(len(scan['credential_pattern_findings']),1);self.assertNotIn(value,json.dumps(scan));self.assertEqual(scan['credential_pattern_findings'][0]['matched_value_sha256'],hashlib.sha256(value.encode()).hexdigest())
 def test_scanner_flags_binary_scope_without_claiming_text_scan(self):
  (self.directory/'model.joblib').write_bytes(b'not-a-real-model');scan=builder.scan_files(self.directory,['model.joblib']);self.assertEqual(scan['binary_or_image_only_not_text_scanned'],['model.joblib'])
 def test_duplicate_contents_share_scan_but_keep_each_path(self):
  value='hf_'+'A'*40
  for name in ['a.txt','b.txt']:(self.directory/name).write_text(value)
  scan=builder.scan_files(self.directory,['a.txt','b.txt']);self.assertEqual(scan['unique_text_contents_scanned'],1);self.assertEqual({row['path'] for row in scan['credential_pattern_findings']},{'a.txt','b.txt'})
 def test_linux_requirements_pin_cpu_and_model_libraries(self):
  content=builder.requirements(ROOT);self.assertIn('torch @ https://download-r2.pytorch.org/whl/cpu/',content);self.assertIn('#sha256=',content);self.assertIn('numpy==2.5.4',content);self.assertIn('scikit-learn==1.9.1',content);self.assertNotIn('nvidia-',content)
 def test_metadata_closure_has_no_missing_dependencies(self):
  closure=json.loads((ROOT/'artifacts/deployment/release-v1/linux-dependency-closure.json').read_text());self.assertEqual(closure['missing_wheels'],[]);self.assertEqual(closure['dependency_problems'],[])
 def test_inventory_excludes_raw_data_secrets_and_environments(self):
  policy=json.loads((ROOT/builder.POLICY).read_text());files=builder.collect(ROOT,policy);self.assertTrue(all(not any(part.startswith('.venv') for part in Path(name).parts) and 'secrets.toml' not in name for name in files));self.assertEqual([x for x in files if x.startswith('data/')],['data/demo/dataset-replay.v1.json'])
 def test_all_actual_runtime_reads_are_in_inventory(self):
  policy=json.loads((ROOT/builder.POLICY).read_text());files=set(builder.collect(ROOT,policy));trace=json.loads((ROOT/'artifacts/deployment/release-v1/source-runtime-probe.json').read_text());self.assertEqual(set(trace['read_files'])-files,set())
 def test_project_code_and_notebooks_included_workshop_notebooks_held(self):
  policy=json.loads((ROOT/builder.POLICY).read_text());files=builder.collect(ROOT,policy);self.assertTrue(any(x.startswith('notebooks/') and x.endswith('.ipynb') for x in files));self.assertFalse(any(x.startswith('reference-files/') and x.endswith('.ipynb') for x in files))
 def test_existing_output_not_overwritten(self):
  directory=ROOT/'deployment/streamlit-release'
  if not directory.exists():self.skipTest('Final output refusal verified after staging')
  with self.assertRaises(ValueError):builder.build(ROOT)

 def test_verified_image_payload_mask_does_not_hide_text_keys(self):
  from PIL import Image
  from io import BytesIO
  import base64
  stream=BytesIO();Image.new('RGB',(1,1),'green').save(stream,format='PNG');image=base64.b64encode(stream.getvalue()).decode();key='sk-or-v1-'+'a'*40;masked,images=builder.mask_binary_images('<img src="data:image/png;base64,'+image+'">'+key);self.assertEqual(len(images),1);self.assertIn(key,masked);self.assertNotIn(image,masked)
 def test_invalid_image_payload_is_not_exempted(self):
  value='data:image/png;base64,invalid';masked,images=builder.mask_binary_images(value);self.assertEqual(masked,value);self.assertEqual(images,[])

 def test_staged_checkout_preserves_frozen_file_bytes(self):
  target=ROOT/'deployment/streamlit-release'
  if not target.exists():self.skipTest('Candidate not built')
  self.assertEqual((target/'.gitattributes').read_bytes(),b'* -text\n')
 def test_linux_workflow_is_manual_only_and_actions_pinned(self):
  import yaml,re
  target=ROOT/'deployment/streamlit-release/.github/workflows/verify-release.yml'
  if not target.exists():self.skipTest('Candidate not built')
  data=yaml.safe_load(target.read_text());self.assertEqual(set(data['on']),{'workflow_dispatch'})
  for step in data['jobs']['runtime']['steps']:
   if 'uses' in step:self.assertRegex(step['uses'],r'@([0-9a-f]{40})$')
