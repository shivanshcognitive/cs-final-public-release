"""Independent private-review package; no Git, installs, provider calls or deployment."""
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
import argparse,ast,hashlib,json,shutil,sys,time,os,socket,threading,unittest,datetime
ROOT=Path(__file__).resolve().parents[2]
RELEASE_ID='chainshield-value-release-20261129-v1'
def helper(root):
 spec=spec_from_file_location('chainshield_packaging_helpers',Path(root)/'scripts/build_runtime_release.py');module=module_from_spec(spec);spec.loader.exec_module(module);return module

def launcher(digest):
 return """# Verify the independent release before authenticated application startup.
from pathlib import Path
import sys,json,hashlib
import streamlit as st
ROOT=Path(__file__).resolve().parent
EXPECTED_MANIFEST="""+repr(digest)+"""
@st.cache_resource(show_spinner=False)
def verified(signatures):
 from importlib.util import spec_from_file_location,module_from_spec
 spec=spec_from_file_location('reviewer_integrity',ROOT/'scripts/value_release/build_release.py');module=module_from_spec(spec);spec.loader.exec_module(module)
 return module.verify(ROOT)
try:
 raw=(ROOT/'runtime-manifest.json').read_bytes()
 if hashlib.sha256(raw).hexdigest()!=EXPECTED_MANIFEST:raise ValueError('Manifest mismatch')
 manifest=json.loads(raw);signatures=[]
 for relative in manifest['files']:
  value=(ROOT/relative).stat();signatures.append((relative,value.st_size,value.st_mtime_ns,value.st_ctime_ns))
 verified(tuple(signatures))
except Exception:
 st.error('RELEASE_INTEGRITY: A packaged file changed or is missing. No replacement model, index or dataset is downloaded.');st.stop()
sys.path.insert(0,str(ROOT/'src'))
from chainshield.dashboard.value_release.app import main
main(ROOT)
"""

def verify(root):
 root=Path(root).resolve();h=helper(root);result=h.verify_tree(root,full=True);manifest=json.loads((root/'runtime-manifest.json').read_text(encoding='utf-8'))
 if manifest.get('application')!='chainshield.dashboard.value_release.app' or manifest.get('release_id')!=RELEASE_ID:raise ValueError('Unexpected reviewer manifest')
 required={'app_value_release.py','scripts/value_release/build_release.py','data/reviewer/catalog.sqlite3.gz','data/reviewer/manifest.json','src/chainshield/dashboard/value_release/app.py','.gitattributes','.gitignore','.github/workflows/verify-release.yml'}
 if not required<=set(manifest['files']):raise ValueError('Reviewer release incomplete')
 if any(key.startswith('data/reviewer/') and key not in {'data/reviewer/catalog.sqlite3.gz','data/reviewer/manifest.json'} for key in manifest['files']):raise ValueError('Unapproved reviewer data packaged')
 if (root/'.gitattributes').read_bytes()!=b'* -text\n':raise ValueError('Byte-preserving Git checkout required')
 result.update(application=manifest['application'],catalog_distribution='compressed_only',git_initialized=(root/'.git').exists(),deployed=False);return result

def workflow():
 return '''name: ChainShield value release Linux verification
"on":
  workflow_dispatch:
permissions:
  contents: read
jobs:
  reviewer:
    runs-on: ubuntu-24.04
    timeout-minutes: 25
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1
        with:
          persist-credentials: false
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0
        with:
          python-version: "3.13"
      - name: Install pinned CPU runtime
        run: python -m pip install -r requirements.txt
      - name: Verify packaged hashes
        run: python -B scripts/value_release/build_release.py --verify --root .
      - name: Exercise actual reviewer assets offline
        run: python -B scripts/value_release/build_release.py --probe --root .
      - name: Run reviewer regressions
        run: python -B scripts/value_release/build_release.py --tests --root .
      - name: Exercise real authenticated reviewer entry point
        run: python -B scripts/value_release/build_release.py --entry-checks --root .
      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9
        if: always()
        with:
          name: reviewer-verification
          path: .release-checks/
          include-hidden-files: true
          retention-days: 7
'''

