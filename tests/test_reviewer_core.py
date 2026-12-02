"""Contract, coverage, orchestration and credential-boundary regression tests."""
import unittest,json,sys,tempfile,sqlite3,hashlib,gzip
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
import httpx
from chainshield.services.types import ServiceFault
from chainshield.dashboard.reviewer.catalog import Catalog
from chainshield.dashboard.reviewer.workspace import fresh,parse_orders,public_order,archive,load_archive,continue_case,canonical,SessionCatalog,shipment_brief
from chainshield.agents.reviewer.provider import SessionProvider,SCHEMA
from chainshield.agents.reviewer.engine import Investigation,validate_decision,checked_findings

def decision(tool,**kwargs):
 result={key:[] if key in {'order_ids','incident_ids','findings','next_steps'} else '' for key in SCHEMA['required']};result.update(tool=tool,reason='Inspect the available evidence');result.update(kwargs);return result
class FakeRuntime:
 def __init__(self):self.inputs=[]
 def shipment(self,record,domain_eligible=False):
  self.inputs.append((record,domain_eligible));return {'status':'ok','result':{'status':'predicted','raw_label':1,'label':1,'reason_codes':[],'details':{'late_risk_probability':0.9}}}
 def incident(self,**kwargs):return {'status':'ok','result':{'tasks':{'test':{'status':'predicted','raw_label':'flood','label':'flood','confidence':0.9}}}}
 def knowledge(self,*args):return {'status':'review_required','result':{'evidence':[]}}
 def scenario(self,value):return {'status':'ok','result':{'requested_bundle':{'permitted':False,'assumed_total_cost_inr':'750.00'}}}
 def overview(self):return {'metrics':[]}
class ScriptedProvider:
 model='test/scripted'
 def __init__(self,*steps):self.steps=list(steps);self.packets=[]
 def decide(self,packet,confirmed=False):self.packets.append(packet);return self.steps.pop(0),{'reported_cost_usd':0}
