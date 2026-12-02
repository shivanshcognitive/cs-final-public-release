"""Trace the actual runtime's read dependencies and resource peaks; no provider calls."""
from pathlib import Path
import sys,os,json,time,ctypes,socket,threading
from concurrent.futures import ThreadPoolExecutor
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))

def resources():
 result={'elapsed_seconds':round(time.monotonic()-START,3),'cpu_seconds':round(time.process_time(),3)}
 if sys.platform=='win32':
  class Counters(ctypes.Structure):
   _fields_=[('cb',ctypes.c_ulong),('PageFaultCount',ctypes.c_ulong)]+[(name,ctypes.c_size_t) for name in ['PeakWorkingSetSize','WorkingSetSize','QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage','QuotaPeakNonPagedPoolUsage','QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage','PrivateUsage']]
  value=Counters();value.cb=ctypes.sizeof(value);kernel=ctypes.WinDLL('kernel32');kernel.GetCurrentProcess.restype=ctypes.c_void_p;psapi=ctypes.WinDLL('psapi');psapi.GetProcessMemoryInfo.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_ulong]
  if psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(),ctypes.byref(value),value.cb):result.update(rss_bytes=value.WorkingSetSize,peak_rss_bytes=value.PeakWorkingSetSize,private_bytes=value.PrivateUsage,peak_commit_bytes=value.PeakPagefileUsage)
 else:
  import resource
  result['peak_rss_bytes']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024
 return result

def probe(root):
 global START
 START=time.monotonic();root=Path(root).resolve();sys.path.insert(0,str(root/'src'));reads=set();lock=threading.RLock();stages=[]
 def audit(event,args):
  if event!='open' or not args or not isinstance(args[0],(str,bytes,os.PathLike)):return
  mode=args[1] if len(args)>1 else None;flags=args[2] if len(args)>2 else 0
  if isinstance(mode,str) and not mode.startswith('r'):return
  if mode is None and isinstance(flags,int) and flags&os.O_ACCMODE!=os.O_RDONLY:return
  try:
   path=Path(os.path.abspath(os.fsdecode(args[0])));relative=path.relative_to(root).as_posix()
   if relative.split('/')[0].startswith('.venv') or '__pycache__' in relative:return
   with lock:reads.add(relative)
  except (ValueError,OSError):pass
 original=socket.socket.connect;original_ex=socket.socket.connect_ex;pair=socket.socketpair;internal=threading.local()
 def blocked(sock,address):
  if getattr(internal,'pair',False) and isinstance(address,tuple) and address[0] in {'127.0.0.1','::1'}:return original(sock,address)
  raise RuntimeError('Runtime trace forbids external network access')
 def blocked_ex(sock,address):
  if getattr(internal,'pair',False):return original_ex(sock,address)
  raise RuntimeError('Runtime trace forbids external network access')
 def local_pair(*a,**kw):
  internal.pair=True
  try:return pair(*a,**kw)
  finally:internal.pair=False
 socket.socket.connect=blocked;socket.socket.connect_ex=blocked_ex;socket.socketpair=local_pair
 try:
  from sentence_transformers import SentenceTransformer
  sys.addaudithook(audit)
  from chainshield.dashboard.controller import DashboardRuntime
  from chainshield.dashboard.v4.catalog import load_catalog,create_board,analyze_source,build_request
  from chainshield.dashboard.v3.operations import set_links,planning_input
  from chainshield.agents.missions import MissionWorkflow,prepare_plan,MISSIONS
  from threadpoolctl import threadpool_limits
  stages.append({'stage':'runtime_imports',**resources()})
  runtime=DashboardRuntime(root);overview=runtime.overview()
  # Unwrapped initialization surfaces the actual exception instead of the public safe error.
  from chainshield.knowledge.service import KnowledgeService
  knowledge=KnowledgeService.for_guidance(root);knowledge._bundle(220);knowledge._model();runtime.tools._knowledge=knowledge
  registry=runtime.tools._models();health=registry.health();assert health['status']=='ready',health;stages.append({'stage':'six_frozen_models',**resources()})
  import torch
  torch.set_num_threads(2)
  with threadpool_limits(limits=2):
   for mode in ['Dataset replay','Hypothetical sandbox']:
    manifest,digest=load_catalog(root,mode);board=analyze_source(runtime,create_board(manifest,digest,mode));assert all(not x.get('error') for x in board['shipment_results'].values());assert all(not x.get('error') for x in board['signal_results'].values());assert not board['general_guidance'].get('error'),board['general_guidance'];identifier=board['shipments'][0]['order_id'];ids=[next(x['signal_id'] for x in board['signals'] if x['dataset']==dataset) for dataset in ['india_nepal','crisismmd']];board=set_links(board,identifier,ids,'hypothetical');scenario=planning_input(board,identifier,budget='750',actions=['CARRIER_CONFIRMATION','EXPEDITED_REVIEW'],contacts=['carrier'],operations=True);request,refs,source=build_request(board,identifier,ids,'What should a humanitarian logistics assessment investigate before a response is planned?',scenario);agent=MissionWorkflow(runtime.workflow)
    for mission in MISSIONS:
     plan=prepare_plan(mission,request,source);response=agent.invoke(plan,plan['plan_sha256'],references=refs).to_dict();assert not response.get('error'),response;assert not response['result']['execution'].get('error');assert all(response['result']['execution']['result']['validation'].values())
    stages.append({'stage':'all_four_missions_'+mode,**resources()})
   for scope,q in [('project_policy','Does matching an incident date to an order prove exposure?'),('mixed','How do model confidence and warehouse planning differ?')]:assert not runtime.knowledge(q,scope).get('error')
   service=runtime.tools._knowledge;kh=service.health(verify_artifacts=True);assert kh['status'] in ['ready','ok','review_required','ready_research_only'],kh
   from chainshield.dashboard.release.continuity import make_package,dump_package,load_package,continue_revision
   from chainshield.dashboard.release.reports import build_reports
   package=make_package(root,board,identifier);assert load_package(dump_package(package,root),root)==package;fresh,_=continue_revision(root,package);assert not fresh['analyzed'];reports=build_reports(package,root);assert set(reports)=={'html','pdf','docx'};stages.append({'stage':'reports_and_revision',**resources()})
   def concurrent(index):
    shipment=runtime.shipment({'order_id':'concurrency-'+str(index),'shipping_mode':'Standard Class','scheduled_shipping_days':4},True);knowledge=runtime.knowledge('What carrier checks support road transport planning?','operational_guidance');return {'shipment_ok':not shipment.get('error'),'knowledge_ok':not knowledge.get('error'),'risk':shipment.get('result',{}).get('details',{}).get('late_risk_probability')}
   with ThreadPoolExecutor(max_workers=3) as executor:concurrency=list(executor.map(concurrent,range(3)))
   assert all(x['shipment_ok'] and x['knowledge_ok'] for x in concurrency);stages.append({'stage':'three_parallel_keyfree_service_calls',**resources()})
  return {'root':str(root),'platform':sys.platform,'python':sys.version,'model_health':health,'knowledge_health':kh,'overview':overview,'read_files':sorted(x for x in reads if (root/x).is_file()),'stages':stages,'parallel_service_results':concurrency,'network_blocked':True,'provider_calls':0,'scope':'Service resource profile, not browser/concurrent-session or Linux hosting certification'}
 finally:socket.socket.connect=original;socket.socket.connect_ex=original_ex;socket.socketpair=pair

if __name__=='__main__':
 import argparse
 parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,default=ROOT);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args();result=probe(args.root);args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps({'files_read':len(result['read_files']),'stages':result['stages'],'provider_calls':0}))