def audit_catalog(root):
 """Inspect every sanitized row without publishing original raw training tables."""
 import sqlite3
 root=Path(root).resolve();h=helper(root);path=root/'data/reviewer/catalog.sqlite3';manifest=json.loads((root/'data/reviewer/manifest.json').read_text(encoding='utf-8'))
 if h.file_sha(path)!=manifest['database_sha256'] or h.file_sha(root/'data/reviewer/catalog.sqlite3.gz')!=manifest['compressed_sha256']:raise ValueError('Catalog hashes differ from their build manifest')
 allowed={
 'dataco':{'id','dataset','partition','date','country','region','shipping_mode','scheduled_shipping_days','market','segment','item_count','total_quantity','order_total','reference_labels','source_rows','exposure'},
 'india_nepal':{'id','dataset','partition','text','event','reference_labels','source_rows','exposure','task_partitions'},
 'crisismmd':{'id','dataset','partition','text','event','reference_labels','source_rows','exposure','task_partitions'}}
 counts={key:0 for key in allowed};partitions={key:{} for key in allowed};findings=[]
 db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
 try:
  if db.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise ValueError('SQLite integrity check failed')
  for dataset,identifier,partition,payload in db.execute('SELECT dataset,id,partition,payload FROM records'):
   value=json.loads(payload)
   if dataset not in allowed or set(value)!=allowed[dataset] or value['id']!=identifier or value['dataset']!=dataset or value['partition']!=partition or value['exposure']!='unknown':raise ValueError('Catalog source/schema mismatch')
   if partition not in {'train','dev','test'}:raise ValueError('Unexpected historical partition')
   counts[dataset]+=1;partitions[dataset][partition]=partitions[dataset].get(partition,0)+1
   for category,pattern in h.SECRET_PATTERNS:
    for match in pattern.finditer(payload):findings.append({'dataset':dataset,'record_id_sha256':hashlib.sha256(identifier.encode()).hexdigest(),'category':category,'matched_value_sha256':hashlib.sha256(match.group().encode()).hexdigest()})
 finally:db.close()
 if counts!=manifest['records'] or partitions!=manifest['partitions']:raise ValueError('Catalog membership counts differ')
 if findings:raise ValueError('Credential-like catalog content detected: '+json.dumps(findings[:10]))
 return {'all_rows_inspected':sum(counts.values()),'records':counts,'partitions':partitions,'sqlite_quick_check':'ok','allowlisted_fields_only':True,'credential_pattern_findings':findings,'database_sha256':manifest['database_sha256'],'compressed_sha256':manifest['compressed_sha256'],'scope':'Schema/identity/membership/credential-pattern audit across every catalog row; not exhaustive PII detection or per-record model validation. Public message text can retain handles and URLs.'}
