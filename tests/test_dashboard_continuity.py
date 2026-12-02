from pathlib import Path
from copy import deepcopy
import unittest,json
from chainshield.dashboard.release.continuity import *
from chainshield.dashboard.v4.catalog import load_catalog,create_board,analyze_source,save_mission,build_request
from chainshield.dashboard.v3.operations import set_links,planning_input,review_stage
from chainshield.agents.missions import MissionWorkflow,prepare_plan
from test_dashboard_v2 import ExtendedFixture
from test_agent_missions import FixtureWorkflow
ROOT=Path(__file__).resolve().parents[1]
def investigation():
 manifest,digest=load_catalog(ROOT,'Dataset replay');board=analyze_source(ExtendedFixture(),create_board(manifest,digest,'Dataset replay'));identifier=board['shipments'][0]['order_id'];ids=[next(x['signal_id'] for x in board['signals'] if x['dataset']==dataset) for dataset in ['india_nepal','crisismmd']];board=set_links(board,identifier,ids,'hypothetical');scenario=planning_input(board,identifier,budget='750',actions=['CARRIER_CONFIRMATION','EXPEDITED_REVIEW'],contacts=['carrier'],operations=True);request,refs,source=build_request(board,identifier,ids,'What carrier checks support road transport planning?',scenario);plan=prepare_plan('Shipment investigation',request,source);response=MissionWorkflow(FixtureWorkflow()).invoke(plan,plan['plan_sha256'],references=refs).to_dict();board=save_mission(board,identifier,response);board=review_stage(board,identifier,'Reviewed','Historical supervisor observation');return board,identifier
class ContinuityTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.board,cls.identifier=investigation();cls.package=make_package(ROOT,cls.board,cls.identifier)
 def edited(self):return deepcopy(self.package)
 def signed(self,package):package['integrity']['payload_sha256']=sha(package['payload']);return package
 def test_round_trip_preserves_all_original_snapshot_values(self):self.assertEqual(load_package(dump_package(self.package,ROOT),ROOT),self.package)
 def test_export_does_not_mutate_active_board(self):
  before=deepcopy(self.board);make_package(ROOT,self.board,self.identifier);self.assertEqual(before,self.board)
 def test_session_and_credential_objects_never_serialized(self):
  board=deepcopy(self.board);board['_release_provider']=object();board['_release_identity']={'role':'admin','marker':'DO_NOT_EXPORT_THIS_SESSION_MARKER'};raw=dump_package(make_package(ROOT,board,self.identifier),ROOT);self.assertNotIn(b'DO_NOT_EXPORT_THIS_SESSION_MARKER',raw);loaded=json.loads(raw);scan(loaded);self.assertNotIn('_release_identity',loaded['payload']);self.assertNotIn('_release_provider',loaded['payload'])
 def test_tampered_checksum_rejected(self):
  package=self.edited();package['payload']['snapshots']['case']['stage']='New'
  with self.assertRaises(ServiceFault):load_package(canonical(package),ROOT)
 def test_rehashed_source_date_change_rejected(self):
  package=self.edited();package['payload']['source']['order_record']['original_order_date']='2026-11-27'
  with self.assertRaises(ServiceFault):validate_package(self.signed(package),ROOT)
 def test_rehashed_text_change_rejected(self):
  package=self.edited();next(iter(package['payload']['source']['signal_records'].values()))['text']='changed'
  with self.assertRaises(ServiceFault):validate_package(self.signed(package),ROOT)
 def test_unknown_manifest_rejected(self):
  package=self.edited();package['payload']['source']['manifest_sha256']='0'*64
  with self.assertRaises(ServiceFault):validate_package(self.signed(package),ROOT)
 def test_roles_rejected_even_with_recomputed_checksum(self):
  package=self.edited();package['payload']['snapshots']['case']['role']='app_admin'
  with self.assertRaises(ServiceFault):validate_package(self.signed(package),ROOT)
 def test_secret_like_note_blocks_export(self):
  board=deepcopy(self.board);board['cases'][self.identifier]['notes'][0]['text']='sk-or-v1-'+'a'*40
  with self.assertRaises(ServiceFault):make_package(ROOT,board,self.identifier)
 def test_duplicate_json_fields_rejected(self):
  with self.assertRaises(ServiceFault):load_package(b'{"format":"x","format":"y"}',ROOT)
 def test_nonfinite_number_rejected(self):
  with self.assertRaises(ServiceFault):load_package(b'{"value":NaN}',ROOT)
 def test_pickle_or_zip_not_executed(self):
  for raw in [b'\x80\x04pickle',b'PK\x03\x04zip']:
   with self.assertRaises(ServiceFault):load_package(raw,ROOT)
 def test_oversize_upload_rejected_before_parse(self):
  with self.assertRaises(ServiceFault):load_package(b' '* (MAX_BYTES+1),ROOT)
 def test_deep_nesting_rejected(self):
  with self.assertRaises(ServiceFault):load_package(('['*1000+'0'+']'*1000).encode(),ROOT)
 def test_unknown_top_level_fields_rejected(self):
  package=self.edited();package['permissions']=['admin']
  with self.assertRaises(ServiceFault):validate_package(package,ROOT)
 def test_continue_has_no_results_missions_reviews_or_approvals(self):
  board,identifier=continue_revision(ROOT,self.package);case=board['cases'][identifier];self.assertEqual(board['shipment_results'],{});self.assertEqual(board['signal_results'],{});self.assertEqual(board['mission_records'],{});self.assertFalse(board['analyzed']);self.assertEqual(case['stage'],'New');self.assertEqual(case['notes'],[]);self.assertIsNone(case['planning']);self.assertEqual(case['association'],'user_supplied')
 def test_continue_preserves_unchanged_archive(self):
  before=deepcopy(self.package);continue_revision(ROOT,self.package);self.assertEqual(before,self.package)
 def test_revision_parent_and_lineage_preserved(self):
  board,identifier=continue_revision(ROOT,self.package);next_package=make_package(ROOT,board,identifier);revision=next_package['payload']['revision'];self.assertEqual(revision['number'],2);self.assertEqual(revision['parent_payload_sha256'],self.package['integrity']['payload_sha256']);self.assertEqual(revision['lineage_id'],self.package['payload']['revision']['lineage_id'])
 def test_rehashed_forged_probability_remains_untrusted_history(self):
  package=self.edited();package['payload']['snapshots']['shipment']['result']['raw_label']='FORGED';self.signed(package);validate_package(package,ROOT);board,_=continue_revision(ROOT,package);self.assertEqual(board['shipment_results'],{});self.assertEqual(package['payload']['snapshots']['shipment']['result']['raw_label'],'FORGED')
 def test_sandbox_round_trip(self):
  manifest,digest=load_catalog(ROOT,'Hypothetical sandbox');board=create_board(manifest,digest,'Hypothetical sandbox');package=make_package(ROOT,board,board['shipments'][0]['order_id']);self.assertEqual(load_package(dump_package(package,ROOT),ROOT),package)

 def test_rehashed_source_boolean_numeric_type_drift_rejected(self):
  package=self.edited();record=package['payload']['source']['order_record'];self.assertEqual(record['recorded_outcome'],1);record['recorded_outcome']=True
  with self.assertRaises(ServiceFault):validate_package(self.signed(package),ROOT)