class Core(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.catalog=Catalog(ROOT)
 def test_full_catalog_counts(self):
  self.assertEqual(self.catalog.manifest['records'],{'dataco':65752,'india_nepal':78104,'crisismmd':16014})
 def test_partition_coverage(self):
  for dataset in self.catalog.manifest['records']:
   self.assertEqual(set(self.catalog.options(dataset,'partition')),{'train','dev','test'})
 def test_selected_order_original_fields(self):
  row=self.catalog.get('dataco','59395');self.assertEqual(row['shipping_mode'],'Standard Class');self.assertEqual(row['scheduled_shipping_days'],4.)
 def test_no_customer_fields(self):
  row=self.catalog.get('dataco','59395');self.assertFalse({'customer_id','email','password','latitude','longitude'}&set(row))
 def test_literal_search_and_injection(self):
  self.assertEqual(self.catalog.search('dataco',query='59395')['total'],1)
  for query in ['%',"' OR 1=1 --",'_',chr(92)]:self.assertEqual(self.catalog.search('dataco',query=query)['total'],0)
 def test_sql_filter_value_not_code(self):self.assertEqual(self.catalog.search('dataco',{'country':"' OR 1=1 --"})['total'],0)
 def test_parameterized_filters(self):
  rows=self.catalog.search('dataco',{'shipping_mode':'First Class'},limit=5)['rows'];self.assertEqual(len(rows),5);self.assertTrue(all(x['shipping_mode']=='First Class' for x in rows))
 def test_pagination(self):
  a=self.catalog.search('dataco',limit=3)['rows'];b=self.catalog.search('dataco',limit=3,offset=3)['rows'];self.assertFalse(set(x['id'] for x in a)&set(x['id'] for x in b))
 def test_unknown_filter(self):
  with self.assertRaises(ServiceFault):self.catalog.search('dataco',{'arbitrary_sql':'x'})
 def test_page_limit(self):
  with self.assertRaises(ServiceFault):self.catalog.search('dataco',limit=201)
 def test_read_only_catalog(self):
  with self.catalog.connect() as db:
   with self.assertRaises(sqlite3.OperationalError):db.execute('DELETE FROM records')
 def test_references_not_model_features(self):
  runtime=FakeRuntime();provider=ScriptedProvider(decision('shipment',order_ids=['59395']),decision('finish',findings=[{'text':'The tool returned a historical risk estimate.','evidence_ids':['T01']}]))
  result=Investigation(runtime,self.catalog,provider).run('Assess shipment',{'order_ids':['59395']},confirmed=True)
  self.assertEqual(result['status'],'draft_requires_review');self.assertEqual(set(runtime.inputs[0][0]),{'order_id','shipping_mode','scheduled_shipping_days'})
  self.assertNotIn('reference_labels',json.dumps(provider.packets))
 def test_adaptive_search_then_predict(self):
  provider=ScriptedProvider(decision('search_orders',query='59395'),decision('shipment',order_ids=['59395']),decision('finish',findings=[{'text':'This shipment needs operational review.','evidence_ids':['T02']}]))
  result=Investigation(FakeRuntime(),self.catalog,provider).run('Find and assess order 59395',{},confirmed=True)
  self.assertEqual([x['tool'] for x in result['evidence']],['search_orders','shipment']);self.assertEqual(len(provider.packets),3)
 def test_clarification_stops_tools(self):
  result=Investigation(FakeRuntime(),self.catalog,ScriptedProvider(decision('ask_user',query='Which shipment route is exposed?'))).run('Confirm exposure',{},confirmed=True)
  self.assertEqual(result['status'],'awaiting_user');self.assertFalse(result['evidence'])
 def test_missing_consent(self):
  provider=ScriptedProvider()
  with self.assertRaises(ServiceFault):Investigation(FakeRuntime(),self.catalog,provider).run('Investigate',{},confirmed=False)
  self.assertFalse(provider.packets)
 def test_role_enforced_before_tool(self):
  def guard(action):
   if action=='shipment':raise ServiceFault('AUTH_FORBIDDEN','No shipment permission')
  result=Investigation(FakeRuntime(),self.catalog,ScriptedProvider(decision('shipment',order_ids=['59395'])),authorize=guard).run('Assess',{'order_ids':['59395']},confirmed=True)
  self.assertEqual(result['error']['code'],'AGENT_PERMISSION');self.assertFalse(result['evidence'])
 def test_unselected_order_rejected(self):
  result=Investigation(FakeRuntime(),self.catalog,ScriptedProvider(decision('shipment',order_ids=['59395']))).run('Assess',{},confirmed=True)
  self.assertEqual(result['error']['code'],'AGENT_SELECTION')
 def test_unknown_tool_rejected(self):
  with self.assertRaises(ServiceFault):validate_decision(decision('execute_python'))
 def test_repeated_call_stops(self):
  step=decision('knowledge',query='Assess logistics');result=Investigation(FakeRuntime(),self.catalog,ScriptedProvider(step,step)).run('Assess',{},confirmed=True)
  self.assertEqual(result['error']['code'],'AGENT_REPEAT');self.assertEqual(len(result['evidence']),1)
 def test_citations_checked(self):
  with self.assertRaises(ServiceFault):checked_findings(decision('finish',findings=[{'text':'Claim','evidence_ids':['UNKNOWN']}]),[])
 def test_numeric_claim_checked(self):
  with self.assertRaises(ServiceFault):checked_findings(decision('finish',findings=[{'text':'Savings are 99999','evidence_ids':['T01']}]),[{'id':'T01','summary':'No measured savings'}])
 def test_operational_claim_checked(self):
  with self.assertRaises(ServiceFault):checked_findings(decision('finish',findings=[{'text':'Exposure confirmed','evidence_ids':['T01']}]),[{'id':'T01','summary':'unknown'}])
 def test_user_record_domain_not_assumed(self):
  item=public_order({'order_id':'A','shipping_mode':'First Class','scheduled_shipping_days':'1'});runtime=FakeRuntime()
  provider=ScriptedProvider(decision('shipment',order_ids=[item['id']]),decision('finish'))
  Investigation(runtime,SessionCatalog(self.catalog,{item['id']:item}),provider).run('Assess',{'order_ids':[item['id']]},confirmed=True)
  self.assertFalse(runtime.inputs[0][1])
 def test_csv_valid(self):self.assertEqual(len(parse_orders(b'order_id,shipping_mode,scheduled_shipping_days\nA,First Class,1\n')),1)
 def test_csv_label_rejected(self):
  with self.assertRaises(ServiceFault):parse_orders(b'order_id,shipping_mode,scheduled_shipping_days,label\nA,First Class,1,1\n')
 def test_csv_duplicates(self):
  with self.assertRaises(ServiceFault):parse_orders(b'order_id,shipping_mode,scheduled_shipping_days\nA,First Class,1\nA,First Class,1\n')
 def test_nonfinite_input(self):
  with self.assertRaises(ServiceFault):public_order({'order_id':'A','shipping_mode':'First Class','scheduled_shipping_days':'nan'})
 def test_archive_roundtrip_and_clean_revision(self):
  case=fresh();case['orders']=['59395'];case['stage']='Reviewed';case['notes']=['A historical note'];case['shipment_results']={'59395':{'result':{}}};package=archive(case,self.catalog.manifest['database_sha256']);loaded=load_archive(canonical(package),self.catalog.manifest['database_sha256']);continued=continue_case(loaded,self.catalog)
  self.assertEqual(continued['revision'],2);self.assertEqual(continued['orders'],['59395']);self.assertEqual(continued['stage'],'Investigating');self.assertFalse(continued['shipment_results']);self.assertFalse(continued['notes'])
 def test_archive_tamper(self):
  value=archive(fresh(),self.catalog.manifest['database_sha256']);value['case']['stage']='Reviewed'
  with self.assertRaises(ServiceFault):load_archive(canonical(value),self.catalog.manifest['database_sha256'])
 def test_credentials_not_exportable(self):
  value=fresh();value['notes']=['sk-or-v1-'+'x'*32]
  with self.assertRaises(ServiceFault):archive(value,'test')
 def test_brief_explains_next_step(self):
  brief=shipment_brief(FakeRuntime().shipment({}));self.assertIn('90.0%',brief['headline']);self.assertIn('carrier',brief['next'])

class AdditionalBoundaries(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.catalog=Catalog(ROOT)
 def test_supported_percentage(self):
  result=checked_findings(decision('finish',findings=[{'text':'Estimated risk is 90.0%.','evidence_ids':['T01']}]),[{'id':'T01','summary':{'late_risk_probability':0.9}}]);self.assertEqual(len(result),1)
 def test_numeric_substring_not_accepted(self):
  with self.assertRaises(ServiceFault):checked_findings(decision('finish',findings=[{'text':'There are 9 orders.','evidence_ids':['T01']}]),[{'id':'T01','summary':{'late_risk_probability':0.9}}])
 def test_unsupported_percentage(self):
  with self.assertRaises(ServiceFault):checked_findings(decision('finish',findings=[{'text':'Estimated risk is 99%.','evidence_ids':['T01']}]),[{'id':'T01','summary':{'late_risk_probability':0.9}}])
 def test_follow_up_reuses_bound_evidence(self):
  first=Investigation(FakeRuntime(),self.catalog,ScriptedProvider(decision('shipment',order_ids=['59395']),decision('finish'))).run('Assess',{'order_ids':['59395']},confirmed=True)
  second=Investigation(FakeRuntime(),self.catalog,ScriptedProvider(decision('finish',findings=[{'text':'Review the shipment estimate.','evidence_ids':['T01']}]))).run('Explain the next step',{'order_ids':['59395']},confirmed=True,prior=first)
  self.assertEqual(second['reused_tool_findings'],1);self.assertEqual(len(second['trace']),1)
 def test_changed_context_does_not_reuse(self):
  first=Investigation(FakeRuntime(),self.catalog,ScriptedProvider(decision('shipment',order_ids=['59395']),decision('finish'))).run('Assess',{'order_ids':['59395']},confirmed=True)
  second=Investigation(FakeRuntime(),self.catalog,ScriptedProvider(decision('finish'))).run('Assess another',{'order_ids':['60230']},confirmed=True,prior=first)
  self.assertEqual(second['reused_tool_findings'],0)
 def test_database_handles_close(self):
  with self.catalog.connect() as db:db.execute('SELECT 1')
  with self.assertRaises(sqlite3.ProgrammingError):db.execute('SELECT 1')
 def test_compressed_asset_matches_database(self):
  with gzip.open(ROOT/'data/reviewer/catalog.sqlite3.gz','rb') as stream:actual=hashlib.file_digest(stream,'sha256').hexdigest()
  self.assertEqual(actual,self.catalog.manifest['database_sha256']);self.assertLess(self.catalog.manifest['compressed_bytes'],100*1024*1024)
 def test_compressed_only_startup(self):
  import shutil
  from contextlib import closing
  # All temporary writes and cleanup are confined to the approved workspace.
  with tempfile.TemporaryDirectory(dir=ROOT/'data/reviewer',prefix='reviewer-test-') as folder:
   temp=Path(folder).resolve();self.assertTrue(temp.is_relative_to(ROOT.resolve()));out=temp/'data/reviewer';out.mkdir(parents=True)
   dbpath=out/'source.sqlite3'
   with closing(sqlite3.connect(dbpath)) as db:db.execute('CREATE TABLE example(value TEXT)');db.execute("INSERT INTO example VALUES('safe')");db.commit()
   raw=dbpath.read_bytes();packed=gzip.compress(raw,mtime=0);(out/'catalog.sqlite3.gz').write_bytes(packed);manifest={'database_bytes':len(raw),'database_sha256':hashlib.sha256(raw).hexdigest(),'compressed_sha256':hashlib.sha256(packed).hexdigest()};(out/'manifest.json').write_text(json.dumps(manifest))
   catalog=Catalog(temp);self.assertEqual(catalog.path.read_bytes(),raw)
 def test_user_input_continuation_preserves_inputs_not_findings(self):
  item=public_order({'order_id':'DEMO-A','shipping_mode':'First Class','scheduled_shipping_days':1});case=fresh();case['orders']=[item['id']];case['shipment_results']={item['id']:{'result':{'fake':'historical'}}}
  package=archive(case,self.catalog.manifest['database_sha256'],{'orders':{item['id']:item},'incidents':{}});loaded=load_archive(canonical(package),self.catalog.manifest['database_sha256']);continued=continue_case(loaded,SessionCatalog(self.catalog,loaded['inputs']['orders']))
  self.assertEqual(continued['orders'],[item['id']]);self.assertFalse(continued['shipment_results'])
 def test_malformed_archive_fields_rejected(self):
  case=fresh();case['notes']='not a notes list';package=archive(case,self.catalog.manifest['database_sha256'])
  with self.assertRaises(ServiceFault):load_archive(canonical(package),self.catalog.manifest['database_sha256'])
 def test_expiry_stops_before_next_provider_call(self):
  counter={'tools':0};runtime=FakeRuntime()
  def guard(action):
   if action=='generate' and counter['tools']:raise ServiceFault('AUTH_EXPIRED','Expired')
  original=runtime.shipment
  def shipment(*args,**kwargs):counter['tools']+=1;return original(*args,**kwargs)
  runtime.shipment=shipment;provider=ScriptedProvider(decision('shipment',order_ids=['59395']))
  result=Investigation(runtime,self.catalog,provider,authorize=guard).run('Assess',{'order_ids':['59395']},confirmed=True)
  self.assertEqual(result['error']['code'],'AUTH_EXPIRED');self.assertEqual(len(result['evidence']),1);self.assertEqual(len(provider.packets),1)
 def test_role_cannot_enable_itself(self):
  from chainshield.dashboard.release.auth import LoginLimiter,password_hash
  from chainshield.dashboard.release.session import require,AUTH
  config={'accounts':{'academic_reviewer_01':{'password_hash':password_hash('reviewer-test-password'),'role':'academic_reviewer','enabled':True}}};identity=LoginLimiter().authenticate(config,'academic_reviewer_01','reviewer-test-password',now=100);state={AUTH:identity}
  with self.assertRaises(ServiceFault):require(state,config,'generate',now=101)
  require(state,config,'retrieve',now=101)

class ProviderTests(unittest.TestCase):
 def envelope(self,candidate,finish='stop'):
  return {'model':'test/model','choices':[{'finish_reason':'tool_calls' if finish=='stop' else finish,'message':{'content':None,'tool_calls':[{'id':'call_test','type':'function','function':{'name':'select_next_action','arguments':json.dumps(candidate)}}]}}],'usage':{'prompt_tokens':50,'completion_tokens':50,'total_tokens':100,'cost':0.0001}}
 def provider(self,handler,ledger=None):return SessionProvider('private-test-placeholder','test/model',ledger if ledger is not None else {'attempts':0},transport=httpx.MockTransport(handler))
 def test_construction_offline(self):
  with patch('httpx.Client',side_effect=AssertionError('network')):provider=SessionProvider('private-test-placeholder','test/model',{})
  self.assertNotIn('private-test-placeholder',repr(provider))
 def test_success_and_schema_payload(self):
  requests=[]
  def handler(request):
   requests.append(request)
   if request.method=='GET':return httpx.Response(200,json={'data':{'limit':0.5,'limit_remaining':0.5,'limit_reset':None}})
   body=json.loads(request.content);self.assertEqual(body['tools'][0]['function']['parameters'],SCHEMA);self.assertEqual(body['tool_choice'],{'type':'function','function':{'name':'select_next_action'}});self.assertNotIn('parallel_tool_calls',body);self.assertNotIn('response_format',body);self.assertFalse(body['provider']['allow_fallbacks']);return httpx.Response(200,json=self.envelope(decision('ask_user',query='Which route?')))
  provider=self.provider(handler);value,_=provider.decide({'objective':'Test'},confirmed=True);self.assertEqual(value['tool'],'ask_user');self.assertEqual(provider.ledger['attempts'],1);self.assertEqual(len(requests),2)
 def test_consent_no_request(self):
  provider=self.provider(lambda r:(_ for _ in ()).throw(AssertionError('network')))
  with self.assertRaises(ServiceFault):provider.decide({},confirmed=False)
 def test_malformed_budget_no_post(self):
  requests=[]
  def handler(request):requests.append(request.method);return httpx.Response(200,json={'data':None})
  provider=self.provider(handler)
  with self.assertRaises(ServiceFault):provider.decide({},confirmed=True)
  self.assertEqual(requests,['GET'])
 def test_failed_post_consumes_allowance(self):
  def handler(request):return httpx.Response(200,json={'data':{'limit':0.5,'limit_remaining':0.5,'limit_reset':None}}) if request.method=='GET' else httpx.Response(429,json={'error':{'message':'Rate limit','code':429}})
  provider=self.provider(handler)
  with self.assertRaises(ServiceFault):provider.decide({},confirmed=True)
  self.assertEqual(provider.ledger['attempts'],1)
 def test_existing_usage_does_not_block_requests(self):
  ledger={'attempts':50}
  def handler(request):
   return httpx.Response(200,json={'data':{'limit':None,'limit_remaining':100,'limit_reset':'daily'}}) if request.method=='GET' else httpx.Response(200,json=self.envelope(decision('finish')))
  provider=self.provider(handler,ledger);provider.decide({},confirmed=True)
  self.assertEqual(ledger['attempts'],51)
 def test_credential_like_objective_not_sent(self):
  provider=self.provider(lambda r:(_ for _ in ()).throw(AssertionError('network')))
  with self.assertRaises(ServiceFault):provider.decide({'objective':'sk-or-v1-'+'x'*32},confirmed=True)
  self.assertEqual(provider.ledger['attempts'],0)
 def test_closed_provider(self):
  provider=self.provider(lambda r:None);provider.close()
  with self.assertRaises(ServiceFault):provider.decide({},confirmed=True)
  self.assertEqual(provider._key,'')
 def test_incomplete_rejected(self):
  def handler(request):return httpx.Response(200,json={'data':{'limit':0.5,'limit_remaining':0.5,'limit_reset':None}}) if request.method=='GET' else httpx.Response(200,json=self.envelope(decision('finish'),'length'))
  with self.assertRaises(ServiceFault):self.provider(handler).decide({},confirmed=True)
if __name__=='__main__':unittest.main()