def build(root):
 root=Path(root).resolve();h=helper(root);target=h.safe_path(root,'deployment/value-release')
 if target.exists():raise ValueError('Reviewer destination exists; preserve rather than overwrite')
 policy=json.loads((root/'configs/deployment/runtime-release.v1.json').read_text());files=set(h.collect(root,policy));files.update({'app_reviewer.py','app_value_release.py','data/reviewer/catalog.sqlite3.gz','data/reviewer/manifest.json','data/value-release/walkthroughs.json'})
 for directory in ['artifacts/value-release/shipment-comparison-v1','artifacts/value-release/shipment-runtime-v1']:
  files.update(path.relative_to(root).as_posix() for path in (root/directory).iterdir() if path.is_file())
 files.add('artifacts/value-release/live-evaluation/20261130T175444Z/results.json')
 files.add('artifacts/value-release/live-evaluation/20261130T194920Z/results.json')
 baseline=root/'deployment/streamlit-release'
 for relative in ['THIRD_PARTY_NOTICES.md','LICENSES/MiniLM-Apache-2.0.txt']:
  if not (baseline/relative).is_file():raise ValueError('Reviewed attribution missing: '+relative)
 for directory in ['artifacts/dashboard/connected-context-v1','artifacts/research-v2/local_runs/cpu_research_v2_20261114T155629Z/workspace/artifacts/research-v2/search/dataco/shipment_late_risk']:
  for path in h.safe_path(root,directory).glob('*.json'):files.add(path.relative_to(root).as_posix())
 for relative in files:
  path=h.safe_path(root,relative)
  if not path.is_file() or path.stat().st_size>=104857600:raise ValueError('Missing/oversized Git asset: '+relative)
  if any(part in {'.git','__pycache__'} or part.startswith('.venv') for part in Path(relative).parts) or 'secrets.toml' in relative or relative.endswith(('.sqlite3','.expanding')):raise ValueError('Forbidden path: '+relative)
 catalog_audit=audit_catalog(root)
 scan=h.scan_files(root,sorted(files))
 if scan['credential_pattern_findings']:raise ValueError('Credential pattern findings: '+json.dumps(scan['credential_pattern_findings']))
 target.mkdir(parents=True);origins={}
 for relative in sorted(files):
  destination=h.safe_path(target,relative);destination.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(h.safe_path(root,relative),destination);origins[relative]='independent copy of '+relative
 def save(relative,value,binary=False):
  path=h.safe_path(target,relative);path.parent.mkdir(parents=True,exist_ok=True)
  if binary:path.write_bytes(value)
  else:path.write_text(value,encoding='utf-8')
  origins[relative]='generated reviewer packaging'
 intro='# ChainShield integrated private-review candidate\n\nDeploy **launch_cloud.py**, branch **main**, Python **3.13**. Configure account hashes in Streamlit Secrets. Never commit secrets. Enter OpenRouter keys only through the session UI.\n\nThis build combines the broader historical catalogs, trained services, evidence retrieval, LLM-directed investigation, response planning, reports and earlier preview tools. Full-feature shipment probabilities and forty guided cases are included. Live orchestration and hosted acceptance remain open. See docs/value-release/WORK-LOG.md for current evidence. See [deployment instructions](docs/deployment/value-release.md) and [implementation scope](docs/reviewer/IMPLEMENTATION-SCOPE.md).\n\nThe compressed catalog is included. Its verified SQLite database expands on startup and is Git-ignored. Frozen models, calibration, vocabularies/tokenizers, MiniLM and FAISS assets are included; runtime asset downloads are not required.\n\n## Complete project README\n\n'
 save('README.md',intro.encode('utf-8')+(root/'README.md').read_bytes(),True);save('requirements.txt',h.requirements(root)+'\nxgboost-cpu==3.4.1\n');save('.python-version','3.13\n');save('.gitattributes',b'* -text\n',True)
 ignore='.venv*/\nvenv/\n__pycache__/\n*.py[cod]\n.streamlit/secrets*\n.env\n.env.*\n!.env.example\n.tmp/\n.release-checks/\ndata/reviewer/*.sqlite3\ndata/reviewer/*.expanding\ndata/reviewer/*.building.sqlite3\ndata/reviewer/reviewer-test-*/\n*.reviewer.json\n*.chainshield.json\n'
 for relative in files:
  if relative.endswith('.chainshield.json'):ignore+='!/'+relative+'\n'
 save('.gitignore',ignore);save('.streamlit/config.toml',(root/'.streamlit/config.toml').read_text().replace('address = "127.0.0.1"','address = "0.0.0.0"'))
 save('THIRD_PARTY_NOTICES.md',(baseline/'THIRD_PARTY_NOTICES.md').read_text(encoding='utf-8')+'\n\n## Broader reviewer catalog\n\nThis build includes a compressed sanitized historical catalog derived from all three prepared datasets, beyond the earlier small replay. Dataset attribution, noncommercial/share-alike restrictions and source-text rights still apply. Customer contact fields and precise coordinates are excluded; public message text can retain handles/URLs. No linked media is fetched. Raw training tables and environments remain excluded.\n')
 save('LICENSES/MiniLM-Apache-2.0.txt',(baseline/'LICENSES/MiniLM-Apache-2.0.txt').read_bytes(),True);save('.github/workflows/verify-release.yml',workflow())
 guide='''# Private reviewer deployment

This independent package is prepared for the private repository supplied by the project owner. The builder does not push or deploy.

1. Publish this directory as repository root after Git approval. Preserve `.gitattributes`; frozen assets require exact bytes. Do not add secrets, environment files, user archives or `.release-checks`.
2. Run the manual **ChainShield value release Linux verification** workflow. It installs pinned CPU dependencies, verifies hashes, exercises actual catalogs/models/RAG/scenarios and runs reviewer regressions. It makes no provider inference calls. The previous preview's workflow result does not certify this release.
3. Create a separate Streamlit Community Cloud app using the private repository, branch `main`, entry `launch_cloud.py`, Python `3.13`. Authorize private-repository access in your Streamlit/GitHub account. App sharing is separate from repository privacy.
4. Copy the existing `[accounts]` hash configuration into this app's Streamlit Secrets. There are no default passwords. Do not paste secrets into chat or commit them. The builder does not read or copy account secrets.
5. Verify login, broad counts, order/message changes, scenario checks, reports and continuation. Use the supervisor role for the full walkthrough; academic reviewers are read/retrieval-only.
6. Enter a dedicated capped OpenRouter key in the session UI only when live evaluation is approved. New orchestration remains unevaluated; prior guidance tests do not certify it. No background inference or automatic retries are enabled.
7. Correct operator observations. After acceptance, publish the validated build to the public repository with documentation and attribution.

Local execution, after configuring account hashes locally:

```powershell
Set-Location "C:\\DevTools\\Codex\\workspace\\project-2\\deployment\\reviewer-release"
..\\..\\.venv-rag\\Scripts\\python.exe -m streamlit run launch_cloud.py --server.address 127.0.0.1 --server.port 8502
```

Ctrl+C stops this terminal's application. This separate value-release folder has no Git repository, remote or credentials by default. Catalog expansion writes its ignored SQLite asset. User investigations remain in session memory and downloads; no external persistence service is required. Hosted capacity/concurrent-session acceptance remains pending. Numeric/citation checks are not semantic proof; the datasets do not establish verified shipment-disaster causality.

Rebuilding refuses an existing destination. Do not patch individual packaged files without regenerating the inventory and launcher binding. Partial updates must fail integrity checks.
'''
 save('docs/deployment/value-release.md',guide);save('docs/deployment/reviewer-publication-scan.json',json.dumps(scan,indent=2))
 save('docs/deployment/reviewer-catalog-audit.json',json.dumps(catalog_audit,indent=2))
 save('docs/deployment/reviewer-packaging.json',json.dumps({'release_id':RELEASE_ID,'independent_copies':True,'source_reviewer_tests':json.loads((root/'docs/reviewer/verification.json').read_text())['tests'],'python_minor':'3.13','new_dependencies':['xgboost-cpu==3.4.1 (Linux CPU)'],'git_initialized':False,'provider_requests':0,'hosted_acceptance':False,'regular_git_limit_bytes':104857600,'catalog_distribution':'verified gzip; expanded SQLite intentionally ignored'},indent=2))
 manifest={'schema_version':1,'release_id':RELEASE_ID,'application':'chainshield.dashboard.value_release.app','entrypoint':'launch_cloud.py','python_minor':'3.13','files':{},'hosted_acceptance':False,'copied_without_hardlinks':True,'exclusions':['credentials/environments','raw source tables','uncompressed reviewer SQLite','unselected/neural checkpoints','third-party workshop notebooks pending rights review']}
 for path in sorted(target.rglob('*')):
  if path.is_file():
   rel=path.relative_to(target).as_posix();manifest['files'][rel]={'bytes':path.stat().st_size,'sha256':h.file_sha(path),'origin':origins.get(rel,'generated')}
 raw=(json.dumps(manifest,indent=2,ensure_ascii=False)+'\n').encode('utf-8');(target/'runtime-manifest.json').write_bytes(raw);digest=hashlib.sha256(raw).hexdigest();code=launcher(digest);ast.parse(code);(target/'launch_cloud.py').write_text(code,encoding='utf-8')
 result=verify(target);result.update(files=len(manifest['files'])+2,bytes=sum(x['bytes'] for x in manifest['files'].values())+len(raw)+(target/'launch_cloud.py').stat().st_size,manifest_sha256=digest,largest_files=sorted([{'path':key,'bytes':row['bytes']} for key,row in manifest['files'].items()],key=lambda x:x['bytes'],reverse=True)[:8])
 checks=target/'.release-checks';checks.mkdir();(checks/'build.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result,indent=2));return result

# Probe/test commands are defined below before the CLI dispatch.

def offline_guard(root,development_root=None):
 """Block external sockets and reads from development assets outside this package."""
 root=Path(root).resolve();dev=Path(development_root).resolve() if development_root else None
 reads=set();original=socket.socket.connect;original_ex=socket.socket.connect_ex;pair=socket.socketpair;local=threading.local()
 def connect(sock,address):
  if getattr(local,'pair',False) and isinstance(address,tuple) and address[0] in {'127.0.0.1','::1'}:return original(sock,address)
  raise RuntimeError('External network blocked during reviewer verification')
 def connect_ex(sock,address):
  if getattr(local,'pair',False):return original_ex(sock,address)
  raise RuntimeError('External network blocked during reviewer verification')
 def local_pair(*args,**kwargs):
  local.pair=True
  try:return pair(*args,**kwargs)
  finally:local.pair=False
 def audit(event,args):
  if event not in {'open','sqlite3.connect'} or not args or not isinstance(args[0],(str,bytes,os.PathLike)):return
  path=Path(os.path.abspath(os.fsdecode(args[0])))
  if dev and path.is_relative_to(dev) and not path.is_relative_to(root) and not path.is_relative_to(dev/'.venv-rag'):raise RuntimeError('Development asset read blocked outside independent package')
  if path.is_relative_to(root):reads.add(path.relative_to(root).as_posix())
 socket.socket.connect=connect;socket.socket.connect_ex=connect_ex;socket.socketpair=local_pair;sys.addaudithook(audit)
 return reads,lambda:(setattr(socket.socket,'connect',original),setattr(socket.socket,'connect_ex',original_ex),setattr(socket,'socketpair',pair))

def probe(root,development_root=None):
 root=Path(root).resolve();verify(root);sys.path.insert(0,str(root/'src'))
 # Eager third-party imports before auditing avoid the known import-time audit interaction.
 from sentence_transformers import SentenceTransformer
 from threadpoolctl import threadpool_limits
 reads,restore=offline_guard(root,development_root)
 started=time.perf_counter();checks=root/'.release-checks';checks.mkdir(exist_ok=True)
 try:
  from chainshield.services.value_release.runtime import ValueRuntime as DashboardRuntime
  from chainshield.dashboard.reviewer.catalog import Catalog
  from chainshield.dashboard.reviewer.workspace import fresh,archive,canonical,load_archive,continue_case
  from chainshield.dashboard.reviewer.reports import build as reports
  from chainshield.agents.reviewer.engine import Investigation
  from chainshield.agents.reviewer.provider import SessionProvider,SCHEMA
  from chainshield.dashboard.release.auth import LoginLimiter,password_hash
  from chainshield.dashboard.release.session import AUTH,require
  import httpx
  spec=spec_from_file_location('reviewer_resource_profile',root/'scripts/verify_runtime_release.py');profile=module_from_spec(spec);spec.loader.exec_module(profile);profile.START=time.monotonic();stages=[]
  runtime=DashboardRuntime(root);catalog=Catalog(root);overview=runtime.overview();stages.append({'stage':'catalog_and_services',**profile.resources()})
  shipment_results={};incident_results={};choices=[]
  with threadpool_limits(limits=2):
   for identifier in ['59395','60230','59415','61067']:
    row=catalog.get('dataco',identifier);response=runtime.shipment({'order_id':identifier,'shipping_mode':row['shipping_mode'],'scheduled_shipping_days':row['scheduled_shipping_days']},True)
    if response.get('error'):raise AssertionError(response['error']['code'])
    shipment_results[identifier]=response
   scores=[x['result']['details']['late_risk_probability'] for x in shipment_results.values()]
   if len(set(scores))!=4:raise AssertionError('Expected four real model profiles')
   for dataset in ['india_nepal','crisismmd']:
    row=catalog.search(dataset,limit=1)['rows'][0];response=runtime.incident(dataset=dataset,text=row['text'],domain_eligible=True,type_eligible=False)
    if response.get('error'):raise AssertionError(response['error']['code'])
    incident_results[row['id']]=response;choices.append({'id':row['id'],'dataset':dataset,'type_eligible':False})
   typed=runtime.incident(dataset='india_nepal',text='Flood waters damaged roads and homes in Nepal. Relief volunteers need shelter supplies.',domain_eligible=True,type_eligible=True)
   if typed.get('error') or not typed['result']['tasks']['india_nepal_type']['details']['model_executed']:raise AssertionError('Supported type classifier did not execute')
   stages.append({'stage':'all_six_frozen_classifiers',**profile.resources()})
   question='What should a humanitarian logistics assessment investigate before a response is planned?'
   request={'hypothetical':True,'budget_inr':'750.00','requested_actions':['CARRIER_CONFIRMATION','EXPEDITED_REVIEW'],'available_contacts':['carrier'],'approvals':['operations'],'original':{'order_id':'59395'},'overrides':{},'exposure':{'status':'unknown'}}
   mock_calls=[];packets=[]
   def decision(tool,**kwargs):
    result={key:[] if key in {'order_ids','incident_ids','findings','next_steps'} else '' for key in SCHEMA['required']};result.update(tool=tool,reason='Inspect the available source-bound findings');result.update(kwargs);return result
   def transport(message):
    if message.method=='GET':return httpx.Response(200,json={'data':{'limit':0.5,'limit_remaining':0.5,'limit_reset':None}})
    packet=json.loads(json.loads(message.content)['messages'][1]['content']);packets.append(packet);done={x['tool'] for x in packet['evidence']}
    if 'shipment' not in done:value=decision('shipment',order_ids=['59395'])
    elif 'incident' not in done:value=decision('incident',incident_ids=[x['id'] for x in choices])
    elif 'knowledge' not in done:value=decision('knowledge',query=question)
    elif 'scenario' not in done:value=decision('scenario')
    else:value=decision('finish',findings=[{'text':'The tool findings require operational review before a response is selected.','evidence_ids':[x['id'] for x in packet['evidence']]}],next_steps=['Confirm shipment exposure and carrier status.'])
    mock_calls.append(value['tool']);return httpx.Response(200,json={'model':'openai/gpt-6-luna','choices':[{'finish_reason':'tool_calls','message':{'content':None,'tool_calls':[{'id':'call_test','type':'function','function':{'name':'select_next_action','arguments':json.dumps(value)}}]}}],'usage':{'prompt_tokens':100,'completion_tokens':100,'total_tokens':200,'cost':0}})
   provider=SessionProvider('reviewer-offline-placeholder','openai/gpt-6-luna',{'attempts':0},transport=httpx.MockTransport(transport))
   result=Investigation(runtime,catalog,provider).run(question,{'order_ids':['59395'],'incidents':choices,'scenario':request},confirmed=True);provider.close()
   if result['status']!='draft_requires_review' or mock_calls!=['shipment','incident','knowledge','scenario','finish']:raise AssertionError('Independent reviewer agent workflow failed: '+str(result.get('error')))
   guidance=next(x for x in result['evidence'] if x['tool']=='knowledge')
   if guidance['result']['evidence_count']==0:raise AssertionError('No actual public guidance retrieved')
   if 'reference_labels' in json.dumps(packets):raise AssertionError('Recorded labels leaked to provider context')
   accepted=runtime.scenario(request);rejected=runtime.scenario({**request,'budget_inr':'500.00'})
   if not accepted['result']['requested_bundle']['permitted'] or rejected['result']['requested_bundle']['permitted']:raise AssertionError('Scenario constraints did not hold')
   stages.append({'stage':'real_tools_with_mocked_model_orchestration',**profile.resources()})
   case=fresh();case['orders']=list(shipment_results);case['incidents']=choices;case['shipment_results']=shipment_results;case['incident_results']=incident_results;case['scenario']=request;case['scenario_result']=accepted;case['missions']=[result];case['objective']=question
   rendered=reports(case)
   if not rendered['pdf'].startswith(b'%PDF') or not rendered['docx'].startswith(b'PK'):raise AssertionError('Report formats invalid')
   package=archive(case,catalog.manifest['database_sha256']);loaded=load_archive(canonical(package),catalog.manifest['database_sha256']);continued=continue_case(loaded,catalog)
   if continued['shipment_results'] or continued['missions'] or continued['stage']!='Investigating':raise AssertionError('Historical state restored as current')
   config={'accounts':{'operations_supervisor_01':{'password_hash':password_hash('reviewer-verification-password'),'role':'operations_supervisor','enabled':True}}}
   identity=LoginLimiter().authenticate(config,'operations_supervisor_01','reviewer-verification-password',now=100);require({AUTH:identity},config,'generate',now=101)
   stages.append({'stage':'reports_continuation_and_authentication',**profile.resources()})
  result={'release_id':RELEASE_ID,'verified_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'root':str(root),'platform':sys.platform,'seconds':time.perf_counter()-started,'catalog_counts':catalog.manifest['records'],'catalog_expansion_verified':True,'six_classifiers_exercised':True,'four_shipping_probabilities':scores,'mocked_provider_post_calls':len(mock_calls),'live_provider_calls':0,'workflow_tools':mock_calls,'retrieved_excerpts':guidance['result']['evidence_count'],'reports_bytes':{k:len(v) for k,v in rendered.items()},'fresh_revision_cleared_findings':True,'authentication_exercised':True,'network_blocked':True,'development_assets_blocked':development_root is not None,'read_files':sorted(reads),'stages':stages,'hosted_acceptance':False,'scope':'Local actual-service probe with mocked model decisions; not live LLM, Linux execution or browser concurrency certification'}
  (checks/'runtime-probe.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps({k:v for k,v in result.items() if k!='read_files'},indent=2));return result
 finally:restore()

def tests(root,development_root=None):
 root=Path(root).resolve();verify(root);sys.path.insert(0,str(root/'src'));sys.path.insert(0,str(root/'tests'));checks=root/'.release-checks';checks.mkdir(exist_ok=True)
 from sentence_transformers import SentenceTransformer
 reads,restore=offline_guard(root,development_root);started=time.perf_counter()
 try:
  suite=unittest.defaultTestLoader.discover(str(root/'tests'),pattern='test_reviewer*.py')
  suite.addTests(unittest.defaultTestLoader.discover(str(root/'tests'),pattern='test_value_release*.py'))
  with (checks/'regression-tests.log').open('w',encoding='utf-8') as stream:result=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
  summary={'release_id':RELEASE_ID,'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'skipped':len(result.skipped),'seconds':time.perf_counter()-started,'network_blocked':True,'development_assets_blocked':development_root is not None,'live_provider_calls':0,'verified_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'manifest_sha256':helper(root).file_sha(root/'runtime-manifest.json')}
  (checks/'regression-tests.json').write_text(json.dumps(summary,indent=2),encoding='utf-8');print(json.dumps(summary,indent=2))
  if not result.wasSuccessful():print((checks/'regression-tests.log').read_text(encoding='utf-8')[-12000:]);raise SystemExit(1)
  return summary
 finally:restore()

def entry_checks(root,development_root=None):
 """Exercise the real hash-bound entry point and login without owner credentials."""
 root=Path(root).resolve();verify(root);sys.path.insert(0,str(root/'src'))
 from sentence_transformers import SentenceTransformer
 from streamlit.testing.v1 import AppTest
 from chainshield.dashboard.release.auth import password_hash
 from chainshield.dashboard.release.session import AUTH
 reads,restore=offline_guard(root,development_root);started=time.perf_counter();checks=root/'.release-checks';checks.mkdir(exist_ok=True)
 try:
  config={'operations_supervisor_01':{'password_hash':password_hash('reviewer-entry-test-password'),'role':'operations_supervisor','enabled':True}}
  app=AppTest.from_file(str(root/'launch_cloud.py'),default_timeout=90);app.secrets['accounts']=config;app.run()
  def clean():
   if app.exception or app.error:raise AssertionError('Packaged entry point rendered an error: '+str([x.message for x in app.exception])+str([x.value for x in app.error]))
  clean()
  if '_reviewer_case' in app.session_state:raise AssertionError('Unauthenticated user initialized an investigation')
  next(x for x in app.text_input if x.label=='Account ID').set_value('operations_supervisor_01');next(x for x in app.text_input if x.label=='Password').set_value('reviewer-entry-test-password');next(x for x in app.button if x.label=='Sign in').click().run();clean()
  if AUTH not in app.session_state or '_reviewer_case' not in app.session_state:raise AssertionError('Real login did not initialize reviewer application')
  if any(x.label=='Password' for x in app.text_input):raise AssertionError('Password widget retained after login')
  pages=['Value evidence & guided cases','Shipment portfolio','Incident desk','Investigation room','Response planning','Knowledge library','Reports & research','Earlier preview capabilities','Operations overview']
  for page in pages:app.sidebar.radio(key='_reviewer_page').set_value(page).run();clean()
  app.sidebar.radio(key='_reviewer_page').set_value('Shipment portfolio').run();options=app.multiselect(key='_reviewer_order_pick').options;identifier=options[0];app.multiselect(key='_reviewer_order_pick').set_value([identifier]).run();next(x for x in app.button if x.label=='Add selected orders').click().run();next(x for x in app.button if x.label=='Assess selected shipments').click().run();clean()
  if app.session_state['_reviewer_case']['shipment_results'][identifier].get('error'):raise AssertionError('Authenticated actual model assessment failed')
  app.sidebar.radio(key='_reviewer_page').set_value('Investigation room').run();next(x for x in app.text_input if x.label=='Private OpenRouter key').set_value('reviewer-entry-placeholder');next(x for x in app.button if x.label=='Use this model and key in my session').click().run();clean();provider=app.session_state['_reviewer_provider']
  if '_reviewer_key_entry' in app.session_state and app.session_state['_reviewer_key_entry']=='reviewer-entry-placeholder':raise AssertionError('Credential input was not cleared')
  if app.session_state['_reviewer_ledger']['attempts']!=0:raise AssertionError('Configuring a key unexpectedly used provider allowance')
  next(x for x in app.button if x.label=='Sign out').click().run();clean()
  if AUTH in app.session_state or '_reviewer_case' in app.session_state or not provider.closed:raise AssertionError('Logout did not clear authenticated state and close provider')
  result={'release_id':RELEASE_ID,'verified_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'manifest_sha256':helper(root).file_sha(root/'runtime-manifest.json'),'seconds':time.perf_counter()-started,'real_login_form':True,'account_secrets':'synthetic accounts in AppTest memory only; no owner account file read or copied','all_workspaces_rendered':True,'actual_authenticated_shipment_prediction':True,'session_key_configuration_without_request':True,'logout_closed_provider_and_cleared_case':True,'external_network_blocked':True,'development_assets_blocked':development_root is not None,'live_provider_calls':0,'hosted_acceptance':False}
  (checks/'entrypoint-verification.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result,indent=2));return result
 finally:restore()
if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,default=ROOT);parser.add_argument('--development-root',type=Path);group=parser.add_mutually_exclusive_group();group.add_argument('--verify',action='store_true');group.add_argument('--probe',action='store_true');group.add_argument('--tests',action='store_true');group.add_argument('--entry-checks',action='store_true');args=parser.parse_args()
 if args.verify:print(json.dumps(verify(args.root),indent=2))
 elif args.probe:probe(args.root,args.development_root)
 elif args.tests:tests(args.root,args.development_root)
 elif args.entry_checks:entry_checks(args.root,args.development_root)
 else:build(args.root)